"""Download of a torrent asked from a player: playing a c411 movie sends its torrent to the torrent client.

The player sees a LiveMessageStream telling the progress of the download. The finished file lands in the default
folder of the torrent client: a filesystem provider watching that folder, or the one it is moved to, publishes it.
Playing the media again then plays that file.
"""
import logging
import threading
import time

from ..streams.livemessage import LiveMessageStream, MessageSession
from ..utils.httpclient import HTTPError
from .client import TorrentError, TorrentStatus
from .metainfo import main_video_name
from .playback import TorrentStream

_LOGGER = logging.getLogger(__name__)

# How often the progress is asked to the torrent client while a player shows it
POLL_SECONDS = 3.0
# Nobody asked for the text since this delay: the player is gone, the progress is not followed anymore (the download
# goes on). Longer than livemessage.REUSE_SECONDS: the next play then starts a new session.
UNWATCHED_SECONDS = 30.0
# A torrent just added can take some time to appear in the torrent client
APPEAR_SECONDS = 30.0


def _duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    return f"{seconds // 3600} h {seconds % 3600 // 60:02d}"


def progress_text(status: TorrentStatus) -> str:
    title = f"Downloading {int(status.progress * 100)}%"
    if status.note:
        return f"{title}\n{status.note}"
    if status.speed <= 0:
        return f"{title}\nwaiting for sources"
    eta = f" - {_duration(status.eta_seconds)} left" if status.eta_seconds is not None else ""
    return f"{title}\n{status.speed / 1_000_000:.1f} MB/s{eta}"


class TorrentDownload(MessageSession):
    """One request: runs on its own thread so the video starts at once, its text tells where it is."""

    def __init__(self, downloader, title: str, infohash: str, torrent_url: str, limiter, poll_seconds: float = POLL_SECONDS,
                 unwatched_seconds: float = UNWATCHED_SECONDS):
        self.m_title = title
        self.m_status = "Adding to download..."
        self.m_poll_seconds = poll_seconds
        self.m_unwatched_seconds = unwatched_seconds
        self.m_last_asked = time.monotonic()
        self.m_answered = threading.Event()  # There is something to tell, over or not
        self.m_done = threading.Event()
        threading.Thread(target=self.__run, args=(downloader, infohash, torrent_url, limiter), name=f"Download-{infohash[:8]}", daemon=True).start()

    def text(self) -> str:
        self.m_last_asked = time.monotonic()
        return f"{self.m_title}\n\n{self.m_status}"

    def is_done(self) -> bool:
        return self.m_done.is_set()

    def wait(self, timeout=None) -> bool:
        self.m_answered.wait(timeout)
        return self.is_done()

    def __run(self, downloader, infohash, torrent_url, limiter) -> None:
        try:
            self.m_status, done = downloader.download(infohash, torrent_url, limiter)
            self.m_answered.set()
            while not done and time.monotonic() - self.m_last_asked < self.m_unwatched_seconds:
                time.sleep(self.m_poll_seconds)
                self.m_status, done = downloader.follow(infohash)
        except Exception:
            _LOGGER.exception(f"Download of '{self.m_title}' ({infohash}) failed")
            self.m_status = "Download failed"
        finally:
            self.m_done.set()
            self.m_answered.set()


