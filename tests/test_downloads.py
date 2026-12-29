import logging
import time

import pytest

from xtreamhub.torrent.downloader import APPEAR_SECONDS, TorrentDownload, TorrentDownloader, progress_text
from xtreamhub.streams.livemessage import LiveMessageStream
from xtreamhub.torrent import TorrentClientBase, TorrentError, TorrentStatus
from xtreamhub.utils.httpclient import HTTPError

from .fakes import FakeHTTPClient

TORRENT_URL = "https://c411.org/api?t=get&id=abc&apikey=the-key"


class FakeClient(TorrentClientBase):
    HAS_STATUS = True

    def __init__(self, error=None):
        self.torrents = {}
        self.error = error
        self.added = []

    def get_status(self, infohash):
        if self.error:
            raise self.error
        return self.torrents.get(infohash)

    def add(self, torrent, filename):
        if self.error:
            raise self.error
        self.added.append((torrent, filename))
        self.torrents[filename.removesuffix(".torrent")] = TorrentStatus(0.0)
        return True


class SendOnlyClient(FakeClient):
    HAS_STATUS = False

    def get_status(self, infohash):
        raise AssertionError("not available")


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def make_downloader(client, routes=None, clock=time.monotonic):
    http_client = FakeHTTPClient(routes if routes is not None else {("/api", None): "d8:announce"})
    return TorrentDownloader(client, http_client, clock=clock), http_client


def test_the_torrent_is_fetched_then_added_once():
    client = FakeClient()
    downloader, http_client = make_downloader(client)

    assert downloader.download("abc", TORRENT_URL) == ("Added to download", False)
    client.torrents["abc"] = TorrentStatus(0.42, 8_500_000, 360)
    assert downloader.download("abc", TORRENT_URL) == ("Downloading 42%\n8.5 MB/s - 6 min left", False)

    assert client.added == [(b"d8:announce", "abc.torrent")]
    assert len(http_client.requests) == 1  # Not fetched again for the second click
    assert http_client.requests[0][1] == {"t": "get", "id": "abc", "apikey": "the-key"}


def test_a_finished_torrent_removed_by_the_client_is_not_downloaded_again():
    client = FakeClient()
    downloader, _ = make_downloader(client)
    downloader.download("abc", TORRENT_URL)
    assert downloader.follow("abc") == ("Downloading 0%\nwaiting for sources", False)

    client.torrents.clear()

    assert downloader.follow("abc") == ("Download finished", True)
    assert downloader.download("abc", TORRENT_URL) == ("Already downloaded", True)
    assert len(client.added) == 1


def test_a_finished_torrent_kept_by_the_client():
    client = FakeClient()
    client.torrents["abc"] = TorrentStatus(1.0)
    downloader, _ = make_downloader(client)

    assert downloader.follow("abc") == ("Download finished", True)
    assert downloader.download("abc", TORRENT_URL) == ("Already downloaded", True)
    assert not client.added


def test_a_torrent_just_added_can_take_time_to_appear():
    client, clock = FakeClient(), Clock()
    downloader, _ = make_downloader(client, clock=clock)
    downloader.download("abc", TORRENT_URL)
    client.torrents.clear()

    assert downloader.follow("abc") == ("Added to download", False)
    assert downloader.download("abc", TORRENT_URL) == ("Added to download", False)
    clock.now += APPEAR_SECONDS
    assert downloader.follow("abc") == ("Download finished", True)
    assert len(client.added) == 1


def test_a_client_without_status_only_receives_the_torrent():
    client = SendOnlyClient()
    downloader, _ = make_downloader(client)

    assert downloader.download("abc", TORRENT_URL) == ("Added to download", True)
    assert downloader.download("abc", TORRENT_URL) == ("Already in download", True)
    assert len(client.added) == 1


@pytest.mark.parametrize("status, text", [
    (TorrentStatus(0.999, 1_000_000, 45), "Downloading 99%\n1.0 MB/s - 45 s left"),
    (TorrentStatus(0.1, 1_000_000, 3900), "Downloading 10%\n1.0 MB/s - 1 h 05 left"),
    (TorrentStatus(0.1, 1_000_000), "Downloading 10%\n1.0 MB/s"),
    (TorrentStatus(0.1, note="paused"), "Downloading 10%\npaused"),
])
def test_progress_text(status, text):
    assert progress_text(status) == text


