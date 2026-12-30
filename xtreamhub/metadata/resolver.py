"""Finds the metadata (cover, description, rate, genres, ...) of a movie or a serie.

Sources are asked in order, each one only fills what the previous ones left empty:
  1. the provider of the media (an Xtream Codes server knows its own movies)
  2. the online source of the configuration (TMDb, IMDb)
The result is cached. A result without cover is kept for a short time only, so it is searched again later.
A source that fails is asked again sooner, and left alone for a while when it fails for every media.
"""
import logging
import re
import time

from ..media import MediaMetadata, MediaType
from ..utils.threadstoppable import RefreshAborted

_LOGGER = logging.getLogger(__name__)

# A media whose source failed is searched again after this delay
FAILURE_EXPIRATION_SECONDS = 3600

MAX_FAILURES_IN_A_ROW = 5
PAUSE_SECONDS = 300


def cache_key(media_type, title: str, year: int) -> str:
    """Two media share their metadata when they have the same type, title and year.
    The title alone is not enough: a serie and a movie, or a movie and its remake, often share it."""
    kind = "serie" if media_type == MediaType.Serie else "movie"
    normalized_title = re.sub(r"\s+", " ", title).strip().casefold()
    return f"{kind}|{normalized_title}|{year or 0}"


class _FailingSource:
    """Counts the failures in a row of a source, to stop asking one that is down: each request would wait for its timeout."""

    def __init__(self):
        self.failures = 0
        self.paused_until = 0


class MetadataResolver:
    def __init__(self, cache, source=None, miss_expiration_seconds=24 * 3600, clock=time.time):
        """
        cache: dict like object (SqliteCache). It drops by itself the entries older than its own expiration.
        source: online source (MetadataBase) or None.
        miss_expiration_seconds: how long an incomplete result (no cover) is trusted before searching again.
        """
        self.m_cache = cache
        self.m_source = source
        self.m_miss_expiration_seconds = miss_expiration_seconds
        self.m_clock = clock
        self.m_failing_sources = {}  # name of a source -> _FailingSource

    def resolve(self, media, provider_lookup=None, provider_name="provider") -> MediaMetadata:
        """Returns what is known about `media` beyond its own metadata (an empty MediaMetadata when nothing is).

        provider_lookup: optional callable(media) -> MediaMetadata | None asked before the online source.
        A failing source is logged and counts as "found nothing" for now: it is asked again after FAILURE_EXPIRATION_SECONDS.
        Raises RefreshAborted only.
        """
        metadata = media.get_metadata()
        key = cache_key(media.get_type(), metadata.title, metadata.year)

        cached = self.__read(key)
        if cached is not None:
            return cached

        found = MediaMetadata()
        failed = skipped = False
        for name, source in ((provider_name, provider_lookup), ("online source", self.__search_online)):
            # A source that gave a cover and an age gave everything it had: the next ones are spared. Few providers know the age.
            # The cover the media already has (logo of a playlist) does not count: rate, genres and synopsis are still wanted.
            if source is None or (found.cover_url and found.age):
                continue

            state = self.m_failing_sources.setdefault(name, _FailingSource())
            if self.m_clock() < state.paused_until:
                skipped = True
                continue
            try:
                result = source(media)
            except RefreshAborted:
                raise
            except Exception as e:
                failed = True
                _LOGGER.error(f"No metadata from {name} for '{media}' ({type(e).__name__}: {e})")
                _LOGGER.debug("Details", exc_info=True)
                state.failures += 1
                if state.failures >= MAX_FAILURES_IN_A_ROW:
                    state.failures = 0
                    state.paused_until = self.m_clock() + PAUSE_SECONDS
                    _LOGGER.error(f"{name} failed {MAX_FAILURES_IN_A_ROW} times in a row: no metadata asked for {PAUSE_SECONDS} seconds")
                continue
            state.failures = 0
            if result is not None:
                found.update(result)

        if not skipped:  # Else not asked at all: the next refresh does
            self.__write(key, found, complete=not failed and self.__is_complete(media, found), failed=failed)
        return found

    def __search_online(self, media):
        if self.m_source is None:
            return None
        metadata = media.get_metadata()
        return self.m_source.search(metadata.title, metadata.year, serie=media.get_type() == MediaType.Serie)

    @staticmethod
    def __is_complete(media, found: MediaMetadata) -> bool:
        return bool(media.get_metadata().cover_url or found.cover_url)

    def __read(self, key: str):
        try:
            entry = self.m_cache[key]
        except KeyError:
            return None
        except Exception:
            _LOGGER.exception(f"Failed to load from cache: {key}")
            return None

        try:
            trusted_seconds = self.m_miss_expiration_seconds
            if entry.get("failed"):
                trusted_seconds = min(trusted_seconds, FAILURE_EXPIRATION_SECONDS)
            if not entry["complete"] and self.m_clock() - entry["at"] >= trusted_seconds:
                return None  # Incomplete and old: search again
            return MediaMetadata.from_dict(entry["metadata"])
        except Exception:
            _LOGGER.exception(f"Unreadable cache entry, ignoring it: {key}")
            return None

    def __write(self, key: str, metadata: MediaMetadata, complete: bool, failed: bool) -> None:
        try:
            self.m_cache[key] = {"complete": complete, "failed": failed, "at": self.m_clock(), "metadata": metadata.to_dict()}
        except Exception:
            _LOGGER.exception(f"Failed to save to cache: {key}")
