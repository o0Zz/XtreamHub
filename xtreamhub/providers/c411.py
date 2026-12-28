"""Torrents listed by the c411 tracker, read from its JSON API (the one its web site uses).

The media are displayed (title, poster, synopsis...). With a downloader, playing one sends its torrent to
the torrent client and shows the progress, or plays the file when the library already has it; without, its stream redirects to the page of the torrent on the site.
"""
import datetime
import logging
import re
import unicodedata
import urllib.parse

from xtreamcodeserver.stream.httpredirectstream import XTreamCodeHTTPRedirectStream

from ..streams.livemessage import EXTENSION
from ..media import MediaBase, MediaMetadata, MediaType
from ..metadata.base import MetadataBase
from ..streams.limited import limit_stream
from ..utils.httpclient import HTTPError
from ..utils.redact import redact_url
from .base import ProviderBase, ProviderError

_LOGGER = logging.getLogger(__name__)

# What the web site asks for the "100 per page, most seeded first" listing. The configuration can change any of them.
DEFAULT_QUERY = {"page": "1", "perPage": "100", "sortBy": "seeders", "sortOrder": "desc"}

_SEASON_EPISODE = re.compile(r"^S(\d+)E(\d+)$", re.IGNORECASE)
# A season pack can carry a seasonEpisode with an episode ("Silo.S03.MULTi..." -> "S03E10"): its release name has none
_EPISODE_IN_NAME = re.compile(r"(?<![a-z0-9])S\d+E\d+(?![0-9])", re.IGNORECASE)


def _title_key(title: str) -> str:
    """The same for every spelling of a title: "Dexter - Résurrection", "Dexter: Resurrection"..."""
    letters = "".join(char for char in unicodedata.normalize("NFKD", title) if not unicodedata.combining(char))
    return " ".join(re.findall(r"\w+", letters.casefold())) or title.casefold()


