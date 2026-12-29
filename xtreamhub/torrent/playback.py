"""What a player gets when it plays a media that can be downloaded.

TorrentStream chooses between the file, complete or not, and a video telling the progress. GrowingFileStream reads
a file while the torrent client downloads it, TorrentPieces tells it which parts are there.
"""
import logging
import mimetypes
import os
import threading
import time
from http import HTTPStatus

from xtreamcodeserver.interfaces.stream import IXTreamCodeStream
from xtreamcodeserver.utils.http_utils import HTTPUtils, RangeNotSatisfiable

from .client import TorrentError, TorrentFile

_LOGGER = logging.getLogger(__name__)

# How often the pieces are asked to the torrent client, only while a player waits for one
POLL_SECONDS = 1.0
# While a player waits, it gets TRICKLE_BYTES at this period: silent, the connection would be given up. They come from
# the HELD_BYTES kept back for that.
TRICKLE_SECONDS = 2.0
TRICKLE_BYTES = 1024
HELD_BYTES = 128 * 1024
# Nothing new since this delay: the stream ends
STALLED_SECONDS = 120.0


class TorrentPieces:
    """Which pieces of a torrent can be read. Shared by the streams that play it, asked to the client only when they wait."""

    def __init__(self, client, infohash: str, poll_seconds: float = POLL_SECONDS, clock=time.monotonic):
        self.m_client = client
        self.m_infohash = infohash
        self.m_poll_seconds = poll_seconds
        self.m_clock = clock
        self.m_lock = threading.Lock()
        self.m_polled = None
        self.m_piece_size = 0
        self.m_announced = b""
        # What was announced one poll ago: a piece can be announced just before it is written to the disk
        self.m_readable = b""
        self.m_finished = False

    def refresh(self) -> None:
        with self.m_lock:
            now = self.m_clock()
            if self.m_finished or (self.m_polled is not None and now - self.m_polled < self.m_poll_seconds):
                return
            self.m_polled = now
            try:
                piece_size, announced = self.m_client.get_pieces(self.m_infohash)
            except TorrentError as e:
                self.__refresh_failed(e)
                return
            self.m_readable, self.m_announced, self.m_piece_size = self.m_announced, announced, piece_size

    def __refresh_failed(self, error: TorrentError) -> None:
        try:
            # Many clients are set to remove a torrent once finished
            self.m_finished = self.m_client.get_status(self.m_infohash) is None
        except TorrentError:
            pass
        if not self.m_finished:
            _LOGGER.warning(f"Pieces of {self.m_infohash}: {error}")

    def readable_end(self, file: TorrentFile, position: int) -> int:
        """End of the bytes of `file` that can be read from `position` without a hole (`position`: none)."""
        with self.m_lock:
            if self.m_finished:
                return file.size
            if not self.m_piece_size:
                return position
            first = file.first_piece + position // self.m_piece_size
            missing = self.m_readable.find(0, first, file.last_piece + 1)
            if first >= len(self.m_readable) or missing == first:
                return position
            if missing < 0:
                return file.size
            # A file that starts somewhere in a piece ends each of the next ones as much earlier: up to one piece
            end = (missing - file.first_piece - (0 if file.aligned else 1)) * self.m_piece_size
            return max(position, min(end, file.size))


