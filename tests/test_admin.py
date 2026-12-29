import http.client
import json
import os
import time

import pytest
import yaml

from xtreamhub.admin.configfile import SECRET, ConfigConflict, ConfigFile
from xtreamhub.admin.server import AdminServer
from xtreamhub.app import Application
from xtreamhub.config import ConfigError, load_config
from xtreamhub.utils.passwordhash import hash_password, verify_password

ADMIN_PASSWORD = "admin-password"

CONFIG = r"""# My configuration
global:
    cache_db: CACHE
    timezone_seconds: +7200   # Paris in summer

server:
    credentials: [
      { username: "alice", password: "alice-secret", max_connections: 3 }
    ]
    bind_addr: "127.0.0.1"
    bind_port: 0

admin:
    bind_addr: "127.0.0.1"
    bind_port: 0
    trusted_proxies: ["10.0.0.0/8"]
    users:
      - username: "root"
        password_hash: "HASH"

media_providers:
#  - name: "old"
#    uri: "http://old.example.org"
  - name: "iptv"
    type: "m3u"
    #uri: "http://spare.example.org/list.m3u"
    uri: "http://provider.example.org/get.php?username=u&password=url-secret"
    refresh_period_seconds: 86400 # Every day
  - name: "video"
    type: "filesystem"
    uri: "MEDIA"
    filter_name:
      include: [ ".*\\.mkv", '^(?!x)\d+' ]

groups:
  - name: "films"
    enable: true
    media_providers: ["video"]   # local only
    mode: "movies"
    category_name: null
"""


@pytest.fixture
def path(tmp_path):
    (tmp_path / "media").mkdir()
    text = CONFIG.replace("CACHE", (tmp_path / "cache.sqlite").as_posix()).replace("MEDIA", (tmp_path / "media").as_posix())
    path = tmp_path / "config.yaml"
    path.write_text(text.replace("HASH", hash_password(ADMIN_PASSWORD)), encoding="utf-8")
    return str(path)


def read(path):
    with open(path, encoding="utf-8") as stream:
        return stream.read()


# The file

def test_no_secret_is_shown(path):
    shown = json.dumps(ConfigFile(path).read())
    for secret in ("alice-secret", "url-secret", "scrypt", ADMIN_PASSWORD):
        assert secret not in shown
    assert SECRET in shown


def test_an_edit_keeps_comments_and_everything_else(path):
    before = yaml.safe_load(read(path))
    file = ConfigFile(path)
    data = file.read()
    # What the page sends: the item as it was shown, one value changed
    config = file.save_item(data["version"], "media_providers", "iptv", {**data["media_providers"][0], "refresh_period_seconds": 60})

    assert config.media_providers[0].refresh_period_seconds == 60
    text = read(path)
    for comment in ("# My configuration", "# Paris in summer", '#    uri: "http://old.example.org"', "#uri: \"http://spare.example.org/list.m3u\"", "# Every day", "# local only"):
        assert comment in text
    before["media_providers"][0]["refresh_period_seconds"] = 60
    assert yaml.safe_load(text) == before  # Secrets hidden in the page are still there
    assert "refresh_period_seconds: 86400" in read(path + ".bak")
    assert not os.path.exists(path + ".tmp")


def test_users(path):
    file = ConfigFile(path)
    version = file.read()["version"]
    file.save_item(version, "users", None, {"username": "no", "password": "12", "enable": True, "expiration_date": "2027-06-30", "max_connections": None, "groups": ["films"]})
    assert '    - username: "alice"\n' in read(path)  # One line per value, it was { username: ... }
    users = load_config(path).server.credentials
    assert [(user.username, user.password, user.groups) for user in users] == [("alice", "alice-secret", None), ("no", "12", ("films",))]
    assert users[1].expiration_date.isoformat() == "2027-06-30"

    file.save_item(file.read()["version"], "users", "no", {"enable": False, "expiration_date": None, "password": SECRET})
    user = load_config(path).server.credentials[1]
    assert (user.enable, user.expiration_date, user.password) == (False, None, "12")

    file.delete_item(file.read()["version"], "users", "no")
    assert [user.username for user in load_config(path).server.credentials] == ["alice"]


def test_a_rename_is_followed(path):
    file = ConfigFile(path)
    file.save_item(file.read()["version"], "users", "alice", {"groups": ["films"]})
    file.save_item(file.read()["version"], "groups", "films", {"name": "movies"})
    file.save_item(file.read()["version"], "media_providers", "video", {"name": "disk"})
    config = load_config(path)
    assert config.server.credentials[0].groups == ("movies",)
    assert config.groups[0].media_providers == ("disk",)