class TorrentDownloader:
    """Sends torrents to the torrent client. Shared by the providers whose media can be downloaded.

    It remembers, until XtreamHub restarts, the torrents it sent or saw in the client: one that is not there anymore
    is a finished download (many clients are set to remove a torrent once finished), never downloaded a second time.
    """

    def __init__(self, client, http_client, ffmpeg: str = "ffmpeg", font_file: str | None = None, clock=time.monotonic,
                 find_local=None):
        """client: torrent.TorrentClientBase. http_client: downloads the .torrent files.
        find_local(file name): stream of the file of that name in the library, None when it is not there."""
        self.m_client = client
        self.m_http_client = http_client
        self.m_ffmpeg = ffmpeg
        self.m_font_file = font_file
        self.m_clock = clock
        # infohash -> when it was sent, None once seen in the client
        self.m_known = {}
        self.m_find_local = find_local
        self.m_file_names = {}  # infohash -> name of its video, None without video. Kept to fetch each .torrent once
        self.m_unsent = {}      # infohash -> .torrent fetched for its name, until it is sent

    def close(self) -> None:
        self.m_client.close()

    def stream(self, title: str, infohash: str, torrent_url: str, limiter=None) -> TorrentStream:
        """The stream of a media that can be downloaded: the file when the library has it, else message_stream()."""
        return TorrentStream(lambda: self.find_file(infohash, torrent_url, limiter), self.message_stream(title, infohash, torrent_url, limiter))

    def find_file(self, infohash: str, torrent_url: str, limiter=None):
        """The stream of the file of this torrent when it was downloaded and the library has it, else None."""
        if self.m_find_local is None:
            return None
        try:
            status = self.__status(infohash)
        except TorrentError:
            return None  # The file may be there and not complete: download() tells what is wrong with the client
        if (status is not None and status.progress < 1) or (status is None and self.__is_expected(infohash)):
            return None

        if infohash not in self.m_file_names:
            try:
                torrent = self.m_http_client.get_bytes(torrent_url, limiter)
            except HTTPError as e:
                _LOGGER.warning(f"File of {infohash}: unable to get the .torrent ({e})")
                return None
            self.m_file_names[infohash] = main_video_name(torrent)
            self.m_unsent[infohash] = torrent

        file_name = self.m_file_names[infohash]
        stream = self.m_find_local(file_name) if file_name else None
        if stream is not None:
            self.m_unsent.pop(infohash, None)
            _LOGGER.info(f"Download of {infohash}: already in the library, playing '{file_name}'")
        return stream

    def message_stream(self, title: str, infohash: str, torrent_url: str, limiter=None) -> LiveMessageStream:
        """The stream of a media that can be downloaded: playing it asks for the download and tells its progress.
        torrent_url: where the .torrent is (may hold an API key: never logged as is)."""
        return LiveMessageStream(lambda: TorrentDownload(self, title, infohash, torrent_url, limiter), name=f"download-{infohash}",
                                 ffmpeg=self.m_ffmpeg, font_file=self.m_font_file)

    def download(self, infohash: str, torrent_url: str, limiter=None) -> tuple[str, bool]:
        """Send the torrent to the client unless it is or was there. Returns the text shown to the player, and whether
        that is the end: when it is not, follow() tells what comes next."""
        try:
            status = self.__status(infohash)
            if status is not None:
                return ("Already downloaded", True) if status.progress >= 1 else (progress_text(status), False)
            if infohash in self.m_known:
                if not self.m_client.HAS_STATUS:
                    return "Already in download", True
                if self.__is_expected(infohash):
                    return "Added to download", False
                _LOGGER.info(f"Download of {infohash}: already done, not sent again")
                return "Already downloaded", True

            torrent = self.m_unsent.pop(infohash, None) or self.m_http_client.get_bytes(torrent_url, limiter)
            added = self.m_client.add(torrent, f"{infohash}.torrent")
        except TorrentError as e:
            _LOGGER.error(f"Download of {infohash}: {e}")
            return f"Download failed\n{e}", True
        except HTTPError as e:
            _LOGGER.error(f"Download of {infohash}: unable to get the .torrent ({e})")
            return "Download failed\nunable to get the .torrent", True

        self.m_known[infohash] = self.m_clock()
        _LOGGER.info(f"Download of {infohash}: {'added to the torrent client' if added else 'already in the torrent client'}")
        return "Added to download" if added else "Already in download", not self.m_client.HAS_STATUS

    def follow(self, infohash: str) -> tuple[str, bool]:
        """Where a download that was sent is. Same answer as download()."""
        try:
            status = self.__status(infohash)
        except TorrentError as e:
            # Not tried again: a client bans the address that repeats a refused login
            _LOGGER.warning(f"Progress of {infohash}: {e}")
            return f"Added to download, progress unknown\n{e}", True
        if status is None:
            return ("Added to download", False) if self.__is_expected(infohash) else ("Download finished", True)
        return ("Download finished", True) if status.progress >= 1 else (progress_text(status), False)

    def __status(self, infohash: str) -> TorrentStatus | None:
        if not self.m_client.HAS_STATUS:
            return None
        status = self.m_client.get_status(infohash)
        if status is not None:
            self.m_known[infohash] = None
        return status

    def __is_expected(self, infohash: str) -> bool:
        """Sent a moment ago and never seen: not there yet, rather than not there anymore."""
        sent = self.m_known.get(infohash)
        return sent is not None and self.m_clock() - sent < APPEAR_SECONDS
