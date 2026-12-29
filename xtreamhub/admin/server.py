"""Web administration: a JSON API and a few static files, on its own port.

Runs only when the configuration has an `admin` section. It reads the state of the Application from memory, edits the
configuration file (ConfigFile) and never publishes anything itself.
"""
import dataclasses
import http.cookies
import json
import logging
import os
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler

from xtreamcodeserver.auththrottle import AuthThrottle
from xtreamcodeserver.server import ThreadedHTTPServer
from xtreamcodeserver.utils.http_utils import HTTPUtils

from ..config import AdminConfig, ConfigError
from ..utils.passwordhash import hash_password, verify_password
from .configfile import ConfigConflict, ConfigFile
from .sessions import SESSION_SECONDS, Sessions

_LOGGER = logging.getLogger(__name__)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
COOKIE = "xtreamhub_admin"
MAX_BODY_BYTES = 1024 * 1024
MAX_CONNECTIONS = 32
MIN_PASSWORD_LENGTH = 8


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        Exception.__init__(self, message)
        self.status = status


class AdminServer:
    def __init__(self, application, config: AdminConfig, config_path: str, on_restart):
        """on_restart(): called when the administrator asks to restart the application. Must return at once."""
        self.m_application = application
        self.m_file = ConfigFile(config_path)
        self.m_on_restart = on_restart
        self.m_config = config  # Its users change with change_account()
        self.m_weak_passwords = set()  # Users that logged in with a password shorter than what is accepted today
        # An unknown user takes as long to refuse as a wrong password
        self.m_unknown_user_hash = hash_password(os.urandom(16).hex())
        self.m_trusted_proxies = HTTPUtils.parse_networks(config.trusted_proxies)
        self.m_throttle = AuthThrottle(max_failures=5, lockout_seconds=300)
        self.m_sessions = Sessions()
        self.m_edit_lock = threading.Lock()
        self.m_restart_check = (None, False)  # (stamp of the file, running configuration) -> answer
        self.m_routes = {
            ("GET", "/api/session"): lambda user, body: {"username": user, "weak_password": user in self.m_weak_passwords,
                                                           "version": os.environ.get("XTREAMHUB_VERSION") or "dev"},
            ("GET", "/api/status"): self.__status,
            ("GET", "/api/config"): lambda user, body: self.m_file.read(),
            ("POST", "/api/config/save"): self.__save,
            ("POST", "/api/config/delete"): self.__delete,
            ("POST", "/api/config/settings"): self.__save_settings,
            ("POST", "/api/streams/disconnect"): self.__disconnect,
            ("POST", "/api/providers/refresh"): self.__refresh,
            ("POST", "/api/cache/clear"): self.__clear_cache,
            ("POST", "/api/restart"): self.__restart,
        }

        def handler(*args):
            _Handler(self, *args)
        self.m_http_server = ThreadedHTTPServer((config.bind_addr, config.bind_port), handler, MAX_CONNECTIONS)
        self.m_thread = threading.Thread(target=self.m_http_server.serve_forever, name="AdminServer", daemon=True)

    def get_port(self) -> int:
        return self.m_http_server.server_address[1]

    def start(self) -> None:
        self.m_thread.start()
        _LOGGER.info(f"Web administration listening on port {self.get_port()}")

    def stop(self) -> None:
        self.m_http_server.shutdown()
        self.m_http_server.server_close()
        self.m_thread.join()

    # Called by the handlers, on the thread of the request

    def get_client(self, peer_ip: str, headers) -> tuple[str, bool]:
        """(IP of the client, True when it uses https)."""
        client_ip = HTTPUtils.get_client_ip(peer_ip, headers.get("x-forwarded-for"), self.m_trusted_proxies)
        is_https = HTTPUtils.is_ip_in_networks(peer_ip, self.m_trusted_proxies) and headers.get("x-forwarded-proto") == "https"
        return client_ip, is_https

    def __check_password(self, client_ip: str, username: str, password: str) -> bool:
        """Counts the failures: a client that fails too often is refused for a while."""
        if self.m_throttle.is_locked(client_ip):
            raise ApiError(HTTPStatus.TOO_MANY_REQUESTS, "Too many failed logins, try again in 5 minutes")
        password_hash = next((user.password_hash for user in self.m_config.users if user.username == username), None)
        valid = verify_password(password, password_hash or self.m_unknown_user_hash) and password_hash is not None
        if valid:
            self.m_throttle.record_success(client_ip)
        else:
            self.m_throttle.record_failure(client_ip)
        return valid

    def login(self, client_ip: str, body: dict) -> str:
        """Returns the token of the session."""
        username, password = body.get("username"), body.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 1000:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Username and password expected")

        if not self.__check_password(client_ip, username, password):
            _LOGGER.warning(f"{client_ip} -> Web administration: failed login")
            raise ApiError(HTTPStatus.UNAUTHORIZED, "Wrong username or password")
        _LOGGER.info(f"{client_ip} -> Web administration: '{username}' logged in")
        if len(password) < MIN_PASSWORD_LENGTH:
            self.m_weak_passwords.add(username)
        return self.m_sessions.create(username)

    def change_account(self, client_ip: str, username: str, body: dict) -> str:
        """Change the login and the password of the user, at once. Every browser is logged out, the token of the new
        session of this one is returned."""
        current, new_username, password = (body.get(key) for key in ("current_password", "username", "password"))
        if not all(isinstance(value, str) and len(value) <= 1000 for value in (current, new_username, password)):
            raise ApiError(HTTPStatus.BAD_REQUEST, "Current password, username and new password expected")
        new_username = new_username.strip()

        with self.m_edit_lock:
            # The session alone is not enough: the browser may have been left open. Not 401: the session is valid
            if not self.__check_password(client_ip, username, current):
                raise ApiError(HTTPStatus.FORBIDDEN, "The current password is wrong")
            if not new_username:
                raise ApiError(HTTPStatus.BAD_REQUEST, "The username is empty")
            if new_username != username and any(user.username == new_username for user in self.m_config.users):
                raise ApiError(HTTPStatus.BAD_REQUEST, "This username is already used")
            if len(password) < MIN_PASSWORD_LENGTH:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"The new password needs at least {MIN_PASSWORD_LENGTH} characters")
            if password.lower() == new_username.lower():
                raise ApiError(HTTPStatus.BAD_REQUEST, "The password must differ from the username")

            password_hash = hash_password(password)
            try:
                self.m_file.save_admin(username, new_username, password_hash)
            except ConfigError as e:
                raise ApiError(HTTPStatus.BAD_REQUEST, str(e)) from None
            users = tuple(dataclasses.replace(user, username=new_username, password_hash=password_hash) if user.username == username else user
                          for user in self.m_config.users)
            self.m_config = dataclasses.replace(self.m_config, users=users)
            self.m_weak_passwords.discard(username)
            self.m_sessions.delete_user(username)
        _LOGGER.info(f"{client_ip} -> Web administration: '{username}' changed its login")
        return self.m_sessions.create(new_username)

    def get_username(self, token: str | None) -> str | None:
        return self.m_sessions.get_username(token)

    def logout(self, token: str | None) -> None:
        self.m_sessions.delete(token)

    def handle(self, method: str, path: str, username: str, body: dict) -> dict:
        route = self.m_routes.get((method, path))
        if route is None:
            raise ApiError(HTTPStatus.NOT_FOUND, "Unknown request")
        if method == "POST":
            _LOGGER.info(f"Web administration: {path} by '{username}'")
        try:
            return route(username, body)
        except ConfigConflict:
            raise ApiError(HTTPStatus.CONFLICT, "The configuration file was changed meanwhile, the page was reloaded: do your change again") from None
        except ConfigError as e:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(e)) from None

    def __status(self, user, body) -> dict:
        return {**self.m_application.get_status(), "restart_needed": self.__is_restart_needed()}

    def __is_restart_needed(self) -> bool:
        """The file is not what the application runs with. It is only read again after a change."""
        # The login of the administrators is applied at once
        admin = self.m_config
        running = self.m_application.get_config()
        try:
            key = (self.m_file.get_stamp(), id(running), id(admin))
            if self.m_restart_check[0] != key:
                self.m_restart_check = (key, self.m_file.load() != dataclasses.replace(running, admin=admin))
            return self.m_restart_check[1]
        except (ConfigError, OSError):
            return False  # Being edited by hand

    def __apply(self, config, users_changed: bool) -> dict:
        """Users are applied at once, the rest needs a restart."""
        if users_changed:
            self.m_application.apply_users(config.server.credentials)
        return {"restart_needed": self.__is_restart_needed()}

    def __save(self, user, body) -> dict:
        section = body.get("section")
        with self.m_edit_lock:
            config = self.m_file.save_item(body.get("version"), section, body.get("original"), body.get("item"))
            return self.__apply(config, section == "users")

    def __delete(self, user, body) -> dict:
        section = body.get("section")
        with self.m_edit_lock:
            config = self.m_file.delete_item(body.get("version"), section, body.get("name"))
            return self.__apply(config, section == "users")

    def __save_settings(self, user, body) -> dict:
        with self.m_edit_lock:
            return self.__apply(self.m_file.save_settings(body.get("version"), body.get("settings")), False)

    def __disconnect(self, user, body) -> dict:
        if not self.m_application.disconnect_stream(body.get("stream_id")):
            raise ApiError(HTTPStatus.NOT_FOUND, "This stream is already over")
        return {}

    def __refresh(self, user, body) -> dict:
        name = body.get("name")
        if name is None:
            self.m_application.force_refresh()
        elif not self.m_application.refresh_provider(name):
            raise ApiError(HTTPStatus.NOT_FOUND, "Unknown provider")
        return {}

    def __clear_cache(self, user, body) -> dict:
        self.m_application.clear_cache()
        return {}

    def __restart(self, user, body) -> dict:
        self.m_file.load()  # Refused when the file was broken by hand: the application would not start again
        self.m_on_restart()
        return {}


