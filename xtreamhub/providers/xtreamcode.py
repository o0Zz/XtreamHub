import datetime
import logging
import re
import urllib.parse

from xtreamcodeserver.interfaces.proxyregistry import IXTreamCodeProxyRegistry
from xtreamcodeserver.stream.httpstream import XTreamCodeHTTPStream
from xtreamcodeserver.stream.playlistproxystream import XTreamCodePlaylistProxyStream

from ..media import MediaBase, MediaMetadata, MediaType
from ..metadata.base import MetadataBase
from ..streams.limited import limit_stream
from ..utils.filenameparser import FileNameParser
from ..utils.httpclient import HTTPError
from ..utils.m3u import M3u
from ..utils.stopwatch import Stopwatch
from .base import ProviderBase, ProviderError, metadata_from_name, playlist_media_type

_LOGGER = logging.getLogger(__name__)

METHOD_M3U = "m3u"
METHOD_API = "api"


class ProviderXTreamCode(ProviderBase):
    """Media of an Xtream Codes server.

    method "m3u": live channels and series come from the playlist of the server (one request), movies from its API
                  (from the playlist when the API does not answer).
    method "api": live channels and movies come from the API. Series are not supported with this method.
    """

    def __init__(self, name: str, uri: str, username: str, password: str, method: str, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb,
                 proxy_registry: IXTreamCodeProxyRegistry, http_client, limiter=None):
        """
        proxy_registry: shared with the XTreamCodeServer. Live streams are HLS playlists proxified through
            /proxy/ and the server must be able to resolve the tokens this provider's streams generate.
        http_client: utils.httpclient.HTTPClient.
        limiter: ConnectionLimiter of the server when it limits its connections, or None. Shared by the API
            requests, the alive checks and the streams the viewers watch.
        """
        _LOGGER.info(f"Loading media_provider xtreamcode => {uri}")
        self.m_uri = uri.rstrip("/")
        self.m_username = username
        self.m_password = password
        self.m_method = method
        self.m_proxy_registry = proxy_registry
        self.m_http_client = http_client
        self.m_limiter = limiter
        self.m_expiration_date = None
        self.m_series_warning_logged = False

        ProviderBase.__init__(self, name, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb)

    def get_expiration_date(self) -> datetime.datetime | None:
        return self.m_expiration_date

    def _reload(self):
        _LOGGER.info(f"Refreshing media_provider xtreamcode => {self.m_uri}")

        self.__refresh_expiration_date()

        if self.m_method == METHOD_M3U:
            playlist = self.__timed("playlist", self.__load_playlist)
            try:
                vod = self.__timed("movies", self.__load_vod)
            except ProviderError as e:
                # Some servers disable their API: the movies of the playlist are used as they are
                _LOGGER.error(f"{self.m_name}: {e}, using the movies of the playlist")
                vod = []

            # The playlist lists the movies too. The API version is preferred (rate, date added), the playlist
            # one is only kept for a movie the API does not give. Without this every movie is published twice.
            api_ids = {self.__extract_media_id_from_url(media.get_uri()) for media in vod}
            return [media for media in playlist
                    if media.get_type() != MediaType.Movie or self.__extract_media_id_from_url(media.get_uri()) not in api_ids] + vod

        if not self.m_series_warning_logged:
            _LOGGER.warning(f"{self.m_name}: series are not loaded with method '{METHOD_API}', use method '{METHOD_M3U}' to get them")
            self.m_series_warning_logged = True

        return self.__timed("live channels", self.__load_live) + self.__timed("movies", self.__load_vod)

    def __timed(self, what: str, load) -> list:
        """Requests included: compare with the lines of the HTTP client to get the time spent building the media."""
        watch = Stopwatch()
        media_list = load()
        _LOGGER.info(f"{self.m_name}: {len(media_list)} {what} loaded in {watch} (requests included)")
        return media_list

    def _lookup_metadata(self, media):
        if media.get_type() != MediaType.Movie:
            return None

        media_id = self.__extract_media_id_from_url(media.get_uri())
        if media_id is None:
            return None

        media_info = self.__api_get("get_vod_info", vod_id=media_id)

        if not isinstance(media_info, dict) or not isinstance(media_info.get("movie_data"), dict) or "info" not in media_info:
            return None

        return self.__parse_vod_info(media_info)

    # Requests

    def __credentials_query(self, **params) -> str:
        return urllib.parse.urlencode({"username": self.m_username, "password": self.m_password, **params})

    def __stream_url(self, kind: str, stream_id, extension: str) -> str:
        username = urllib.parse.quote(str(self.m_username), safe="")
        password = urllib.parse.quote(str(self.m_password), safe="")
        return f"{self.m_uri}/{kind}/{username}/{password}/{stream_id}.{extension}"

    def __api_get(self, action: str | None = None, **params):
        """Call player_api.php and return the decoded JSON. Raises ProviderError when the call fails."""
        if action is not None:
            params = {"action": action, **params}
        description = f"{action or 'user_info'} from {self.m_uri}"

        try:
            return self.m_http_client.get_json(f"{self.m_uri}/player_api.php?{self.__credentials_query(**params)}", self.m_limiter, self.is_stop_requested)
        except HTTPError as e:
            self._check_not_stopped()
            raise ProviderError(f"unable to load {description} ({e})") from None

    def __api_get_list(self, action: str) -> list:
        result = self.__api_get(action)
        if not isinstance(result, list):
            raise ProviderError(f"unexpected answer to {action} from {self.m_uri} ({type(result).__name__})")
        return [item for item in result if isinstance(item, dict)]

    def __category_names(self, action: str) -> dict:
        return {str(category.get("category_id")): category.get("category_name") or "" for category in self.__api_get_list(action)}

    # Loading

    def __refresh_expiration_date(self) -> None:
        # Informative only: a failure here must not prevent the media from being loaded
        try:
            exp_date = self.__api_get()["user_info"]["exp_date"]
            self.m_expiration_date = datetime.datetime.fromtimestamp(int(exp_date), tz=datetime.UTC) if exp_date else None
        except (ProviderError, KeyError, TypeError, ValueError) as e:
            _LOGGER.error(f"{self.m_name}: unable to read the expiration date ({type(e).__name__}: {e})")

    def __vod_stream(self, url: str):
        return limit_stream(XTreamCodeHTTPStream(url), self.m_limiter)

    def __live_stream(self, url: str):
        return limit_stream(XTreamCodePlaylistProxyStream(XTreamCodeHTTPStream(url), self.m_proxy_registry, override_stream_ext=True), self.m_limiter)

    def __load_playlist(self) -> list:
        m3u = M3u()
        if not m3u.load(f"{self.m_uri}/get.php?{self.__credentials_query(type='m3u_plus', output='ts')}", self.m_http_client, self.m_limiter, self.is_stop_requested):
            self._check_not_stopped()
            raise ProviderError(f"unable to load the playlist of {self.m_uri}")

        media_list = []
        for m3u_entry in m3u.get_entries():
            self._check_not_stopped()

            url = m3u_entry.get_url()
            extension = FileNameParser.splitext(url)[1]
            name_info = FileNameParser(m3u_entry.get_name(), m3u_entry.get_group_title())

            metadata = metadata_from_name(name_info, m3u_entry.get_name() + extension, m3u_entry.get_logo())

            media_type = playlist_media_type(m3u_entry, name_info)
            if media_type == MediaType.Serie:
                media_list.append(MediaBase(self.__vod_stream(url), MediaType.Serie, metadata))
            elif media_type == MediaType.Live:
                metadata.epg_channel_id = m3u_entry.get_tvg_id()
                media_list.append(MediaBase(self.__live_stream(url), MediaType.Live, metadata))
            else:
                media_list.append(MediaBase(self.__vod_stream(url), MediaType.Movie, metadata))

        return media_list

    def __load_live(self) -> list:
        categories = self.__category_names("get_live_categories")

        media_list = []
        for stream in self.__api_get_list("get_live_streams"):
            self._check_not_stopped()
            try:
                name = stream["name"]
                metadata = MediaMetadata(filename=name, title=FileNameParser(name).title, cover_url=stream.get("stream_icon"),
                                         category=categories.get(str(stream.get("category_id")), ""))
                metadata.epg_channel_id = stream.get("epg_channel_id")
                media_list.append(MediaBase(self.__live_stream(self.__stream_url("live", stream["stream_id"], "ts")), MediaType.Live, metadata))
            except (KeyError, TypeError, ValueError) as e:
                _LOGGER.warning(f"{self.m_name}: ignoring invalid live stream ({type(e).__name__}: {e})")

        return media_list

    def __load_vod(self) -> list:
        categories = self.__category_names("get_vod_categories")

        media_list = []
        for stream in self.__api_get_list("get_vod_streams"):
            self._check_not_stopped()
            try:
                name = stream["name"]
                extension = stream["container_extension"]
                name_info = FileNameParser(name)
                metadata = MediaMetadata(filename=name, title=name_info.title, cover_url=stream.get("stream_icon"),
                                         category=categories.get(str(stream.get("category_id")), ""))
                if name_info.year:  # "Dune (2021)": the online source finds nothing without it
                    metadata.release_date = datetime.datetime(name_info.year, 1, 1)
                metadata.set_extension(extension)
                metadata.set_rate(stream.get("rating"))
                metadata.added_timestamp = stream.get("added") or 0
                media_list.append(MediaBase(self.__vod_stream(self.__stream_url("movie", stream["stream_id"], extension)), MediaType.Movie, metadata))
            except (KeyError, TypeError, ValueError) as e:
                _LOGGER.warning(f"{self.m_name}: ignoring invalid movie ({type(e).__name__}: {e})")

        return media_list

    # Metadata of one movie

    @staticmethod
    def __extract_media_id_from_url(url: str):
        match = re.search(r"/(\d+)(?:\.\w+)?$", urllib.parse.urlsplit(url).path)
        return int(match.group(1)) if match else None

    def __parse_vod_info(self, media_info: dict) -> MediaMetadata:
        movie_data = media_info["movie_data"]
        info = media_info["info"] if isinstance(media_info["info"], dict) else {}  # Servers send [] when they know nothing

        metadata = MediaMetadata(filename=movie_data.get("name") or "")
        metadata.set_extension(movie_data.get("container_extension"))

        metadata.set_title(info.get("name"))
        metadata.cover_url = info.get("cover_big") or info.get("movie_image")
        metadata.description = info.get("description") or info.get("plot")
        metadata.director = info.get("director") or ""
        metadata.age = MetadataBase.age_from_rating(info.get("age") or info.get("mpaa_rating"))

        backdrop_path = info.get("backdrop_path")
        if isinstance(backdrop_path, list) and backdrop_path:
            metadata.backdrop_url = backdrop_path[0]

        # Optional and often missing or malformed: each one is ignored on its own
        try:
            metadata.release_date = datetime.datetime.strptime(info["releasedate"], '%Y-%m-%d')
        except (KeyError, TypeError, ValueError):
            pass

        try:
            metadata.set_rate(info.get("rating"))
        except (TypeError, ValueError):
            pass

        try:
            metadata.duration_s = int(info["duration_secs"])
        except (KeyError, TypeError, ValueError):
            pass

        genre = info.get("genre")
        if isinstance(genre, str) and genre:
            names = [name for name in re.split(r"[,/]", genre) if name.strip()]
            genres = MetadataBase.genres_from_str(names)
            if len(genres) != len(names):
                _LOGGER.debug(f"{self.m_name}: unknown genre in {names}")
            metadata.genres = genres

        actors = info.get("cast") or info.get("actors")
        if isinstance(actors, str) and actors:
            metadata.actors = [actor.strip() for actor in actors.split(",") if actor.strip()]

        return metadata
