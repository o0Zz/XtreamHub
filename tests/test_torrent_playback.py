import pytest
from xtreamcodeserver.stream.filesystemstream import XTreamCodeFileSystemStream

from xtreamhub.torrent import TorrentError, TorrentStatus
from xtreamhub.torrent.downloader import APPEAR_SECONDS, TorrentDownloader
from xtreamhub.torrent.metainfo import main_video_name
from xtreamhub.torrent.playback import TorrentStream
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

    for _ in range(2):
        stream = published.clone()
        assert stream.open("/movie/user/pass/1.mp4", {"range": "bytes=2-5"})
        assert stream.get_http_status_code() == 206
        assert stream.get_http_headers()["content-range"] == "bytes 2-5/10"
        assert stream.read_chunk(100) == b"2345"
        assert stream.is_end_of_stream()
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
    stream = TorrentStream(lambda: None, XTreamCodeFileSystemStream(str(path))).clone()

    assert stream.open("/", {})
    assert stream.read_chunk(100) == b"message"
    stream.close()
    assert not stream.is_opened()
