"""Streams specific to the application (the generic ones live in the xtreamcodeserver library)."""
import logging
import threading
from http import HTTPStatus

from xtreamcodeserver.interfaces.stream import IXTreamCodeStream

from ..utils.connectionlimiter import ConnectionLimiter

_LOGGER = logging.getLogger(__name__)

# Seconds an alive check waits for the viewers to leave a connection before giving up
ALIVE_CHECK_WAIT_SECONDS = 30.0

class StreamBusy(Exception):
    """The stream could not be tested: the viewers use every connection its provider allows."""


def limit_stream(stream: IXTreamCodeStream, limiter: ConnectionLimiter | None) -> IXTreamCodeStream:
    """`stream` itself when its provider does not limit its connections."""
    return stream if limiter is None else LimitedStream(stream, limiter)


class LimitedStream(IXTreamCodeStream):
    """Declares to the ConnectionLimiter of its provider every connection the wrapped stream opens.

    Playback is counted as a viewer, from open() to close(): it is never refused.
    is_available() is background work: it waits for a connection the viewers do not use.
    """

    def __init__(self, stream: IXTreamCodeStream, limiter: ConnectionLimiter, alive_check_wait_seconds: float = ALIVE_CHECK_WAIT_SECONDS):
        self.m_stream = stream
        self.m_limiter = limiter
        self.m_alive_check_wait_seconds = alive_check_wait_seconds
        self.m_lock = threading.Lock()
        self.m_holds_viewer = False

    def clone(self) -> "LimitedStream":
        return LimitedStream(self.m_stream.clone(), self.m_limiter, self.m_alive_check_wait_seconds)

    def __set_holds_viewer(self, holds: bool) -> bool:
        """Returns True when the state changed: acquire and release are done once whatever the caller does."""
        with self.m_lock:
            changed = self.m_holds_viewer != holds
            self.m_holds_viewer = holds
            return changed

    def open(self, http_req_path: str, http_req_headers: dict) -> bool:
        if self.__set_holds_viewer(True):
            self.m_limiter.acquire_viewer()

        try:
            opened = self.m_stream.open(http_req_path, http_req_headers)
        except BaseException:
            self.__release()
            raise

        if not opened:
            self.__release()
        return opened

    def close(self) -> None:
        try:
            self.m_stream.close()
        finally:
            self.__release()

    def __release(self) -> None:
        if self.__set_holds_viewer(False):
            self.m_limiter.release_viewer()

    def __del__(self):
        # Safety net: a stream that was opened and never closed must not hold a connection forever
        try:
            self.__release()
        except Exception:
            pass

    def is_available(self) -> bool:
        if not self.m_limiter.try_acquire_background(timeout=self.m_alive_check_wait_seconds):
            raise StreamBusy()
        try:
            return self.m_stream.is_available()
        finally:
            self.m_limiter.release_background()

    def is_open_harmless(self) -> bool:
        return self.m_stream.is_open_harmless()

    def get_uri(self) -> str:
        return self.m_stream.get_uri()

    def set_uri(self, uri: str) -> None:
        self.m_stream.set_uri(uri)

    def is_opened(self) -> bool:
        return self.m_stream.is_opened()

    def is_end_of_stream(self) -> bool:
        return self.m_stream.is_end_of_stream()

    def read_chunk(self, chunk_size: int = 8192) -> bytes:
        return self.m_stream.read_chunk(chunk_size)

    def get_http_headers(self) -> dict:
        return self.m_stream.get_http_headers()

    def get_http_status_code(self) -> HTTPStatus:
        return self.m_stream.get_http_status_code()
