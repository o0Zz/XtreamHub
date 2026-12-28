import logging
import urllib.parse

from xtreamcodeserver.stream.httpredirectstream import XTreamCodeHTTPRedirectStream
from xtreamcodeserver.stream.httpstream import XTreamCodeHTTPStream

from ..media import MediaBase, MediaType
from ..streams.limited import limit_stream
from ..utils.filenameparser import FileNameParser
from ..utils.m3u import M3u
from ..utils.redact import redact_url
from .base import ProviderBase, ProviderError, metadata_from_name, playlist_media_type

_LOGGER = logging.getLogger(__name__)


class ProviderM3u(ProviderBase):
    """Media listed by a m3u playlist (local file or URL)."""

    def __init__(self, name, uri, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb, http_client=None, limiter=None):
        """
        http_client: utils.httpclient.HTTPClient, needed when uri is an URL.
        limiter: ConnectionLimiter shared by everything that connects to the server of the playlist, or None.
        """
        _LOGGER.info(f"Loading media_provider m3u => {redact_url(uri)}")
        self.m_uri = uri
        self.m_http_client = http_client
        self.m_limiter = limiter
        ProviderBase.__init__(self, name, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb)

    def _reload(self):
        _LOGGER.info(f"Refreshing media_provider m3u => {redact_url(self.m_uri)}")

        m3u = M3u()
        if not m3u.load(self.m_uri, self.m_http_client, self.m_limiter, self.is_stop_requested):
            raise ProviderError(f"unable to load playlist {redact_url(self.m_uri)}")

        media_list = []
        for m3u_entry in m3u.get_entries():
            self._check_not_stopped()

            url = m3u_entry.get_url()
            is_rtsp = url.startswith("rtsp://")

            name_info = FileNameParser(m3u_entry.get_name(), m3u_entry.get_group_title())
            metadata = metadata_from_name(name_info, m3u_entry.get_name(), m3u_entry.get_logo())
            media_type = playlist_media_type(m3u_entry, name_info)
            if media_type == MediaType.Live:
                metadata.epg_channel_id = m3u_entry.get_tvg_id()
            else:
                metadata.set_extension(FileNameParser.splitext(urllib.parse.urlsplit(url).path)[1])

            stream = XTreamCodeHTTPRedirectStream(url) if is_rtsp else XTreamCodeHTTPStream(url)
            media_list.append(MediaBase(limit_stream(stream, self.m_limiter), media_type, metadata))

        return media_list
