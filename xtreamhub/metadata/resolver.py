"""Finds the metadata (cover, description, rate, genres, ...) of a movie or a serie.

Sources are asked in order, each one only fills what the previous ones left empty:
  1. the provider of the media (an Xtream Codes server knows its own movies)
  2. the online source of the configuration (TMDb, Allocine, IMDb)
The result is cached. A result without cover is kept for a short time only, so it is searched again later.
"""
import logging
import re
import time

from ..media import MediaMetadata, MediaType

_LOGGER = logging.getLogger(__name__)

_ENTRY_VERSION = 2


def cache_key(media_type, title: str, year: int) -> str:
    """Two media share their metadata when they have the same type, title and year.
    The title alone is not enough: a serie and a movie, or a movie and its remake, often share it."""
    kind = "serie" if media_type == MediaType.Serie else "movie"
    normalized_title = re.sub(r"\s+", " ", title).strip().casefold()
    return f"{kind}|{normalized_title}|{year or 0}"


class MetadataResolver:
    def __init__(self, cache, parser=None, miss_expiration_seconds=24 * 3600, clock=time.time):
        """
        cache: dict like object (SqliteDict). It drops by itself the entries older than its own expiration.
        parser: online source (MetadataBase) or None.
        miss_expiration_seconds: how long an incomplete result (no cover) is trusted before searching again.
        """
        self.m_cache = cache
        self.m_parser = parser
        self.m_miss_expiration_seconds = miss_expiration_seconds
        self.m_clock = clock

    def resolve(self, media, provider_lookup=None) -> MediaMetadata:
        """Returns what is known about `media` beyond its own metadata (an empty MediaMetadata when nothing is).

        provider_lookup: optional callable(media) -> MediaMetadata | None asked before the online source.
        Never raises: a failing source is logged and counts as "found nothing".
        """
        metadata = media.get_metadata()
        key = cache_key(media.get_type(), metadata.title, metadata.year)

        cached = self.__read(key, metadata.title)
        if cached is not None:
            return cached

        found = MediaMetadata()
        for name, source in (("provider", provider_lookup), ("online", self.__ask_parser)):
            # A source that gave a cover gave everything it had: the next ones are spared.
            # The cover the media already has (logo of a playlist) does not count: rate, genres and synopsis are still wanted.
            if source is None or found.cover_url:
                continue
            try:
                result = source(media)
            except Exception:
                _LOGGER.exception(f"Exception while asking the {name} metadata of: {media}")
                continue
            if result is not None:
                found.update(result)

        self.__write(key, found, complete=self.__is_complete(media, found))
        return found

    def __ask_parser(self, media):
        if self.m_parser is None:
            return None
        metadata = media.get_metadata()
        return self.m_parser.parse(metadata.title, metadata.year, serie=media.get_type() == MediaType.Serie)

    @staticmethod
    def __is_complete(media, found: MediaMetadata) -> bool:
        return bool(media.get_metadata().cover_url or found.cover_url)

    def __read(self, key: str, title: str):
        try:
            entry = self.m_cache[key]
        except KeyError:
            entry = None
        except Exception:
            _LOGGER.exception(f"Failed to load from cache: {key}")
            return None

        try:
            if entry is not None:
                if not entry["complete"] and self.m_clock() - entry["at"] >= self.m_miss_expiration_seconds:
                    return None  # Incomplete and old: search again
                return MediaMetadata.from_dict(entry["metadata"])

            # Entries written before the key held the type and the year were stored under the title alone.
            # The useful ones are kept (no need to download everything again), the empty ones are searched again.
            legacy = MediaMetadata.from_dict(self.m_cache[title])
            if legacy.cover_url:
                self.__write(key, legacy, complete=True)
                return legacy
        except KeyError:
            pass
        except Exception:
            _LOGGER.exception(f"Unreadable cache entry, ignoring it: {key}")

        return None

    def __write(self, key: str, metadata: MediaMetadata, complete: bool) -> None:
        try:
            self.m_cache[key] = {"version": _ENTRY_VERSION, "complete": complete, "at": self.m_clock(), "metadata": metadata.to_dict()}
        except Exception:
            _LOGGER.exception(f"Failed to save to cache: {key}")
