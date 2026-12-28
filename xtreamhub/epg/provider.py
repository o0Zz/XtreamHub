import logging
import threading
import urllib.parse
import xml.etree.ElementTree as ET
from abc import abstractmethod

from ..utils.httpclient import HTTPError
from ..utils.stopwatch import Stopwatch
from ..utils.threadstoppable import ThreadStoppable
from .parser import parse_xmltv

_LOGGER = logging.getLogger(__name__)


class XMLTVProviderError(Exception):
    """The EPG could not be loaded. The previous one is kept."""


class XMLTVProviderBase(ThreadStoppable):
    """A source of TV programmes (EPG), refreshed periodically on its own thread."""

    def __init__(self, name, refresh_period_seconds, onrefresh_done_cb):
        ThreadStoppable.__init__(self)
        self.m_name = name
        self.m_xmltv_channel_list = None  # Waiting for its publication
        self.m_channel_count = 0
        self.m_xmltv_channel_list_lock = threading.Lock()
        self.m_onrefresh_done_cb = onrefresh_done_cb
        self.m_refresh_period_seconds = refresh_period_seconds

    def get_name(self):
        return self.m_name

    def take_xmltv_channel_list(self) -> dict | None:
        """channel id -> XMLTV_EPGChannel of the last successful refresh, None when it was already taken: a guide is big, the
        provider does not keep a second one next to what the server publishes."""
        with self.m_xmltv_channel_list_lock:
            channels, self.m_xmltv_channel_list = self.m_xmltv_channel_list, None
            return channels

    def get_channel_count(self) -> int:
        """Channels of the last successful refresh."""
        with self.m_xmltv_channel_list_lock:
            return self.m_channel_count

    def force_refresh(self) -> None:
        """Refresh now instead of waiting for the period. Thread safe, returns at once."""
        self.signal()

    def on_run(self):
        while self.is_running():
            ok = False
            try:
                self.refresh()
                ok = True
            except XMLTVProviderError as e:
                _LOGGER.error(f"{self.m_name}: Refresh failed, keeping the previous EPG ({e})")
            except Exception:
                _LOGGER.exception(f"{self.m_name}: Exception while refreshing, keeping the previous EPG")

            self.sleep_until_refresh(self.m_refresh_period_seconds, ok)

    def refresh(self) -> None:
        xmltv_channel_list = self._reload()

        with self.m_xmltv_channel_list_lock:
            self.m_xmltv_channel_list = xmltv_channel_list
            self.m_channel_count = len(xmltv_channel_list)

        if self.m_onrefresh_done_cb is not None:
            self.m_onrefresh_done_cb(self)

    @abstractmethod
    def _reload(self) -> dict:
        """Return channel id -> XMLTV_EPGChannel. Raise XMLTVProviderError when the source cannot be read."""
        raise NotImplementedError("Must be implemented by Subclasses !")


class XMLTVProviderXTreamCode(XMLTVProviderBase):
    """EPG of an Xtream Codes server (xmltv.php)."""

    def __init__(self, name, uri, username, password, refresh_period_seconds, onrefresh_done_cb, http_client, limiter=None, override_timezone=None):
        """
        http_client: utils.httpclient.HTTPClient.
        limiter: ConnectionLimiter of the server when it limits its connections, or None.
        override_timezone: datetime.timezone replacing the one announced by the server, or None.
        """
        _LOGGER.info(f"Loading xmltv_provider xtreamcode => {uri}")
        self.m_uri = uri.rstrip("/")
        self.m_username = username
        self.m_password = password
        self.m_http_client = http_client
        self.m_limiter = limiter
        self.m_override_timezone = override_timezone
        XMLTVProviderBase.__init__(self, name, refresh_period_seconds, onrefresh_done_cb)

    def _reload(self) -> dict:
        _LOGGER.info(f"Refreshing xmltv_provider xtreamcode (URL: {self.m_uri})")
        watch = Stopwatch()

        url = f"{self.m_uri}/xmltv.php?{urllib.parse.urlencode({'username': self.m_username, 'password': self.m_password})}"
        try:
            xmltv = self.m_http_client.get_text(url, self.m_limiter, self.is_stop_requested, timeout_seconds=120)
        except HTTPError as e:
            raise XMLTVProviderError(f"unable to download the EPG ({e})") from None

        _LOGGER.info(f"XMLTV downloaded in {watch.lap('download'):.2f} s (URL: {self.m_uri}), parsing it...")

        try:
            channels = parse_xmltv(xmltv, self.m_override_timezone)
        except ET.ParseError as e:
            raise XMLTVProviderError(f"invalid XMLTV ({e})") from None

        watch.lap("parsing")
        _LOGGER.info(f"XMLTV {len(channels)} channel loaded in {watch} (URL: '{self.m_uri}')")
        return channels