class GrowingFileStream(IXTreamCodeStream):
    """A file the torrent client is downloading, with byte ranges. Reading waits for the parts that are not there yet."""

    def __init__(self, file: TorrentFile, pieces: TorrentPieces, trickle_seconds: float = TRICKLE_SECONDS,
                 stalled_seconds: float = STALLED_SECONDS, clock=time.monotonic):
        self.m_torrent_file = file
        self.m_pieces = pieces
        self.m_trickle_seconds = trickle_seconds
        self.m_stalled_seconds = stalled_seconds
        self.m_clock = clock
        self.m_opened = False
        self.m_file = None
        self.m_position = 0
        self.m_end = 0
        self.m_seen_end = 0       # How far it could be read the last time something new was there
        self.m_progressed = 0.0   # When that was
        self.m_sent = 0.0         # When bytes were given to the player
        self.m_closing = threading.Event()
        self.m_http_status = HTTPStatus.OK
        self.m_http_headers = {}

    def clone(self) -> "GrowingFileStream":
        return GrowingFileStream(self.m_torrent_file, self.m_pieces, self.m_trickle_seconds, self.m_stalled_seconds, self.m_clock)

    def get_uri(self) -> str:
        return self.m_torrent_file.paths[0]

    def set_uri(self, uri: str) -> None:
        raise NotImplementedError("The torrent client tells where the file is")

    def is_available(self) -> bool:
        return True

    def open(self, http_req_path: str, http_req_headers: dict) -> bool:
        size = self.m_torrent_file.size
        self.m_opened = True
        self.m_http_headers = {"accept-ranges": "bytes"}
        try:
            byte_range = HTTPUtils.parse_range(http_req_headers, size)
        except RangeNotSatisfiable:
            self.m_http_status = HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE
            self.m_http_headers.update({"content-range": f"bytes */{size}", "content-length": 0})
            return True

        first, last = byte_range or (0, size - 1)
        if byte_range is not None:
            self.m_http_status = HTTPStatus.PARTIAL_CONTENT
            self.m_http_headers["content-range"] = f"bytes {first}-{last}/{size}"
        self.m_http_headers["content-type"] = mimetypes.guess_type(self.m_torrent_file.paths[0])[0] or "application/octet-stream"
        self.m_http_headers["content-length"] = last - first + 1
        self.m_position = self.m_seen_end = first
        self.m_end = last + 1
        self.m_progressed = self.m_sent = self.m_clock()
        return True

    def close(self) -> None:
        self.m_closing.set()
        self.m_opened = False
        if self.m_file is not None:
            self.m_file.close()
            self.m_file = None

    def is_opened(self) -> bool:
        return self.m_opened

    def is_end_of_stream(self) -> bool:
        return self.m_position >= self.m_end

    def read_chunk(self, chunk_size: int = 8192) -> bytes:
        """Empty while there is nothing to send. Closes the stream when it cannot go on."""
        count = self.__sendable()
        if count <= 0:
            self.m_pieces.refresh()
            count = self.__sendable()

        now = self.m_clock()
        if count <= 0:
            if now - self.m_progressed >= self.m_stalled_seconds:
                _LOGGER.warning(f"{self.get_uri()}: nothing new for {int(self.m_stalled_seconds)} s, the stream ends")
                self.close()
                return b""
            if now - self.m_sent < self.m_trickle_seconds:
                self.m_closing.wait(min(self.m_trickle_seconds, self.m_pieces.m_poll_seconds) / 2)
                return b""
            count = min(TRICKLE_BYTES, self.__readable())
        else:
            self.m_progressed = now  # The wait starts when there is nothing left, whatever the time a paused player took

        data = self.__read(min(count, chunk_size)) if count > 0 else b""
        if data:
            self.m_sent = now
            self.m_position += len(data)
        elif self.m_opened:
            self.m_closing.wait(min(self.m_trickle_seconds, self.m_pieces.m_poll_seconds) / 2)
        return data

    def get_http_headers(self) -> dict:
        return self.m_http_headers

    def get_http_status_code(self) -> HTTPStatus:
        return self.m_http_status

    def __readable(self) -> int:
        end = min(self.m_pieces.readable_end(self.m_torrent_file, self.m_position), self.m_end)
        if end > self.m_seen_end:
            self.m_seen_end = end
            self.m_progressed = self.m_clock()
        return end - self.m_position

    def __sendable(self) -> int:
        """Bytes that can be sent now, without the ones kept back to be sent while waiting."""
        readable = self.__readable()
        return readable if self.m_position + readable >= self.m_end else readable - HELD_BYTES

    def __read(self, count: int) -> bytes:
        try:
            if self.m_file is None:
                path = next((path for path in self.m_torrent_file.paths if os.path.isfile(path)), None)
                if path is None:
                    return b""  # Being moved: tried again until it is stalled
                # Not buffered: it would read, and keep, bytes that are not downloaded yet
                self.m_file = open(path, "rb", buffering=0)  # noqa: SIM115 closed by close()
            self.m_file.seek(self.m_position)
            return self.m_file.read(count)
        except OSError as e:
            _LOGGER.error(f"{self.get_uri()}: unable to read the file of the torrent client ({type(e).__name__})")
            self.close()
            return b""


class TorrentStream(IXTreamCodeStream):
    """Plays the file of the torrent when it can be read, complete or not, else the video that downloads it and tells the progress.

    The choice is made when a player opens the stream, never before: it costs requests.
    """

    def __init__(self, uri: str, find_file, message_stream: IXTreamCodeStream):
        """uri: names the torrent, whatever is played for it. find_file: callable returning the stream of the file, None when there is none."""
        self.m_uri = uri
        self.m_find_file = find_file
        self.m_message_stream = message_stream
        self.m_stream = message_stream  # The one that is played

    def clone(self) -> "TorrentStream":
        return TorrentStream(self.m_uri, self.m_find_file, self.m_message_stream.clone())

    def open(self, http_req_path: str, http_req_headers: dict) -> bool:
        self.m_stream = self.m_find_file() or self.m_message_stream
        return self.m_stream.open(http_req_path, http_req_headers)

    def close(self) -> None:
        self.m_stream.close()

    def is_open_harmless(self) -> bool:
        return False  # It may start a download

    def is_available(self) -> bool:
        return self.m_message_stream.is_available()

    def get_uri(self) -> str:
        return self.m_uri

    def set_uri(self, uri: str) -> None:
        self.m_uri = uri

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
