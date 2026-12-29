import os
import threading
import time

import pytest
from xtreamcodeserver.stream.filesystemstream import XTreamCodeFileSystemStream

from xtreamhub.torrent import TorrentError, TorrentFile, TorrentStatus, playback
from xtreamhub.torrent.downloader import APPEAR_SECONDS, TorrentDownloader
from xtreamhub.torrent.metainfo import main_video_name
from xtreamhub.torrent.playback import GrowingFileStream, TorrentPieces, TorrentStream
from xtreamhub.utils.httpclient import HTTPError

from .fakes import FakeHTTPClient
from .test_downloads import TORRENT_URL, Clock, FakeClient


def bencode(value) -> bytes:
    if isinstance(value, int):
        return b"i%de" % value
    if isinstance(value, str):
        value = value.encode("utf-8")
    if isinstance(value, bytes):
        return b"%d:%s" % (len(value), value)
    if isinstance(value, list):
        return b"l" + b"".join(map(bencode, value)) + b"e"
    return b"d" + b"".join(bencode(key) + bencode(item) for key, item in value.items()) + b"e"


MOVIE = "Michael.2026.1080p.mkv"
TORRENT = bencode({"announce": "http://tracker.example.org", "info": {"length": 10, "name": MOVIE, "piece length": 4}}).decode()


def test_name_of_a_torrent_of_one_file():
    assert main_video_name(TORRENT.encode()) == MOVIE


def test_name_of_the_biggest_video_of_a_torrent():
    files = [{"length": 5, "path": ["Sample", "sample.mkv"]}, {"length": 90, "path": ["Amélie.2001.MKV"]}, {"length": 900, "path": ["extras.zip"]}]

    assert main_video_name(bencode({"info": {"files": files, "name": "Amélie"}})) == "Amélie.2001.MKV"


@pytest.mark.parametrize("torrent", [
    b"", b"<html>", b"d", b"d4:info", b"i5e", b"d4:infoi5ee", b"99:abc", b"-5:abc", b"d4:infod5:filesl1:aeee", b"l" * 100_000,
    bencode({"info": {"length": 10, "name": "archive.rar"}}),
])
def test_no_name_without_video_or_when_it_is_not_a_torrent(torrent):
    assert main_video_name(torrent) is None


class Library:
    """The `find_local` of the application, on a folder."""

    def __init__(self, folder):
        self.folder = folder
        self.asked = []

    def __call__(self, name):
        self.asked.append(name)
        path = self.folder / name
        return XTreamCodeFileSystemStream(str(path)) if path.exists() else None


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path)


def make_downloader(client, library, answer=TORRENT, **kwargs):
    http_client = FakeHTTPClient({("/api", None): answer})
    return TorrentDownloader(client, http_client, find_local=library, **kwargs), http_client


def test_a_file_of_the_library_is_played_and_nothing_is_sent(library):
    (library.folder / MOVIE).write_bytes(b"0123456789")
    client = FakeClient()
    downloader, http_client = make_downloader(client, library)  # New: it does not remember any download

    published = downloader.stream("Michael", "abc", TORRENT_URL)
    assert not published.is_open_harmless()
    assert not library.asked and not http_client.requests  # Nothing before it is played
    assert published.get_uri() == "torrent://abc"  # What the log shows, whatever is played

    for _ in range(2):
        stream = published.clone()
        assert stream.open("/movie/user/pass/1.mp4", {"range": "bytes=2-5"})
        assert stream.get_http_status_code() == 206
        assert stream.get_http_headers()["content-range"] == "bytes 2-5/10"
        assert stream.read_chunk(100) == b"2345"
        assert stream.is_end_of_stream()
        assert stream.get_uri() == "torrent://abc"
        stream.close()

    assert not client.added
    assert len(http_client.requests) == 1  # The .torrent is fetched once