@pytest.mark.parametrize(("change", "message"), [
    (lambda file, version: file.save_item(version, "groups", "films", {"filter_name": {"include": ["("]}}), "invalid regular expression"),
    (lambda file, version: file.save_item(version, "groups", "films", {"media_providers": ["nope"]}), "unknown media provider 'nope'"),
    (lambda file, version: file.delete_item(version, "media_providers", "video"), "unknown media provider 'video'"),
    (lambda file, version: file.delete_item(version, "users", "alice"), "at least one account"),
    (lambda file, version: file.save_item(version, "users", None, {"username": "alice", "password": "x"}), "duplicated username"),
    (lambda file, version: file.save_item(version, "users", None, {"username": "bob", "password": SECRET}), "password: missing"),
    (lambda file, version: file.save_item(version, "users", "alice", {"password_hash": "x"}), "cannot be edited"),
    (lambda file, version: file.save_item(version, "media_providers", "iptv", {"uri": "http://other.example.org/get.php?username=***&password=***"}), "complete address"),
    (lambda file, version: file.save_item(version, "admin", None, {"username": "x"}), "unknown section"),
    (lambda file, version: file.save_settings(version, {"global": {"cache_db": "/etc/x"}}), "cannot be edited"),
    (lambda file, version: file.save_settings(version, {"logger": {}}), "cannot be edited"),
    (lambda file, version: file.save_settings(version, {"global": {"metadata_source": "tmdb"}}), "tmdb"),
])
def test_an_invalid_edit_leaves_the_file_untouched(path, change, message):
    before = read(path)
    file = ConfigFile(path)
    with pytest.raises(ConfigError, match=message):
        change(file, file.read()["version"])
    assert read(path) == before
    assert not os.path.exists(path + ".tmp")


def test_a_hand_edit_is_never_overwritten(path):
    file = ConfigFile(path)
    version = file.read()["version"]
    with open(path, "a", encoding="utf-8") as stream:
        stream.write("# by hand\n")
    with pytest.raises(ConfigConflict):
        file.save_item(version, "users", "alice", {"enable": False})
    assert "# by hand" in read(path)


def test_settings(path):
    file = ConfigFile(path)
    config = file.save_settings(file.read()["version"], {"global": {"metadata_source": "tmdb", "timezone_seconds": 3600}, "tmdb": {"api_key": "k", "language": None},
                                                         "torrent": {"type": "qbittorrent", "uri": "http://192.0.2.1:8080", "username": None, "max_downloads": 5, "max_downloads_hours": 12}})
    assert (config.global_.metadata_source, config.global_.timezone_seconds, config.tmdb.api_key, config.torrent.uri) == ("tmdb", 3600, "k", "http://192.0.2.1:8080")
    assert (config.torrent.max_downloads, config.torrent.max_downloads_hours) == (5, 12)
    assert "k" not in file.read()["tmdb"].values()
    assert file.save_settings(file.read()["version"], {"torrent": None}).torrent is None


def test_the_qbittorrent_section_of_older_files_becomes_torrent(path):
    with open(path, "a", encoding="utf-8") as stream:
        stream.write('\n# My client\nqbittorrent:\n  uri: "http://192.0.2.1:8080"  # the NAS\n  password: "secret"\n\n# The end\nother: 1\n')
    file = ConfigFile(path)
    settings = file.read()["torrent"]
    assert settings == {"type": "qbittorrent", "uri": "http://192.0.2.1:8080", "password": "********"}

    config = file.save_settings(file.read()["version"], {"torrent": {**settings, "username": "me"}})

    assert (config.torrent.type, config.torrent.username, config.torrent.password) == ("qbittorrent", "me", "secret")
    text = read(path)
    assert "\nqbittorrent:" not in text
    assert '# My client\ntorrent:\n  type: "qbittorrent"\n  uri: "http://192.0.2.1:8080"  # the NAS\n' in text
    assert "# The end\n" in text


# The server

class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = None
        self.set_cookie = None

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {**({"Cookie": self.cookie} if self.cookie else {}), **({"Content-Type": "application/json"} if method == "POST" else {}), **(headers or {})}
        connection.request(method, path, json.dumps(body or {}) if method == "POST" else None, headers)
        response = connection.getresponse()
        content = response.read()
        self.set_cookie = response.getheader("Set-Cookie")
        self.headers = response.headers
        connection.close()
        return response.status, json.loads(content) if response.getheader("Content-Type") == "application/json" else content

    def get(self, path):
        return self.request("GET", path)

    def post(self, path, body=None, headers=None):
        return self.request("POST", path, body, headers)

    def login(self, password=ADMIN_PASSWORD, username="root", headers=None):
        status, answer = self.post("/api/login", {"username": username, "password": password}, headers)
        if status == 200:
            self.cookie = self.set_cookie.split(";")[0]
        return status


