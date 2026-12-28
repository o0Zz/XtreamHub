"""What a player gets when it plays a media that can be downloaded."""
from http import HTTPStatus

from xtreamcodeserver.interfaces.stream import IXTreamCodeStream


class TorrentStream(IXTreamCodeStream):
    """Plays the file of the torrent when the library already has it, else the video that downloads it and tells the progress.

    The choice is made when a player opens the stream, never before: it costs requests.
    """

    def __init__(self, find_file, message_stream: IXTreamCodeStream):
        """find_file: callable returning the stream of the file, None when there is none."""
        self.m_find_file = find_file
        self.m_message_stream = message_stream
        self.m_stream = message_stream  # The one that is played

    def clone(self) -> "TorrentStream":
        return TorrentStream(self.m_find_file, self.m_message_stream.clone())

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