def test_a_finished_torrent_still_in_the_client_plays_the_file_of_the_library(library):
    (library.folder / MOVIE).write_bytes(b"0123456789")
    client = FakeClient()
    client.torrents["abc"] = TorrentStatus(1.0)
    downloader, _ = make_downloader(client, library)

    assert downloader.find_file("abc", TORRENT_URL) is not None


def test_a_file_that_may_not_be_complete_is_not_played(library):
    (library.folder / MOVIE).write_bytes(b"0123456789")
    client, clock = FakeClient(), Clock()
    downloader, http_client = make_downloader(client, library, clock=clock)

    client.torrents["abc"] = TorrentStatus(0.5)
    assert downloader.find_file("abc", TORRENT_URL) is None
    client.error = TorrentError("qBittorrent unreachable")
    assert downloader.find_file("abc", TORRENT_URL) is None
    assert not http_client.requests

    client.error = None
    client.torrents.clear()
    downloader.download("def", TORRENT_URL)
    client.torrents.clear()
    assert downloader.find_file("def", TORRENT_URL) is None  # Just sent, not in the client yet
    clock.now += APPEAR_SECONDS
    assert downloader.find_file("def", TORRENT_URL) is not None


def test_a_file_that_is_nowhere_is_downloaded_with_the_torrent_already_fetched(library):
    client = FakeClient()
    downloader, http_client = make_downloader(client, library)

    assert downloader.find_file("abc", TORRENT_URL) is None
    assert library.asked == [MOVIE]
    assert downloader.download("abc", TORRENT_URL) == ("Added to download", False)

    assert client.added == [(TORRENT.encode(), "abc.torrent")]
    assert len(http_client.requests) == 1


def test_an_unavailable_torrent_file_is_told_by_the_video(library):
    downloader, _ = make_downloader(FakeClient(), library, HTTPError("GET https://c411.org/api?apikey=***: HTTP status 404", 404))

    assert downloader.find_file("abc", TORRENT_URL) is None
    assert downloader.download("abc", TORRENT_URL) == ("Download failed\nunable to get the .torrent", True)


def test_the_video_is_played_when_there_is_no_file(tmp_path):
    path = tmp_path / "message.mp4"
    path.write_bytes(b"message")
    stream = TorrentStream("torrent://abc", lambda: None, XTreamCodeFileSystemStream(str(path))).clone()

    assert stream.open("/", {})
    assert stream.read_chunk(100) == b"message"
    stream.close()
    assert not stream.is_opened()


PIECE = 1000
CONTENT = os.urandom(10_500)