@pytest.fixture
def admin(path):
    config = load_config(path)
    application = Application(config)
    restarts = []
    server = AdminServer(application, config.admin, path, lambda: restarts.append(1))
    server.restarts = restarts
    server.application = application
    server.start()
    yield server
    server.stop()
    application.close()


@pytest.fixture
def client(admin):
    client = Client(admin.get_port())
    assert client.login() == 200
    return client


def test_every_route_needs_a_login(admin):
    anonymous = Client(admin.get_port())
    routes = [*admin.m_routes, ("POST", "/api/logout"), ("POST", "/api/account"), ("GET", "/api/unknown")]
    assert len(routes) > 8
    for method, path in routes:
        for cookie in (None, "xtreamhub_admin=forged", "xtreamhub_admin=\"", ";;="):
            anonymous.cookie = cookie
            assert anonymous.request(method, path)[0] == 401, (method, path, cookie)
    assert admin.restarts == []


def test_static_files_are_the_only_ones_served(admin):
    anonymous = Client(admin.get_port())
    status, page = anonymous.get("/")
    assert status == 200 and b"XtreamHub" in page
    assert "default-src 'none'" in anonymous.headers["Content-Security-Policy"]
    assert anonymous.headers.get("Access-Control-Allow-Origin") is None
    assert anonymous.get("/app.js")[0] == anonymous.get("/style.css")[0] == 200
    assert b'href="/favicon.svg"' in page and "img-src 'self'" in anonymous.headers["Content-Security-Policy"]
    status, icon = anonymous.get("/favicon.svg")
    assert status == 200 and b"<svg" in icon
    assert anonymous.headers["Content-Type"] == "image/svg+xml"
    for path in ("/../server.py", "/static/app.js", "//etc/passwd", "/config.yaml"):
        assert anonymous.get(path)[0] == 401


def test_login(admin, monkeypatch):
    client = Client(admin.get_port())
    assert client.login("wrong") == 401
    assert client.login(username="nobody") == 401
    assert client.login() == 200
    assert "HttpOnly" in client.set_cookie and "SameSite=Strict" in client.set_cookie and "Secure" not in client.set_cookie
    monkeypatch.setenv("XTREAMHUB_VERSION", "1.2.3")
    assert client.get("/api/session") == (200, {"username": "root", "weak_password": False, "version": "1.2.3"})
    monkeypatch.delenv("XTREAMHUB_VERSION")
    assert client.get("/api/session")[1]["version"] == "dev"
    cookie = client.cookie
    assert client.post("/api/logout")[0] == 200
    client.cookie = cookie
    assert client.get("/api/session")[0] == 401


def test_lockout(admin):
    client = Client(admin.get_port())
    # Not a trusted proxy: the header cannot be used to look like someone else each time
    assert [client.login("wrong", headers={"X-Forwarded-For": f"192.0.2.{index}"}) for index in range(5)] == [401] * 5
    assert client.login() == 429


def test_a_form_of_another_site_is_refused(client):
    assert client.post("/api/restart", headers={"Content-Type": "text/plain"})[0] == 415
    assert client.post("/api/restart", headers={"Content-Type": "application/x-www-form-urlencoded"})[0] == 415


def test_users_are_applied_without_a_restart(admin, client, path):
    version = client.get("/api/config")[1]["version"]
    status, answer = client.post("/api/config/save", {"version": version, "section": "users", "original": None, "item": {"username": "bob", "password": "bob-secret"}})
    assert (status, answer) == (200, {"restart_needed": False})
    assert admin.application.m_server.is_credentials_valid("bob", "bob-secret")

    assert client.post("/api/config/save", {"version": version, "section": "users", "original": "bob", "item": {"enable": False}})[0] == 409
    version = client.get("/api/config")[1]["version"]
    assert client.post("/api/config/save", {"version": version, "section": "users", "original": "bob", "item": {"enable": False}})[0] == 200
    assert not admin.application.m_server.is_credentials_valid("bob", "bob-secret")


def test_other_changes_wait_for_a_restart(admin, client):
    assert client.get("/api/status")[1]["restart_needed"] is False
    config = client.get("/api/config")[1]
    body = {"version": config["version"], "section": "groups", "original": "films", "item": {**config["groups"][0], "category_name": "Movies"}}
    assert client.post("/api/config/save", body) == (200, {"restart_needed": True})
    assert client.get("/api/status")[1]["restart_needed"] is True
    assert client.post("/api/restart")[0] == 200
    assert admin.restarts == [1]