class ProviderC411(ProviderBase):
    """The torrents of one listing of c411 (one request per page at each refresh), with the metadata the site gives for them."""

    def __init__(self, name, uri, api_key, query, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb, http_client, limiter=None,
                 downloader=None, pages: int = 1):
        """
        uri: address of the site, e.g. https://c411.org
        api_key: key created on <uri>/user/integrations, scope "Torznab/RSS (lecture)".
        query: parameters of GET /api/torrents (category, sortBy, perPage...), on top of DEFAULT_QUERY.
        metadata_resolver: only asked for the media the site gives no poster for.
        downloader: torrent.downloader.TorrentDownloader, playing a media then sends its torrent to the torrent client.
            None: playing a media opens the page of its torrent.
        pages: how many pages of the listing are read.
        """
        _LOGGER.info(f"Loading media_provider c411 => {redact_url(uri)}")
        self.m_uri = uri.rstrip("/")
        self.m_api_key = api_key
        self.m_query = {**DEFAULT_QUERY, **(query or {})}
        self.m_http_client = http_client
        self.m_limiter = limiter
        self.m_downloader = downloader
        self.m_pages = pages
        ProviderBase.__init__(self, name, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb)

    def _needs_metadata(self, media) -> bool:
        # The site gives what it found on TMDb: another source is only worth asking when it found nothing
        return not media.get_metadata().cover_url

    def __load_page(self, page: int) -> tuple[list, int]:
        """Returns the torrents of a page of the listing, and how many pages there are."""
        # The key goes in a header: the URL is logged
        url = f"{self.m_uri}/api/torrents?{urllib.parse.urlencode({**self.m_query, 'page': page})}"
        try:
            answer = self.m_http_client.get_json(url, self.m_limiter, self.is_stop_requested, headers={"Authorization": f"Bearer {self.m_api_key}"})
        except HTTPError as e:
            hint = " (check api_key)" if e.status_code in (401, 403) else ""
            raise ProviderError(f"unable to load the torrent list ({e}){hint}") from None

        torrents = answer.get("data") if isinstance(answer, dict) else None
        if not isinstance(torrents, list):
            raise ProviderError(f"unexpected answer from {url} ({type(answer).__name__})")
        return torrents, (answer.get("meta") or {}).get("totalPages") or page

    def _reload(self):
        torrents = []
        first_page = int(self.m_query["page"])
        for page in range(first_page, first_page + self.m_pages):
            self._check_not_stopped()
            page_torrents, page_count = self.__load_page(page)
            torrents += page_torrents
            if page >= page_count:
                break

        media_list = []
        seen = set()
        titles = {}
        skipped = 0
        for torrent in torrents:
            self._check_not_stopped()
            try:
                media = self.__media_of(torrent)
            except (AttributeError, KeyError, TypeError, ValueError) as e:
                _LOGGER.warning(f"{self.m_name}: ignoring an unreadable torrent ({type(e).__name__}: {e})")
                media = None

            if media is None:
                skipped += 1
                continue

            # The same movie is often there in several qualities: the first one (best with the sort asked) is kept.
            # Without a year two homonyms cannot be told apart: both are kept.
            metadata = media.get_metadata()
            show = (media.get_type(), _title_key(metadata.title), metadata.year)
            # Players group the episodes by title: one spelling for the whole serie
            metadata.title = titles.setdefault(show, metadata.title)
            key = (*show, metadata.season, metadata.episode)
            if not metadata.year:
                key += (media.get_uri(),)
            if key in seen:
                continue
            seen.add(key)
            media_list.append(media)

        _LOGGER.info(f"{self.m_name}: {len(media_list)} media out of {len(torrents)} torrents ({skipped} neither a movie nor an episode)")
        return media_list

    def __media_of(self, torrent: dict) -> MediaBase | None:
        """The media of a torrent, None when it is not a movie or a serie episode (application, game, season pack...)."""
        info = torrent.get("media") or {}
        kind = info.get("kind")
        title = info.get("title") or torrent["name"]

        if kind == "movie":
            media_type, season, episode = MediaType.Movie, None, None
            filename = title
        elif kind == "tv":
            match = _SEASON_EPISODE.match(torrent.get("seasonEpisode") or "")
            if match is None or not _EPISODE_IN_NAME.search(torrent["name"]):
                return None  # A whole season: no episode number to publish it under
            media_type, season, episode = MediaType.Serie, int(match.group(1)), int(match.group(2))
            filename = f"{title} S{season:02d}E{episode:02d}"
        else:
            return None

        year = info.get("year")
        created_at = torrent.get("createdAt")
        metadata = MediaMetadata(
            filename=filename,
            title=title,
            cover_url=torrent.get("posterUrl"),
            backdrop_url=info.get("backdropUrl"),
            category=(torrent.get("subcategory") or {}).get("name"),
            season=season,
            episode=episode,
            rate=info.get("rating"),
            genres=MetadataBase.genres_from_str(info.get("genres") or []),
            description=info.get("overview"),
            extension="mkv",
            added_timestamp=datetime.datetime.fromisoformat(created_at).timestamp() if created_at else 0,
            release_date=datetime.datetime(year=year, month=1, day=1) if year else None,
            duration_s=(info.get("runtime") or 0) * 60,
            director=", ".join(info.get("directors") or []),
            actors=list(info.get("cast") or []),
        )

        infohash = torrent["infoHash"]
        if self.m_downloader is None:
            return MediaBase(limit_stream(XTreamCodeHTTPRedirectStream(f"{self.m_uri}/torrents/{infohash}"), self.m_limiter), media_type, metadata)

        # Torznab download link: the key is in the URL, HTTPClient redacts it in what it logs
        torrent_url = f"{self.m_uri}/api?{urllib.parse.urlencode({'t': 'get', 'id': infohash, 'apikey': self.m_api_key})}"
        metadata.set_extension(EXTENSION)
        return MediaBase(self.m_downloader.stream(filename, infohash, torrent_url, self.m_limiter), media_type, metadata)