def test_failures_are_told_to_the_player_without_secret(caplog):
    with caplog.at_level(logging.INFO):
        down, _ = make_downloader(FakeClient(error=TorrentError("qBittorrent unreachable (ConnectTimeout)")))
        assert down.download("abc", TORRENT_URL) == ("Download failed\nqBittorrent unreachable (ConnectTimeout)", True)
        assert down.follow("abc") == ("Added to download, progress unknown\nqBittorrent unreachable (ConnectTimeout)", True)

        missing, _ = make_downloader(FakeClient(), routes={("/api", None): HTTPError("GET https://c411.org/api?apikey=***: HTTP status 404", 404)})
        assert missing.download("abc", TORRENT_URL) == ("Download failed\nunable to get the .torrent", True)

    assert "the-key" not in caplog.text


def wait_for(condition):
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_the_session_follows_the_download_until_its_end():
    client = FakeClient()
    downloader, _ = make_downloader(client)

    session = TorrentDownload(downloader, "Michael", "abc", TORRENT_URL, None, poll_seconds=0.01)
    assert session.wait(timeout=5) is False  # Something to show, not the end
    client.torrents["abc"] = TorrentStatus(0.5, note="paused")
    wait_for(lambda: session.text() == "Michael\n\nDownloading 50%\npaused")
    client.torrents.clear()
    wait_for(session.is_done)

    assert session.text() == "Michael\n\nDownload finished"


def test_a_download_nobody_watches_is_not_followed_anymore():
    client = FakeClient()
    downloader, _ = make_downloader(client)

    session = TorrentDownload(downloader, "Michael", "abc", TORRENT_URL, None, poll_seconds=0.01, unwatched_seconds=0.05)

    wait_for(session.is_done)
    assert "abc" in client.torrents  # The download itself goes on


def test_an_unexpected_error_ends_the_session_as_failed():
    downloader, _ = make_downloader(FakeClient(error=RuntimeError("bug")))

    session = TorrentDownload(downloader, "Michael", "abc", TORRENT_URL, None)

    assert session.wait(timeout=5)
    assert session.text() == "Michael\n\nDownload failed"


def test_message_stream_starts_a_download_when_played():
    client = FakeClient()
    downloader, _ = make_downloader(client)

    stream = downloader.message_stream("Michael", "abc", TORRENT_URL)
    assert isinstance(stream, LiveMessageStream)
    assert "the-key" not in stream.get_uri()

    session = stream.m_starter.get()  # What opening the stream does
    session.wait(timeout=5)
    assert client.added


def test_downloads_are_limited_per_hour_and_per_day():
    client, clock = FakeClient(), Clock()
    http_client = FakeHTTPClient({("/api", None): "d8:announce"})
    downloader = TorrentDownloader(client, http_client, clock=clock, max_per_hour=2, max_per_day=3)

    assert downloader.download("a", TORRENT_URL)[0] == "Added to download"
    clock.now += 600
    assert downloader.download("b", TORRENT_URL)[0] == "Added to download"
    fetched = len(http_client.requests)
    assert downloader.download("c", TORRENT_URL) == ("Too many downloads\n2 per hour at most, try again in 50 min", True)
    assert len(http_client.requests) == fetched  # Nothing asked to the site
    assert downloader.find_file("c", TORRENT_URL) is None  # The player gets the video that tells it
    # What was sent before can still be played
    assert downloader.download("a", TORRENT_URL) == ("Downloading 0%\nwaiting for sources", False)

    clock.now += 3000
    assert downloader.download("c", TORRENT_URL)[0] == "Added to download"
    clock.now += 3600
    assert downloader.download("d", TORRENT_URL) == ("Too many downloads\n3 per day at most, try again in 22 h 00", True)
    clock.now += 22 * 3600
    assert downloader.download("d", TORRENT_URL)[0] == "Added to download"
    assert [name for _, name in client.added] == ["a.torrent", "b.torrent", "c.torrent", "d.torrent"]


def test_a_failed_download_does_not_count_in_the_limit():
    client = FakeClient()
    downloader = TorrentDownloader(client, FakeHTTPClient({("/api", None): "d8:announce"}), max_per_hour=1)
    client.error = TorrentError("refused")
    assert downloader.download("a", TORRENT_URL)[0].startswith("Download failed")
    client.error = None
    assert downloader.download("b", TORRENT_URL)[0] == "Added to download"
    assert downloader.download("c", TORRENT_URL)[0].startswith("Too many downloads")
