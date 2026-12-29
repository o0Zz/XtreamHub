"""Finds the minimum age advised for a movie or a serie, shown after its title.

Independent from the metadata resolver: a source like c411 gives everything but the age, and an age is not known for
every title. The answer is cached, an unknown age included.
"""
import logging
import re
import time

from .resolver import cache_key

_LOGGER = logging.getLogger(__name__)

# A title without age is searched again after this delay: recent movies get theirs late
UNKNOWN_EXPIRATION_SECONDS = 7 * 24 * 3600
MAX_FAILURES_IN_A_ROW = 5

# Ratings that hold no number. PG has no age of its own: 8 is what the BBFC advises
_AGES = {"U": 0, "UC": 0, "TP": 0, "AL": 0, "G": 0, "TV-Y": 0, "TV-G": 0, "PG": 8, "TV-PG": 8, "R": 17, "TV-MA": 17}


class AgeSourceDown(Exception):
    """The source failed several times in a row: the other titles are searched at the next refresh."""


def age_of_rating(rating: str) -> int | None:
    """"12A" -> 12, "TP" -> 0, "PG-13" -> 13. None when it tells no age."""
    rating = (rating or "").strip().upper()
    if rating in _AGES:
        return _AGES[rating]
    match = re.search(r"\d+", rating)
    return int(match.group()) if match else None


def choose_age(ratings: dict, countries) -> str:
    """ratings: country -> ratings given there. The first country that knows wins, with its highest age. "" when none does."""
    for country in countries:
        ages = [age for age in map(age_of_rating, ratings.get(country, ())) if age is not None]
        if ages:
            return str(max(ages))
    return ""


class AgeResolver:
    def __init__(self, cache, source, countries, clock=time.time):
        """
        cache: dict like object (SqliteCache).
        source: object with find_ratings(title, year, serie) -> {country: [ratings]}, that may raise.
        countries: codes of the countries whose rating is used, best first.
        """
        self.m_cache = cache
        self.m_source = source
        self.m_countries = tuple(countries)
        self.m_clock = clock
        self.m_failures = 0

    def __key(self, media) -> str:
        metadata = media.get_metadata()
        return f"age|{','.join(self.m_countries)}|{cache_key(media.get_type(), metadata.title, metadata.year)}"

    def get_cached(self, media) -> str | None:
        """"" when the age is known to be unknown, None when it has to be searched. No request."""
        try:
            entry = self.m_cache[self.__key(media)]
        except KeyError:
            return None
        if not entry["age"] and self.m_clock() - entry["at"] >= UNKNOWN_EXPIRATION_SECONDS:
            return None
        return entry["age"]

    def find(self, media, serie: bool) -> str:
        """The age ("6"), "" when it is unknown. Asks the source once per title. Raises AgeSourceDown."""
        age = self.get_cached(media)
        if age is not None:
            return age

        metadata = media.get_metadata()
        try:
            age = choose_age(self.m_source.find_ratings(metadata.title, metadata.year, serie), self.m_countries)
        except Exception as e:
            _LOGGER.warning(f"No age for '{media}' ({type(e).__name__})")
            self.m_failures += 1
            if self.m_failures >= MAX_FAILURES_IN_A_ROW:
                self.m_failures = 0
                raise AgeSourceDown() from None
            return ""  # Not cached: searched again at the next refresh
        self.m_failures = 0
        self.m_cache[self.__key(media)] = {"age": age, "at": self.m_clock()}
        return age
