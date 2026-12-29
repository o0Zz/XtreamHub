"""Download of a torrent asked from a player: playing a c411 movie sends its torrent to the torrent client.

The player gets the file while it is downloaded when the folder of the torrent client can be read from here, else a
LiveMessageStream telling the progress. The finished file lands in the default folder of the torrent client: a filesystem
provider watching that folder, or the one it is moved to, publishes it. Playing the media again then plays that file.
"""
import logging
import os
import threading
import time
import weakref
from collections import deque

from xtreamcodeserver.stream.filesystemstream import XTreamCodeFileSystemStream

from ..streams.livemessage import LiveMessageStream, MessageSession
from ..utils.httpclient import HTTPError
from .client import TorrentError, TorrentFile, TorrentStatus
from .metainfo import is_video_name, main_video_name
from .playback import GrowingFileStream, TorrentPieces, TorrentStream

_LOGGER = logging.getLogger(__name__)

# How often the progress is asked to the torrent client while a player shows it
POLL_SECONDS = 3.0
# Nobody asked for the text since this delay: the player is gone, the progress is not followed anymore (the download
# goes on). Longer than livemessage.REUSE_SECONDS: the next play then starts a new session.
UNWATCHED_SECONDS = 30.0
# A torrent just added can take some time to appear in the torrent client
APPEAR_SECONDS = 30.0
# How long a player waits for the client to start a torrent it just received, before it gets the video instead
FILES_SECONDS = 10.0
HOUR_SECONDS = 3600
DAY_SECONDS = 24 * HOUR_SECONDS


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
                 find_local=None, max_per_hour: int = 0, max_per_day: int = 0):
        """client: torrent.TorrentClientBase. http_client: downloads the .torrent files.
        find_local(file name): stream of the file of that name in the library, None when it is not there.
        max_per_hour, max_per_day: torrents sent at most, for all the users together. 0: no limit."""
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
        self.m_lock = threading.Lock()
        self.m_pieces = weakref.WeakValueDictionary()  # infohash -> TorrentPieces of the streams being played
        self.m_unreadable_folders = set()  # Told once
        self.m_download_lock = threading.Lock()
        self.m_limits = [(count, seconds, name) for count, seconds, name in ((max_per_hour, HOUR_SECONDS, "hour"), (max_per_day, DAY_SECONDS, "day")) if count]
        self.m_sent = deque(maxlen=max(max_per_hour, max_per_day))  # When the last torrents were sent, for the limits

    def close(self) -> None:
        self.m_client.close()

    def stream(self, title: str, infohash: str, torrent_url: str, limiter=None) -> TorrentStream:
        """The stream of a media that can be downloaded: the file when it can be read, else message_stream()."""
        return TorrentStream(lambda: self.find_file(infohash, torrent_url, limiter), self.message_stream(title, infohash, torrent_url, limiter))

    def find_file(self, infohash: str, torrent_url: str, limiter=None):
        """The stream of the file of this torrent: complete, or being downloaded (the torrent is sent when it has to be).
        None when it cannot be read: message_stream() then does the download, or tells what is wrong."""
        try:
            status = self.__status(infohash)
            if status is not None and status.progress >= 1:
                return self.__complete_file(infohash) or self.__library_file(infohash, torrent_url, limiter)
            if status is None and not self.__is_expected(infohash):
                stream = self.__library_file(infohash, torrent_url, limiter)
                if stream is not None or infohash in self.m_known:
                    return stream
            return self.__growing_file(infohash, torrent_url, limiter, status) if self.m_client.HAS_FILES else None
        except TorrentError as e:
            _LOGGER.warning(f"File of {infohash}: {e}")
            return None

    def __library_file(self, infohash: str, torrent_url: str, limiter):
        if self.m_find_local is None:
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

    def __main_file(self, infohash: str) -> TorrentFile | None:
        """The biggest video of a torrent of the client, None when there is none or when its folder cannot be read from here."""
        files = [file for file in self.m_client.get_files(infohash) if file.paths and is_video_name(file.paths[0])]
        if not files:
            return None
        file = max(files, key=lambda file: file.size)
        if not any(os.path.isdir(folder) for folder in file.folders):
            if file.folders not in self.m_unreadable_folders:
                self.m_unreadable_folders.add(file.folders)
                _LOGGER.warning(f"Folder of the torrent client not found here ({', '.join(file.folders)}): downloads are not played before their end")
            return None
        return file

    def __complete_file(self, infohash: str):
        file = self.__main_file(infohash) if self.m_client.HAS_FILES else None
        for path in file.paths if file is not None else ():
            # The size: a file being moved is there twice
            if os.path.isfile(path) and os.path.getsize(path) == file.size and os.access(path, os.R_OK):
                return XTreamCodeFileSystemStream(path)
        return None

    def __growing_file(self, infohash: str, torrent_url: str, limiter, status: TorrentStatus | None):
        if status is None:
            self.download(infohash, torrent_url, limiter)
            if infohash not in self.m_known:
                return None  # Not sent
            # The client may check a torrent it just received before it downloads it
            deadline = self.m_clock() + FILES_SECONDS
            while (status is None or status.note) and self.m_clock() < deadline:
                time.sleep(0.25)
                status = self.__status(infohash)
        elif not status.note:
            self.m_client.prefer_order(infohash)

        if status is None or status.note:
            return None  # Paused, in error...: the video tells it
        file = self.__main_file(infohash)
        if file is None:
            return None

        path = next((path for path in file.paths if os.path.isfile(path)), None)
        if path is not None and not os.access(path, os.R_OK):
            _LOGGER.warning(f"No permission to read '{path}': it is not played before its end")
            return None
        if path is None and status.progress > 0 and any(self.m_client.get_pieces(infohash)[1][file.first_piece:file.last_piece + 1]):
            # The client creates the file with its first piece
            _LOGGER.warning(f"'{file.paths[0]}' not found here: is the folder of the torrent client mounted at the same path?")
            return None

        with self.m_lock:
            pieces = self.m_pieces.get(infohash)
            if pieces is None:
                pieces = self.m_pieces[infohash] = TorrentPieces(self.m_client, infohash)
        _LOGGER.info(f"Download of {infohash}: playing '{file.paths[0]}' while it is downloaded")
        return GrowingFileStream(file, pieces)

    def message_stream(self, title: str, infohash: str, torrent_url: str, limiter=None) -> LiveMessageStream:
        """The stream of a media that can be downloaded: playing it asks for the download and tells its progress.
        torrent_url: where the .torrent is (may hold an API key: never logged as is)."""
        return LiveMessageStream(lambda: TorrentDownload(self, title, infohash, torrent_url, limiter), name=f"download-{infohash}",
                                 ffmpeg=self.m_ffmpeg, font_file=self.m_font_file)

    def download(self, infohash: str, torrent_url: str, limiter=None) -> tuple[str, bool]:
        """Send the torrent to the client unless it is or was there. Returns the text shown to the player, and whether
        that is the end: when it is not, follow() tells what comes next."""
        # A player opens a media several times at once: the torrent is sent once
        with self.m_download_lock:
            return self.__download(infohash, torrent_url, limiter)

    def __download(self, infohash: str, torrent_url: str, limiter) -> tuple[str, bool]:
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

            refusal = self.__limit_reached()
            if refusal is not None:
                _LOGGER.warning(f"Download of {infohash}: not sent, {refusal}")
                return f"Too many downloads\n{refusal}", True

            torrent = self.m_unsent.pop(infohash, None) or self.m_http_client.get_bytes(torrent_url, limiter)
            added = self.m_client.add(torrent, f"{infohash}.torrent")
        except TorrentError as e:
            _LOGGER.error(f"Download of {infohash}: {e}")
            return f"Download failed\n{e}", True
        except HTTPError as e:
            _LOGGER.error(f"Download of {infohash}: unable to get the .torrent ({e})")
            return "Download failed\nunable to get the .torrent", True

        self.m_known[infohash] = self.m_clock()
        if added:
            self.m_sent.append(self.m_known[infohash])
        _LOGGER.info(f"Download of {infohash}: {'added to the torrent client' if added else 'already in the torrent client'}")
        return "Added to download" if added else "Already in download", not self.m_client.HAS_STATUS

    def __limit_reached(self) -> str | None:
        """What to tell when no torrent can be sent now, None when one can."""
        reached = []
        for count, seconds, name in self.m_limits:
            if len(self.m_sent) >= count:
                left = self.m_sent[-count] + seconds - self.m_clock()  # Until the oldest that counts is out of the period
                if left > 0:
                    reached.append((left, f"{count} per {name} at most"))
        if not reached:
            return None
        left, limit = max(reached)
        return f"{limit}, try again in {_duration(int(left) + 1)}"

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
