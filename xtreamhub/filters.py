import logging
import re
from abc import ABC, abstractmethod

_LOGGER = logging.getLogger(__name__)


def matches_all(filters, media) -> bool:
    return all(media_filter.match(media) for media_filter in filters)


class FilterBase(ABC):
    """Decides whether a media is kept."""

    @abstractmethod
    def match(self, media) -> bool:
        raise NotImplementedError("Must be implemented by Subclasses !")


class IncludeExcludeFilter(FilterBase):
    """Keeps a media when it is not excluded and, when an include list is given, when it is included.

    Subclasses give the value of the media that is tested and how a rule accepts it.
    """

    def __init__(self, included, excluded):
        self.m_included = list(included or [])
        self.m_excluded = list(excluded or [])

    @abstractmethod
    def _value(self, media):
        """What is tested (name, year, genres, ...). None: the media has none and is rejected."""

    @abstractmethod
    def _accepts(self, rule, value) -> bool:
        """True when `value` satisfies one include / exclude rule."""

    def match(self, media) -> bool:
        try:
            value = self._value(media)
            if value is None:
                _LOGGER.debug(f"Ignoring {media} ({type(self).__name__}: no value)")
                return False

            if any(self._accepts(rule, value) for rule in self.m_excluded):
                _LOGGER.debug(f"Ignoring {media} ({type(self).__name__}: {value!s} excluded)")
                return False

            # Without include list everything that is not excluded matches
            if not self.m_included or any(self._accepts(rule, value) for rule in self.m_included):
                return True

            _LOGGER.debug(f"Ignoring {media} ({type(self).__name__}: {value!s} not included)")
            return False
        except Exception:
            # A filter must never stop a refresh: what it cannot judge is left out
            _LOGGER.exception(f"Error while using {type(self).__name__} with {self.m_included} / {self.m_excluded}")
            return False


class RegexFilter(IncludeExcludeFilter):
    """Rules are regular expressions searched in the value, case ignored."""

    def __init__(self, included, excluded):
        IncludeExcludeFilter.__init__(self, included, excluded)
        # Compiled once: a filter is applied to tens of thousands of media at every refresh
        self.m_included = [re.compile(rule, re.IGNORECASE) for rule in self.m_included]
        self.m_excluded = [re.compile(rule, re.IGNORECASE) for rule in self.m_excluded]

    def _accepts(self, rule, value) -> bool:
        return rule.search(value) is not None


class FilterName(RegexFilter):
    """On the file name of the media (the channel name for a live stream)."""

    def _value(self, media):
        return media.get_metadata().filename


class FilterCategory(RegexFilter):
    """On the category given by the provider (folder, group-title). A media without category never matches."""

    def _value(self, media):
        return media.get_metadata().category


class FilterGenre(IncludeExcludeFilter):
    """On the genres of the media (see MediaGenre), case ignored. One common genre is enough."""

    def __init__(self, included, excluded):
        IncludeExcludeFilter.__init__(self, included, excluded)
        self.m_included = [genre.lower() for genre in self.m_included]
        self.m_excluded = [genre.lower() for genre in self.m_excluded]

    def _value(self, media):
        return media.get_metadata().genres

    def _accepts(self, rule, value) -> bool:
        return rule in value


class FilterYear(IncludeExcludeFilter):
    """On the year of release (0 when unknown)."""

    def _value(self, media):
        return media.get_metadata().year

    def _accepts(self, rule, value) -> bool:
        return rule == value


class FilterType(IncludeExcludeFilter):
    """On the type of the media: "live", "movie" or "serie"."""

    def _value(self, media):
        return media.get_type().value

    def _accepts(self, rule, value) -> bool:
        return rule == value