class _Handler(BaseHTTPRequestHandler):
    timeout = 30  # Of the socket: an idle client does not hold a thread

    def __init__(self, admin: AdminServer, *args):
        self.m_admin = admin
        BaseHTTPRequestHandler.__init__(self, *args)

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in STATIC_FILES:
            name, content_type = STATIC_FILES[path]
            with open(os.path.join(STATIC_DIR, name), "rb") as stream:
                self.__send(HTTPStatus.OK, stream.read(), content_type)
            return
        self.__handle_api("GET", path)

    def do_POST(self):
        self.__handle_api("POST", self.path.split("?", 1)[0])

    def __token(self) -> str | None:
        try:
            cookie = http.cookies.SimpleCookie(self.headers.get("cookie", "")).get(COOKIE)
        except http.cookies.CookieError:
            return None
        return cookie.value if cookie is not None else None

    def __read_body(self) -> dict:
        # A form of another web site cannot send this type without a CORS authorization, which is never given
        if self.headers.get_content_type() != "application/json":
            raise ApiError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "JSON expected")
        try:
            length = int(self.headers.get("content-length", ""))
        except ValueError:
            raise ApiError(HTTPStatus.LENGTH_REQUIRED, "Length expected") from None
        if not 0 <= length <= MAX_BODY_BYTES:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request too large")
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Invalid JSON") from None
        if not isinstance(body, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "Invalid JSON")
        return body

    def __handle_api(self, method: str, path: str) -> None:
        cookie = None
        try:
            body = self.__read_body() if method == "POST" else {}
            client_ip, is_https = self.m_admin.get_client(self.client_address[0], self.headers)
            attributes = f"Path=/; HttpOnly; SameSite=Strict{'; Secure' if is_https else ''}"

            if (method, path) == ("POST", "/api/login"):
                cookie = f"{COOKIE}={self.m_admin.login(client_ip, body)}; Max-Age={SESSION_SECONDS}; {attributes}"
                answer = {}
            else:
                username = self.m_admin.get_username(self.__token())
                if username is None:
                    raise ApiError(HTTPStatus.UNAUTHORIZED, "Log in first")
                if (method, path) == ("POST", "/api/logout"):
                    self.m_admin.logout(self.__token())
                    cookie = f"{COOKIE}=; Max-Age=0; {attributes}"
                    answer = {}
                elif (method, path) == ("POST", "/api/account"):
                    cookie = f"{COOKIE}={self.m_admin.change_account(client_ip, username, body)}; Max-Age={SESSION_SECONDS}; {attributes}"
                    answer = {}
                else:
                    answer = self.m_admin.handle(method, path, username, body)
            status = HTTPStatus.OK
        except ApiError as e:
            status, answer = e.status, {"error": str(e)}
        except Exception:
            _LOGGER.exception(f"Web administration: exception while answering {method} {path}")
            status, answer = HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal error, see the log"}
        self.__send(status, json.dumps(answer).encode("utf-8"), "application/json", cookie)

    def __send(self, status: HTTPStatus, body: bytes, content_type: str, cookie: str | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                                                    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass  # The browser left
