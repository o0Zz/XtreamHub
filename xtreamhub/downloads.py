"""Download of a torrent asked from a player: playing a c411 movie sends its torrent to qBittorrent.

The player sees a LiveMessageStream telling what happened ("Added to download"...). The finished file lands in
the save path of qBittorrent: a filesystem provider watching that folder publishes it.
"""
import logging
import threading

from .livemessage import LiveMessageStream, MessageSession
from .utils.httpclient import HTTPError
from .utils.qbittorrent import QBittorrentError

_LOGGER = logging.getLogger(__name__)


class TorrentDownload(MessageSession):
    """One request: runs on its own thread so the video starts at once, its text tells where it is."""

    def __init__(self, downloader, title: str, infohash: str, torrent_url: str, limiter):
        self.m_title = title
        self.m_status = "Adding to download..."
        self.m_done = threading.Event()
        threading.Thread(target=self.__run, args=(downloader, infohash, torrent_url, limiter), name=f"Download-{infohash[:8]}", daemon=True).start()

    def text(self) -> str:
        return f"{self.m_title}\n\n{self.m_status}"

    def is_done(self) -> bool:
        return self.m_done.is_set()

    def wait(self, timeout=None) -> bool:
        return self.m_done.wait(timeout)

    def __run(self, downloader, infohash, torrent_url, limiter) -> None:
        try:
            self.m_status = downloader.download(infohash, torrent_url, limiter)
        except Exception:
            _LOGGER.exception(f"Download of '{self.m_title}' ({infohash}) failed")
            self.m_status = "Download failed"
        finally:
            self.m_done.set()


class TorrentDownloader:
    """Sends torrents to qBittorrent. Shared by the providers whose media can be downloaded."""

    def __init__(self, qbittorrent, http_client, save_path: str | None = None, category: str | None = None,
                 ffmpeg: str = "ffmpeg", font_file: str | None = None):
        """qbittorrent: utils.qbittorrent.QBittorrentClient. http_client: downloads the .torrent files."""
        self.m_qbittorrent = qbittorrent
        self.m_http_client = http_client
        self.m_save_path = save_path
        self.m_category = category
        self.m_ffmpeg = ffmpeg
        self.m_font_file = font_file

    def close(self) -> None:
        self.m_qbittorrent.close()

    def message_stream(self, title: str, infohash: str, torrent_url: str, limiter=None) -> LiveMessageStream:
        """The stream of a media that can be downloaded: playing it asks for the download and tells the result.
        torrent_url: where the .torrent is (may hold an API key: never logged as is)."""
        return LiveMessageStream(lambda: TorrentDownload(self, title, infohash, torrent_url, limiter), name=f"download-{infohash}",
                                 ffmpeg=self.m_ffmpeg, font_file=self.m_font_file)

    def download(self, infohash: str, torrent_url: str, limiter=None) -> str:
        """Send the torrent to qBittorrent unless it is there already. Returns the text shown to the player."""
        try:
            if self.m_qbittorrent.has_torrent(infohash):
                _LOGGER.info(f"Download of {infohash}: already in qBittorrent")
                return "Already in download"

            torrent = self.m_http_client.get_bytes(torrent_url, limiter)
            added = self.m_qbittorrent.add_torrent(torrent, f"{infohash}.torrent", self.m_save_path, self.m_category)
        except QBittorrentError as e:
            _LOGGER.error(f"Download of {infohash}: {e}")
            return f"Download failed\n{e}"
        except HTTPError as e:
            _LOGGER.error(f"Download of {infohash}: unable to get the .torrent ({e})")
            return "Download failed\nunable to get the .torrent"

        _LOGGER.info(f"Download of {infohash}: {'added to qBittorrent' if added else 'already in qBittorrent'}")
        return "Added to download" if added else "Already in download"