def test_errors_are_explained(client):
    version = client.get("/api/config")[1]["version"]
    status, answer = client.post("/api/config/delete", {"version": version, "section": "media_providers", "name": "video"})
    assert status == 400 and "unknown media provider 'video'" in answer["error"]
    assert client.post("/api/streams/disconnect", {"stream_id": 99})[0] == 404
    assert client.post("/api/providers/refresh", {"name": "nope"})[0] == 404


def test_refresh(admin, client, monkeypatch):
    calls = []
    for name, provider in admin.application.m_media_providers.items():
        monkeypatch.setattr(provider, "force_refresh", lambda name=name: calls.append(name))
    client.post("/api/providers/refresh", {"name": "video"})
    client.post("/api/providers/refresh", {"name": None})
    assert sorted(calls) == ["iptv", "video", "video"]


def test_idle_status_reads_the_file_once(admin, client, monkeypatch):
    loads = []
    load = admin.m_file.load
    monkeypatch.setattr(admin.m_file, "load", lambda: (loads.append(1), load())[1])
    for _ in range(3):
        client.get("/api/status")
        time.sleep(0.01)
    assert len(loads) == 1


def test_change_account(admin, client, path):
    other_browser = Client(admin.get_port())
    other_browser.login()
    old_cookie = client.cookie

    assert client.post("/api/account", {"current_password": ADMIN_PASSWORD, "username": "boss", "password": "new-password"})[0] == 200
    client.cookie = client.set_cookie.split(";")[0]

    # At once, no restart needed, every older session is over
    assert client.get("/api/session")[1]["username"] == "boss"
    assert client.get("/api/status")[1]["restart_needed"] is False
    assert other_browser.get("/api/session")[0] == 401
    other_browser.cookie = old_cookie
    assert other_browser.get("/api/session")[0] == 401
    assert other_browser.login() == 401
    assert other_browser.login("new-password", "boss") == 200

    # Still there after a restart
    [user] = load_config(path).admin.users
    assert user.username == "boss" and verify_password("new-password", user.password_hash)
    assert "new-password" not in read(path)


@pytest.mark.parametrize(("change", "status"), [
    ({"current_password": "wrong"}, 403), ({"password": "short"}, 400), ({"username": "  "}, 400), ({"password": None}, 400),
    ({"username": "LongUserName", "password": "longusername"}, 400),
])
def test_refused_account_changes(client, path, change, status):
    before = read(path)
    assert client.post("/api/account", {"current_password": ADMIN_PASSWORD, "username": "root", "password": "new-password", **change})[0] == status
    assert read(path) == before
    assert client.get("/api/session")[0] == 200


def test_an_open_browser_cannot_guess_the_password(client):
    body = {"current_password": "wrong", "username": "root", "password": "new-password"}
    assert [client.post("/api/account", body)[0] for _ in range(6)] == [403] * 5 + [429]


def test_weak_password_is_reported_until_it_is_changed(path):
    with open(path, encoding="utf-8") as stream:
        text = stream.read()
    current = load_config(path).admin.users[0].password_hash
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(text.replace(current, hash_password("root")))
    config = load_config(path)
    application = Application(config)
    server = AdminServer(application, config.admin, path, lambda: None)
    server.start()
    try:
        client = Client(server.get_port())
        assert client.login("root") == 200
        assert client.get("/api/session")[1]["weak_password"] is True
        assert client.post("/api/account", {"current_password": "root", "username": "root", "password": "new-password"})[0] == 200
        client.cookie = client.set_cookie.split(";")[0]
        assert client.get("/api/session")[1]["weak_password"] is False
    finally:
        server.stop()
        application.close()


def test_a_save_without_a_version_is_refused(client):
    assert client.post("/api/config/settings", {"settings": {"global": {"timezone_seconds": 0}}})[0] == 409


def test_a_file_with_the_former_names_can_be_edited(path):
    with open(path, encoding="utf-8") as stream:
        text = stream.read()
    text = text.replace("\nserver:", "\nhttp_proxy_server:").replace("\nglobal:\n", '\ntmdb: { api_key: "k" }\nglobal:\n    movie_parser: "tmdb"  # my choice\n')
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(text)
    file = ConfigFile(path)

    state = file.read()
    assert (state["users"][0]["username"], state["global"]["metadata_source"]) == ("alice", "tmdb")
    config = file.save_item(state["version"], "users", "alice", {"max_connections": 7})
    assert config.server.credentials[0].max_connections == 7

    config = file.save_settings(file.read()["version"], {"global": {"metadata_source": None}})
    assert config.global_.metadata_source is None
    with open(path, encoding="utf-8") as stream:
        text = stream.read()
    assert "movie_parser" not in text and "# my choice" in text and "\nhttp_proxy_server:" in text
