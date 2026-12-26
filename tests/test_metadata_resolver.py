import datetime

import pytest

from xtreamhub.media import MediaMetadata, MediaType
from xtreamhub.metadata.resolver import MetadataResolver, cache_key

from .fakes import make_media


class FakeParser:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def parse(self, name, year=None, serie=False):
        self.calls.append((name, year, serie))
        if self.error:
            raise self.error
        return self.result


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def online(cover="http://online/cover.jpg", **fields):
    metadata = MediaMetadata(cover_url=cover)
    metadata.description = fields.get("description", "Online description")
    metadata.set_rate(fields.get("rate", 8.0))
    return metadata


def movie(title="Dune", year=None, cover=None):
    media = make_media(f"{title}.mkv", MediaType.Movie, title=title, cover_url=cover)
    if year:
        media.get_metadata().release_date = datetime.datetime(year, 1, 1)
    return media


@pytest.mark.parametrize("a, b, same", [
    ((MediaType.Movie, "Dune", 2021), (MediaType.Movie, "  dune ", 2021), True),
    ((MediaType.Movie, "Dune", 2021), (MediaType.Movie, "Dune", 1984), False),   # Remake
    ((MediaType.Movie, "Fargo", 0), (MediaType.Serie, "Fargo", 0), False),      # Movie and serie of the same name
    ((MediaType.Movie, "Dune", 0), (MediaType.Movie, "Dune", None), True),
])
def test_cache_key(a, b, same):
    assert (cache_key(*a) == cache_key(*b)) is same


def test_result_is_cached():
    parser = FakeParser(online())
    resolver = MetadataResolver({}, parser)

    first = resolver.resolve(movie("Dune", 2021))
    second = resolver.resolve(movie("Dune", 2021))

    assert first.cover_url == second.cover_url == "http://online/cover.jpg"
    assert parser.calls == [("Dune", 2021, False)]


def test_movie_and_serie_of_same_title_do_not_share_metadata():
    parser = FakeParser(online())
    resolver = MetadataResolver({}, parser)

    resolver.resolve(movie("Fargo"))
    resolver.resolve(make_media("Fargo S01E01.mkv", MediaType.Serie, title="Fargo", season=1, episode=1))

    assert parser.calls == [("Fargo", 0, False), ("Fargo", 0, True)]


def test_result_without_cover_is_searched_again_after_the_miss_delay():
    clock = Clock()
    parser = FakeParser(None)
    resolver = MetadataResolver({}, parser, miss_expiration_seconds=3600, clock=clock)

    assert resolver.resolve(movie()).cover_url is None
    clock.now += 3599
    resolver.resolve(movie())
    assert len(parser.calls) == 1  # Still trusted: the online source is not hammered at every refresh

    clock.now += 2
    parser.result = online()
    assert resolver.resolve(movie()).cover_url == "http://online/cover.jpg"
    assert len(parser.calls) == 2

    clock.now += 10 * 3600
    resolver.resolve(movie())
    assert len(parser.calls) == 2  # Complete: kept until the cache itself drops it


def test_media_that_already_has_a_cover_is_complete():
    clock = Clock()
    parser = FakeParser(online(cover=None))
    resolver = MetadataResolver({}, parser, miss_expiration_seconds=3600, clock=clock)

    resolver.resolve(movie(cover="http://provider/logo.png"))
    clock.now += 7200
    resolver.resolve(movie(cover="http://provider/logo.png"))

    assert len(parser.calls) == 1


def test_provider_is_asked_first_and_online_source_fills_the_gaps():
    parser = FakeParser(online(description="Online description"))
    resolver = MetadataResolver({}, parser)
    provider_metadata = MediaMetadata()
    provider_metadata.description = "Provider description"

    found = resolver.resolve(movie(), provider_lookup=lambda media: provider_metadata)

    assert found.description == "Provider description"
    assert found.cover_url == "http://online/cover.jpg"
    assert found.rate == 8.0


def test_online_source_is_not_asked_when_provider_gives_a_cover():
    parser = FakeParser(online())
    resolver = MetadataResolver({}, parser)

    found = resolver.resolve(movie(), provider_lookup=lambda media: MediaMetadata(cover_url="http://provider/cover.jpg"))

    assert found.cover_url == "http://provider/cover.jpg"
    assert parser.calls == []


def test_failing_sources_never_raise_and_are_retried_after_the_miss_delay():
    clock = Clock()
    parser = FakeParser(error=OSError("network down"))
    resolver = MetadataResolver({}, parser, miss_expiration_seconds=3600, clock=clock)

    def failing_lookup(media):
        raise ValueError("bad answer")

    assert resolver.resolve(movie(), provider_lookup=failing_lookup).cover_url is None
    resolver.resolve(movie(), provider_lookup=failing_lookup)
    assert len(parser.calls) == 1

    clock.now += 3601
    parser.error, parser.result = None, online()
    assert resolver.resolve(movie(), provider_lookup=failing_lookup).cover_url == "http://online/cover.jpg"


def test_no_parser():
    assert MetadataResolver({}).resolve(movie()).cover_url is None


def test_legacy_entries_keyed_by_title_are_reused_when_useful():
    legacy_found = online()
    cache = {"Dune": legacy_found.to_dict(), "Tron": MediaMetadata().to_dict()}
    parser = FakeParser(online(cover="http://online/tron.jpg"))
    resolver = MetadataResolver(cache, parser)

    assert resolver.resolve(movie("Dune")).cover_url == "http://online/cover.jpg"
    assert parser.calls == []
    # The empty entries of the old cache (kept 30 days whatever happened) are searched again
    assert resolver.resolve(movie("Tron")).cover_url == "http://online/tron.jpg"


def test_unreadable_cache_entry_is_ignored():
    cache = {cache_key(MediaType.Movie, "Dune", 0): "garbage"}
    parser = FakeParser(online())

    assert MetadataResolver(cache, parser).resolve(movie()).cover_url == "http://online/cover.jpg"
