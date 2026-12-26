import logging

from xtreamhub.downloads import TorrentDownload, TorrentDownloader
from xtreamhub.livemessage import LiveMessageStream
from xtreamhub.utils.httpclient import HTTPError
from xtreamhub.utils.qbittorrent import QBittorrentError

from .fakes import FakeHTTPClient

TORRENT_URL = "https://c411.org/api?t=get&id=abc&apikey=the-key"


class FakeQBittorrent:
    def __init__(self, torrents=(), error=None):
        self.torrents = set(torrents)
        self.error = error
        self.added = []

    def has_torrent(self, infohash):
        if self.error:
            raise self.error
        return infohash in self.torrents

    def add_torrent(self, torrent, filename, save_path=None, category=None):
        self.added.append((torrent, filename, save_path, category))
        self.torrents.add(filename.removesuffix(".torrent"))
        return True

    def close(self):
        pass


def make_downloader(qbittorrent, routes=None):
    http_client = FakeHTTPClient(routes if routes is not None else {("/api", None): "d8:announce"})
    return TorrentDownloader(qbittorrent, http_client, "/downloads/movies", "xtreamhub"), http_client


def test_the_torrent_is_fetched_then_added_once():
    qbittorrent = FakeQBittorrent()
    downloader, http_client = make_downloader(qbittorrent)

    assert downloader.download("abc", TORRENT_URL) == "Added to download"
    assert downloader.download("abc", TORRENT_URL) == "Already in download"

    assert qbittorrent.added == [(b"d8:announce", "abc.torrent", "/downloads/movies", "xtreamhub")]
    assert len(http_client.requests) == 1  # Not fetched again for the second click
    assert http_client.requests[0][1] == {"t": "get", "id": "abc", "apikey": "the-key"}


def test_failures_are_told_to_the_player_without_secret(caplog):
    with caplog.at_level(logging.INFO):
        down, _ = make_downloader(FakeQBittorrent(error=QBittorrentError("qBittorrent unreachable (ConnectTimeout)")))
        assert down.download("abc", TORRENT_URL) == "Download failed\nqBittorrent unreachable (ConnectTimeout)"

        missing, _ = make_downloader(FakeQBittorrent(), routes={("/api", None): HTTPError("GET https://c411.org/api?apikey=***: HTTP status 404", 404)})
        assert missing.download("abc", TORRENT_URL) == "Download failed\nunable to get the .torrent"

    assert "the-key" not in caplog.text


def test_the_session_tells_the_title_then_the_result():
    downloader, _ = make_downloader(FakeQBittorrent())

    session = TorrentDownload(downloader, "Michael", "abc", TORRENT_URL, None)
    assert session.text() in ("Michael\n\nAdding to download...", "Michael\n\nAdded to download")
    assert session.wait(timeout=5)

    assert session.is_done()
    assert session.text() == "Michael\n\nAdded to download"


def test_an_unexpected_error_ends_the_session_as_failed():
    downloader, _ = make_downloader(FakeQBittorrent(error=RuntimeError("bug")))

    session = TorrentDownload(downloader, "Michael", "abc", TORRENT_URL, None)

    assert session.wait(timeout=5)
    assert session.text() == "Michael\n\nDownload failed"


def test_message_stream_starts_a_download_when_played():
    qbittorrent = FakeQBittorrent()
    downloader, _ = make_downloader(qbittorrent)

    stream = downloader.message_stream("Michael", "abc", TORRENT_URL)
    assert isinstance(stream, LiveMessageStream)
    assert "the-key" not in stream.get_uri()

    session = stream.m_starter.get()  # What opening the stream does
    assert session.wait(timeout=5)
    assert qbittorrent.added
