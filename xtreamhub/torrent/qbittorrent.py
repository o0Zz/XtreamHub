"""Minimal client of the qBittorrent Web API (v2): add a torrent, tell where it is.

https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-(qBittorrent-4.1)
"""
import json
import logging
import threading

import requests

from .client import TorrentClientBase, TorrentError, TorrentStatus

_LOGGER = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15
# What qBittorrent answers when it does not know the time left
ETA_UNKNOWN = 8640000

# State of a torrent -> what to tell. The others are a normal download
_NOTES = {
    "error": "error, see qBittorrent",
    "missingFiles": "error, see qBittorrent",
    "pausedDL": "paused",
    "stoppedDL": "paused",
    "queuedDL": "queued",
    "checkingDL": "checking the files",
    "checkingResumeData": "checking the files",
    "moving": "moving the files",
}


class QBittorrentClient(TorrentClientBase):
    HAS_STATUS = True

    def __init__(self, uri: str, username: str | None = None, password: str | None = None, verify_https: bool = True):
        """username None: qBittorrent lets this host in without login (Web UI "bypass authentication" options)."""
        self.m_uri = uri.rstrip("/")
        self.m_username = username
        self.m_password = password
        self.m_session = requests.Session()
        self.m_session.verify = verify_https
        # Several players may click at the same time: one login, one request at a time
        self.m_lock = threading.Lock()
        self.m_logged_in = False

    def close(self) -> None:
        self.m_session.close()

    def get_status(self, infohash: str) -> TorrentStatus | None:
        response = self.__request("GET", "/api/v2/torrents/info", params={"hashes": infohash.lower()})
        try:
            torrents = json.loads(response.text)
            if not torrents:
                return None
            torrent = torrents[0]
            eta = torrent.get("eta")
            return TorrentStatus(progress=float(torrent["progress"]), speed=int(torrent.get("dlspeed") or 0),
                                 eta_seconds=int(eta) if eta is not None and 0 <= eta < ETA_UNKNOWN else None,
                                 note=_NOTES.get(torrent.get("state")))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise TorrentError("unexpected answer of qBittorrent") from None

    def add(self, torrent: bytes, filename: str) -> bool:
        """Add the content of a .torrent file, saved in the default folder of qBittorrent. Returns False when qBittorrent already has it."""
        response = self.__request("POST", "/api/v2/torrents/add",
                                  files={"torrents": (filename, torrent, "application/x-bittorrent")}, accepted=(409,))
        if response.status_code == 409:
            return False  # qBittorrent 5: the torrent is already there
        if response.text.strip() == "Fails.":
            raise TorrentError("qBittorrent refused the torrent")
        try:
            # Recent versions answer counts instead of "Ok."
            counts = json.loads(response.text)
        except ValueError:
            return True
        if isinstance(counts, dict) and counts.get("failure_count") and not counts.get("success_count") and not counts.get("pending_count"):
            raise TorrentError("qBittorrent refused the torrent")
        return True

    def __request(self, method: str, path: str, accepted=(), **kwargs) -> requests.Response:
        with self.m_lock:
            if not self.m_logged_in:
                self.__login()

            response = self.__send(method, path, **kwargs)
            if response.status_code == 403 and self.m_username is not None:
                # The session expired (qBittorrent restarted, timeout): once more with a new one
                self.__login()
                response = self.__send(method, path, **kwargs)

        if response.status_code // 100 != 2 and response.status_code not in accepted:
            raise TorrentError(f"qBittorrent answered HTTP {response.status_code}")
        return response

    def __login(self) -> None:
        if self.m_username is None:
            self.m_logged_in = True
            return

        response = self.__send("POST", "/api/v2/auth/login", data={"username": self.m_username, "password": self.m_password or ""})
        if response.status_code == 403:
            raise TorrentError("qBittorrent banned this address (too many failed logins)")
        # Accepted: 200 "Ok." or, recent versions, 204 without text. Refused: 200 "Fails." or, recent versions, 401
        if response.status_code // 100 != 2 or response.text.strip() not in ("Ok.", ""):
            raise TorrentError("qBittorrent refused the login (check username / password)")
        self.m_logged_in = True
        _LOGGER.info(f"Logged in to qBittorrent {self.m_uri}")

    def __send(self, method: str, path: str, **kwargs) -> requests.Response:
        try:
            return self.m_session.request(method, self.m_uri + path, timeout=TIMEOUT_SECONDS, **kwargs)
        except requests.exceptions.RequestException as e:
            # The text of these exceptions can hold the request: only their type is reported
            raise TorrentError(f"qBittorrent unreachable ({type(e).__name__})") from None
