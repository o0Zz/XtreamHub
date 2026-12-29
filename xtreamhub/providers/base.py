import datetime
import logging
import threading
import time
import urllib.parse
from abc import abstractmethod
from dataclasses import dataclass

from ..filters import matches_all
from ..media import MediaMetadata, MediaType
from ..metadata.age import AgeSourceDown
from ..utils.filenameparser import VIDEO_EXTENSIONS, FileNameParser
from ..utils.stopwatch import Stopwatch
from ..utils.threadstoppable import RefreshAborted, ThreadStoppable

_LOGGER = logging.getLogger(__name__)


# While the ages are searched, the ones that were found are published at this period
AGES_PUBLICATION_SECONDS = 30


class ProviderError(Exception):
    """The source of a provider could not be read. The media of the previous refresh are kept."""


@dataclass(frozen=True)
class RefreshAttempt:
    """One refresh of the provider thread, successful or not. Times from time.monotonic()."""
    started: float
    ended: float
    ok: bool


def metadata_from_name(name_info, filename: str, cover_url: str | None = None) -> MediaMetadata:
    """Metadata of a media whose title, year and episode are only known from its name (name_info: FileNameParser)."""
    metadata = MediaMetadata(filename=filename, title=name_info.title, cover_url=cover_url, category=name_info.group_name)
    if name_info.year > 1900:
        metadata.release_date = datetime.datetime(year=name_info.year, month=1, day=1)
    if name_info.is_serie():
        metadata.season = name_info.season
        metadata.episode = name_info.episode
        metadata.episode_title = name_info.episode_title
    return metadata


# Channels are sent in this container too
_MOVIE_EXTENSIONS = VIDEO_EXTENSIONS - {".ts"}


def playlist_media_type(entry, name_info) -> MediaType:
    """What an entry of a playlist is (entry: M3uEntry, name_info: FileNameParser). A playlist does not tell it: the address
    says more than the tvg-id, that many playlists leave empty."""
    url = entry.get_url()
    path = urllib.parse.urlsplit(url).path.lower()
    if url.startswith("rtsp://") or "/live/" in path:
        return MediaType.Live

    is_file = "/movie/" in path or "/series/" in path or FileNameParser.splitext(path)[1] in _MOVIE_EXTENSIONS or entry.get_duration() > 0
    if not is_file and entry.get_tvg_id():
        return MediaType.Live
    if name_info.is_serie():
        return MediaType.Serie
    return MediaType.Movie if is_file else MediaType.Live


