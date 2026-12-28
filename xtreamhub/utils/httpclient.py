"""HTTP client for the background requests (provider API, playlists, EPG).

One instance, created by the application and given to who needs it: it carries the TLS and proxy settings of
the configuration. Streams are not downloaded through it, they belong to the xtreamcodeserver library.
"""
import json
import logging

import requests

from .connectionlimiter import ConnectionBusy
from .redact import redact_url
from .stopwatch import Stopwatch

_LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 30


class HTTPError(Exception):
    """The request failed. The message never holds the credentials of the URL."""

    def __init__(self, message, status_code=None):
        Exception.__init__(self, message)
        self.status_code = status_code


class HTTPClient:
    def __init__(self, verify_https: bool = True, proxies: dict | None = None):
        self.m_session = requests.Session()
        self.m_session.verify = verify_https
        if proxies:
            self.m_session.proxies.update(proxies)

    def get_text(self, url: str, limiter=None, should_abort=None, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS, headers: dict | None = None, log_level: int = logging.INFO) -> str:
        """Download `url` and return its body as text. Raises HTTPError.

        limiter: ConnectionLimiter of the provider of the URL, when it limits its connections. The request then
            waits, as long as needed, for the viewers to leave a connection.
        should_abort: optional callable, a True answer stops the wait (HTTPError is raised).
        headers: extra request headers (e.g. an API key in Authorization). Never logged.
        log_level: of the line that tells how long the request took, lower for a request made for each media.
        """
        return self.__get(url, limiter, should_abort, timeout_seconds, headers, log_level, as_text=True)

    def get_bytes(self, url: str, limiter=None, should_abort=None, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS, headers: dict | None = None, log_level: int = logging.INFO) -> bytes:
        """Like get_text(), for a binary body (a .torrent file)."""
        return self.__get(url, limiter, should_abort, timeout_seconds, headers, log_level, as_text=False)

    def __get(self, url, limiter, should_abort, timeout_seconds, headers, log_level, as_text):
        safe_url = redact_url(url)

        if limiter is None:
            return self.__get_body(url, safe_url, timeout_seconds, headers, log_level, as_text, waited_seconds=0.0)

        wait = Stopwatch()
        try:
            with limiter.background(timeout=None, should_abort=should_abort):
                return self.__get_body(url, safe_url, timeout_seconds, headers, log_level, as_text, waited_seconds=wait.elapsed())
        except ConnectionBusy:
            raise HTTPError(f"GET {safe_url}: aborted while waiting for a free connection") from None

    def get_json(self, url: str, limiter=None, should_abort=None, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS, headers: dict | None = None, log_level: int = logging.INFO):
        text = self.get_text(url, limiter, should_abort, timeout_seconds, headers, log_level)
        watch = Stopwatch()
        try:
            result = json.loads(text)
        except ValueError:
            raise HTTPError(f"GET {redact_url(url)}: the answer is not JSON") from None
        _LOGGER.log(log_level, f"GET {redact_url(url)}: JSON parsed in {watch}")
        return result

    def close(self) -> None:
        self.m_session.close()

    def __get_body(self, url: str, safe_url: str, timeout_seconds: float, headers: dict | None, log_level: int, as_text: bool, waited_seconds: float):
        """One log line per request tells where its time went:
        waited: for a free connection of the provider (viewers first).
        server: until the first byte of the answer (connection + the server preparing its answer).
        download: receiving the body. decode: bytes to text, on our side.
        """
        _LOGGER.debug(f"GET {safe_url} ...")
        try:
            watch = Stopwatch()
            # stream: get() returns with the headers, so the server and the transfer are timed apart
            with self.m_session.get(url, timeout=timeout_seconds, stream=True, headers=headers) as response:
                if response.status_code // 100 != 2:
                    raise HTTPError(f"GET {safe_url}: HTTP status {response.status_code}", response.status_code)

                watch.lap("server")
                body = response.content
                watch.lap("download")

                result = body
                if as_text:
                    # These servers send utf-8, and guessing the encoding of a big body is very slow
                    result = body.decode("utf-8", errors="replace")
                    watch.lap("decode")

                encoding = response.headers.get("Content-Encoding") or "not compressed"
                _LOGGER.log(log_level, f"GET {safe_url}: {len(body)} bytes ({encoding}), waited {waited_seconds:.2f} s for a connection, received in {watch}")
                return result
        except requests.exceptions.RequestException as e:
            # The text of these exceptions holds the full URL: only their type is reported
            raise HTTPError(f"GET {safe_url}: {type(e).__name__}") from None