class FilesClient(FakeClient):
    """A client that writes the pieces of one file. `offset`: where the file starts in its first piece."""
    HAS_FILES = True

    def __init__(self, folder, offset=0, name="movie.mkv", folders=None):
        super().__init__()
        self.path = folder / name
        self.offset = offset
        self.states = bytearray((offset + len(CONTENT) + PIECE - 1) // PIECE)
        self.folders = folders or (str(folder),)
        self.file = TorrentFile(tuple(os.path.join(parent, name + suffix) for parent in self.folders for suffix in ("", ".!qB")), self.folders,
                                len(CONTENT), 0, len(self.states) - 1, aligned=offset == 0)
        self.ordered = []
        self.polls = 0

    def write(self, *pieces, path=None):
        path = path or self.path
        if not path.exists():
            path.write_bytes(bytes(len(CONTENT)))  # Full size from the start, with holes
        with open(path, "r+b") as file:
            for piece in pieces:
                start = max(0, piece * PIECE - self.offset)
                file.seek(start)
                file.write(CONTENT[start:(piece + 1) * PIECE - self.offset])
                self.states[piece] = 1

    def get_files(self, infohash):
        return [self.file, TorrentFile((self.file.paths[0] + ".nfo",), self.folders, 10**9, 0, 0, False)]

    def get_pieces(self, infohash):
        if self.error:
            raise self.error
        self.polls += 1
        return PIECE, bytes(self.states)

    def prefer_order(self, infohash):
        self.ordered.append(infohash)


@pytest.fixture(autouse=True)
def small_reserve(monkeypatch):
    monkeypatch.setattr(playback, "HELD_BYTES", 500)
    monkeypatch.setattr(playback, "TRICKLE_BYTES", 10)


def growing(client, stalled_seconds=5.0, trickle_seconds=0.02):
    return GrowingFileStream(client.file, TorrentPieces(client, "abc", poll_seconds=0.005), trickle_seconds, stalled_seconds)


def read_all(stream, on_data=None):
    data = b""
    while stream.is_opened() and not stream.is_end_of_stream():
        chunk = stream.read_chunk(700)
        data += chunk
        if chunk and on_data:
            on_data(data)
    return data


@pytest.mark.parametrize("offset", [0, 1, 400, 999])
def test_a_file_is_played_while_it_is_written(tmp_path, offset):
    client = FilesClient(tmp_path, offset)
    stream = growing(client)
    assert stream.open("/", {})
    assert stream.get_http_status_code() == 200
    assert stream.get_http_headers()["content-length"] == len(CONTENT)
    assert stream.get_http_headers()["content-type"] == "video/x-matroska"

    def download():
        for piece in [0, len(client.states) - 1, *range(1, len(client.states) - 1)]:
            time.sleep(0.02)
            client.write(piece)

    writer = threading.Thread(target=download)
    writer.start()
    data = read_all(stream)
    writer.join()

    assert data == CONTENT  # Never a hole
    stream.close()


@pytest.mark.parametrize("offset", [0, 1, 400, 999])
def test_no_byte_is_readable_before_its_piece(tmp_path, offset):
    client = FilesClient(tmp_path, offset)
    pieces = TorrentPieces(client, "abc", poll_seconds=0)
    for missing in range(len(client.states)):
        client.states[:] = b"\1" * len(client.states)
        client.states[missing] = 0
        pieces.refresh()
        pieces.refresh()
        hole = (max(0, missing * PIECE - offset), (missing + 1) * PIECE - offset)
        for position in range(0, len(CONTENT), 37):
            end = pieces.readable_end(client.file, position)
            assert end >= position
            assert end == position or end <= hole[0] or position >= hole[1]


@pytest.mark.parametrize("header, status, expected, content_range", [
    ("bytes=0-99", 206, CONTENT[:100], "bytes 0-99/10500"),
    ("bytes=4321-6789", 206, CONTENT[4321:6790], "bytes 4321-6789/10500"),
    ("bytes=-300", 206, CONTENT[-300:], "bytes 10200-10499/10500"),
    ("bytes=10500-", 416, b"", "bytes */10500"),
])
def test_ranges(tmp_path, header, status, expected, content_range):
    client = FilesClient(tmp_path)
    client.write(*range(len(client.states)))
    stream = growing(client)

    assert stream.open("/", {"range": header})
    assert stream.get_http_status_code() == status
    assert stream.get_http_headers()["content-range"] == content_range
    assert stream.get_http_headers()["content-length"] == len(expected)
    assert read_all(stream) == expected
    stream.close()


def test_the_player_gets_some_bytes_while_it_waits_then_the_stream_ends(tmp_path):
    client = FilesClient(tmp_path)
    client.write(0, 1)
    stream = growing(client, stalled_seconds=0.4)
    stream.open("/", {})
    sizes = []

    data = read_all(stream, lambda data: sizes.append(len(data)))

    assert data == CONTENT[:len(data)]
    assert 1500 + 3 * 10 <= len(data) <= 2000
    assert sizes[-1] - sizes[-2] == 10
    assert not stream.is_opened()


def test_a_piece_is_read_one_poll_after_it_is_announced(tmp_path):
    client = FilesClient(tmp_path)
    client.write(0)
    pieces = TorrentPieces(client, "abc", poll_seconds=0)

    pieces.refresh()
    assert pieces.readable_end(client.file, 0) == 0
    pieces.refresh()
    assert pieces.readable_end(client.file, 0) == 1000


def test_streams_share_the_requests_and_ask_nothing_when_all_is_there(tmp_path):
    client, clock = FilesClient(tmp_path), Clock()
    client.write(*range(len(client.states)))
    pieces = TorrentPieces(client, "abc", clock=clock)
    for _ in range(5):
        pieces.refresh()
    assert client.polls == 1
    clock.now += 1
    pieces.refresh()

    for _ in range(2):
        stream = GrowingFileStream(client.file, pieces)
        stream.open("/", {})
        assert read_all(stream) == CONTENT
        stream.close()
        assert not stream.is_opened()
    assert client.polls == 2


def test_a_file_moved_and_removed_from_the_client_is_played_to_its_end(tmp_path):
    folders = (str(tmp_path / "incomplete"), str(tmp_path / "done"))
    for folder in folders:
        os.mkdir(folder)
    client = FilesClient(tmp_path, folders=folders)
    written = tmp_path / "incomplete" / "movie.mkv.!qB"
    client.write(0, 1, 2, path=written)
    stream = growing(client)
    stream.open("/", {"range": "bytes=2000-"})
    assert stream.read_chunk(10) == b""  # The file is not open yet

    client.write(*range(3, len(client.states)), path=written)
    written.rename(tmp_path / "done" / "movie.mkv")
    client.error, status = TorrentError("qBittorrent answered HTTP 404"), client.get_status
    client.get_status = lambda infohash: None

    assert status is not None
    assert read_all(stream) == CONTENT[2000:]
    stream.close()


def test_playing_sends_the_torrent_and_reads_its_file(tmp_path, library):
    client = FilesClient(tmp_path)
    downloader, _ = make_downloader(client, library)

    stream = downloader.stream("Michael", "abc", TORRENT_URL).clone()
    assert stream.open("/", {})
    assert isinstance(stream.m_stream, GrowingFileStream)
    assert stream.get_http_headers()["content-length"] == len(CONTENT)
    stream.close()

    assert len(client.added) == 1
    client.torrents["abc"] = TorrentStatus(0.3)
    client.write(0)
    first, second = (downloader.find_file("abc", TORRENT_URL) for _ in range(2))
    assert first.m_pieces is second.m_pieces
    assert len(client.added) == 1
    assert client.ordered == ["abc", "abc"]  # It was there: maybe added by hand


def test_a_finished_torrent_plays_the_file_of_the_client(tmp_path, library):
    client = FilesClient(tmp_path)
    client.write(*range(len(client.states)))
    client.torrents["abc"] = TorrentStatus(1.0)
    downloader, http_client = make_downloader(client, library)

    assert downloader.find_file("abc", TORRENT_URL).get_uri() == str(client.path)
    assert not http_client.requests

    client.path.write_bytes(b"part of it")  # Being copied elsewhere
    assert downloader.find_file("abc", TORRENT_URL) is None


@pytest.mark.parametrize("prepare", [
    lambda client: client.torrents.update(abc=TorrentStatus(0.3, note="paused")),
    lambda client: setattr(client, "error", TorrentError("qBittorrent refused the login")),
    lambda client: setattr(client, "get_files", lambda infohash: []),
    lambda client: client.path.parent.rename(client.path.parent.with_name("not mounted")),
    lambda client: client.path.unlink(),  # Another folder is mounted there
], ids=["paused", "refused", "no video", "no folder", "other folder"])
def test_the_video_tells_the_progress_when_the_file_cannot_be_read(tmp_path, library, prepare):
    folder = tmp_path / "downloads"
    folder.mkdir()
    client = FilesClient(folder)
    client.write(0, 1)
    client.torrents["abc"] = TorrentStatus(0.3)
    downloader, _ = make_downloader(client, library)
    assert downloader.find_file("abc", TORRENT_URL) is not None

    prepare(client)

    assert downloader.find_file("abc", TORRENT_URL) is None
