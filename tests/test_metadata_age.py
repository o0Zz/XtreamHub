"""Age ratings: reading, choice of the country, cache and search by the providers. No network."""
import pytest

from xtreamhub.media import MediaType
from xtreamhub.metadata.age import MAX_FAILURES_IN_A_ROW, UNKNOWN_EXPIRATION_SECONDS, AgeResolver, AgeSourceDown, age_of_rating, choose_age

from .fakes import make_media
from .test_providerbase import ScriptedProvider


class Source:
    def __init__(self, ratings=None):
        self.ratings = ratings or {}
        self.asked = []
        self.error = None

    def find_ratings(self, title, year, serie):
        self.asked.append((title, year, serie))
        if self.error:
            raise self.error
        return self.ratings.get(title, {})


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.mark.parametrize("rating, age", [
    ("12", 12), ("12A", 12), ("TP", 0), ("U", 0), ("0", 0), ("PG", 8), ("PG-13", 13), ("R", 17), ("R18", 18), ("NC-17", 17), ("TV-Y7", 7), ("tv-ma", 17),
    ("NR", None), ("", None), (None, None),
])
def test_age_of_rating(rating, age):
    assert age_of_rating(rating) == age


def test_the_first_country_that_knows_gives_the_age():
    ratings = {"FR": ["TP"], "GB": ["12A", "15"], "DE": ["NR"]}
    assert choose_age(ratings, ("DE", "GB", "FR")) == "15"  # Several versions of a movie: the highest
    assert choose_age(ratings, ("FR", "GB")) == "0"
    assert choose_age(ratings, ("DE", "US")) == ""


def test_ages_are_searched_once_and_the_unknown_ones_again_later():
    source, clock = Source({"Shrek": {"DE": ["6"]}}), Clock()
    ages = AgeResolver({}, source, ("DE",), clock)
    shrek, other = make_media("Shrek"), make_media("Other")

    assert ages.get_cached(shrek) is None
    for _ in range(2):
        assert (ages.find(shrek, False), ages.find(other, False)) == ("6", "")
    assert len(source.asked) == 2

    clock.now += UNKNOWN_EXPIRATION_SECONDS
    assert (ages.get_cached(shrek), ages.get_cached(other)) == ("6", None)


def test_a_change_of_countries_searches_again():
    cache, source = {}, Source({"Shrek": {"DE": ["6"], "FR": ["TP"]}})
    assert AgeResolver(cache, source, ("DE",)).find(make_media("Shrek"), False) == "6"
    assert AgeResolver(cache, source, ("FR",)).find(make_media("Shrek"), False) == "0"


def test_a_failure_is_not_cached_and_a_source_that_is_down_is_left_alone():
    source = Source()
    source.error = OSError("down")
    ages = AgeResolver({}, source, ("DE",))
    for index in range(MAX_FAILURES_IN_A_ROW - 1):
        assert ages.find(make_media(f"film {index}"), False) == ""
    with pytest.raises(AgeSourceDown):
        ages.find(make_media("last"), False)
    source.error = None
    source.ratings = {"last": {"DE": ["12"]}}
    assert ages.find(make_media("last"), False) == "12"


def test_a_provider_publishes_its_media_then_their_ages():
    source, cache, published = Source({"Shrek": {"DE": ["6"]}, "Serie": {"DE": ["12"]}}), {}, []

    def media():
        return [make_media("Shrek"), make_media("Other"), make_media("s1.mkv", MediaType.Serie, title="Serie", season=1, episode=1),
                make_media("s2.mkv", MediaType.Serie, title="Serie", season=1, episode=2), make_media("TF1", MediaType.Live)]

    def ages(provider):
        return [item.get_metadata().age for item in provider.get_media_list()]

    provider = ScriptedProvider([media], on_done=lambda provider: published.append(ages(provider)))
    provider.set_age_resolver(AgeResolver(cache, source, ("DE",)))

    provider.refresh()
    assert published == [["", "", "", "", None]] and not source.asked  # Available at once

    provider.find_ages()
    assert published[1:] == [["6", "", "12", "12", None]]
    assert source.asked == [("Shrek", 0, False), ("Other", 0, False), ("Serie", 0, True)]  # Once per serie

    provider.refresh()  # New media: the cache is enough
    provider.find_ages()
    assert published[2:] == [["6", "", "12", "12", None]]
    assert len(source.asked) == 3


def test_ages_are_published_while_they_are_searched():
    published = []
    provider = ScriptedProvider([[make_media("a"), make_media("b")]], on_done=lambda provider: published.append([item.get_metadata().age for item in provider.get_media_list()]))
    provider.set_age_resolver(AgeResolver({}, Source({"a": {"DE": ["6"]}, "b": {"DE": ["12"]}}), ("DE",)))
    provider.refresh()
    provider.find_ages(publication_seconds=0)
    assert published == [["", ""], ["6", ""], ["6", "12"]]


def test_nothing_is_done_without_the_option():
    provider = ScriptedProvider([[make_media("a")]])
    provider.refresh()
    provider.find_ages()
    assert provider.get_media_list()[0].get_metadata().age is None