class ProviderBase(ThreadStoppable):
    """A source of media, refreshed periodically on its own thread.

    Subclasses implement _reload() and, when the source knows more about a media than its listing gives,
    _lookup_metadata(). Filtering, metadata and publication are handled here.
    """

    def __init__(self, name, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb):
        """
        filters: only the media matching all of them are kept.
        metadata_resolver: MetadataResolver, or None to publish the media as the source gives them.
        refresh_period_seconds: None to refresh only on force_refresh().
        onrefresh_done_cb(provider): called on the provider thread after every successful refresh.
        """
        ThreadStoppable.__init__(self)
        self.m_name = name
        self.m_filters = list(filters or [])
        self.m_metadata_resolver = metadata_resolver
        self.m_refresh_period_seconds = refresh_period_seconds
        self.m_onrefresh_done_cb = onrefresh_done_cb
        self.m_media_list = []
        self.m_media_list_lock = threading.Lock()
        self.m_last_attempt = None
        self.m_age_resolver = None

    def set_age_resolver(self, age_resolver) -> None:
        """metadata.age.AgeResolver, None: the ages are not looked for. To call before start()."""
        self.m_age_resolver = age_resolver

    def get_name(self):
        return self.m_name

    def get_last_refresh_attempt(self) -> RefreshAttempt | None:
        """The last refresh the provider thread finished, None before the first one ends. Thread safe."""
        with self.m_media_list_lock:
            return self.m_last_attempt

    def get_media_list(self) -> list:
        """The media of the last successful refresh. The list is never modified once returned."""
        with self.m_media_list_lock:
            return self.m_media_list

    def get_expiration_date(self) -> datetime.datetime | None:
        """End of the subscription to the source, when it has one."""
        return None

    def force_refresh(self) -> None:
        """Refresh now instead of waiting for the period. Thread safe, returns at once."""
        self.signal()

    def on_run(self):
        while self.is_running():
            started = time.monotonic()
            ok = False
            try:
                self.refresh()
                ok = True
            except RefreshAborted:
                _LOGGER.warning(f"{self.m_name}: Refresh aborted (Stopping)")
            except ProviderError as e:
                _LOGGER.error(f"{self.m_name}: Refresh failed, keeping the previous media ({e})")
            except Exception:
                _LOGGER.exception(f"{self.m_name}: Exception while refreshing, keeping the previous media")

            with self.m_media_list_lock:
                self.m_last_attempt = RefreshAttempt(started, time.monotonic(), ok)

            if ok:
                try:
                    self.find_ages()
                except RefreshAborted:
                    pass  # Stopping
                except Exception:
                    _LOGGER.exception(f"{self.m_name}: Exception while looking for the ages")

            self.sleep_until_refresh(self.m_refresh_period_seconds, ok)

    def refresh(self) -> None:
        """Reload the source, then publish its media. Raises (and keeps the previous media) when it fails."""
        watch = Stopwatch()

        loaded = self._reload()
        watch.lap("source")

        media_list = [media for media in loaded if matches_all(self.m_filters, media)]
        watch.lap("filters")

        self.__resolve_metadata(media_list)
        self.__set_known_ages(media_list)
        watch.lap("metadata")

        with self.m_media_list_lock:
            self.m_media_list = media_list

        _LOGGER.info(f"{self.m_name}: {len(media_list)} media kept out of {len(loaded)}, loaded in {watch}")

        self.__notify()

    def __set_known_ages(self, media_list) -> None:
        if self.m_age_resolver is not None:
            for media in media_list:
                if media.get_type() != MediaType.Live:
                    media.get_metadata().age = self.m_age_resolver.get_cached(media) or ""

    def find_ages(self, publication_seconds: float = AGES_PUBLICATION_SECONDS) -> None:
        """Search the ages that are not known yet. Done once the media are published: the first time takes minutes."""
        if self.m_age_resolver is None:
            return

        watch = Stopwatch()
        found = 0
        unpublished = False
        published = time.monotonic()
        for media in self.get_media_list():
            self._check_not_stopped()
            if media.get_type() == MediaType.Live or media.get_metadata().age:
                continue
            try:
                age = self.m_age_resolver.find(media, serie=media.get_type() == MediaType.Serie)
            except AgeSourceDown:
                _LOGGER.error(f"{self.m_name}: the source of the ages does not answer, tried again at the next refresh")
                break
            if age:
                media.get_metadata().age = age
                found += 1
                unpublished = True
            if unpublished and time.monotonic() - published >= publication_seconds:
                self.__notify()
                unpublished = False
                published = time.monotonic()

        if unpublished:
            self.__notify()
        if found:
            _LOGGER.info(f"{self.m_name}: {found} ages found in {watch}")

    def __notify(self) -> None:
        if self.m_onrefresh_done_cb is not None:
            self.m_onrefresh_done_cb(self)

    def _check_not_stopped(self) -> None:
        """To call regularly from long loops so stop() does not wait for the end of a refresh."""
        if self.is_stop_requested():
            raise RefreshAborted()

    def __resolve_metadata(self, media_list) -> None:
        if self.m_metadata_resolver is None:
            return

        for media in media_list:
            self._check_not_stopped()

            if media.get_type() == MediaType.Live:
                continue  # A channel has no cover / synopsis to look for
            if not self._needs_metadata(media):
                continue

            media.update_metadata(self.m_metadata_resolver.resolve(media, self._lookup_metadata, self.m_name))

    @abstractmethod
    def _reload(self) -> list:
        """Read the source and return all its media. Raise ProviderError when the source cannot be read."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def _needs_metadata(self, media) -> bool:
        """False when the source already knows enough about `media`: the metadata resolver is then not asked."""
        return True

    def _lookup_metadata(self, media):
        """Ask the source what it knows about one media (MediaMetadata), None when it knows nothing more.
        Raise ProviderError when it does not answer: it is then asked again later."""
        return None
