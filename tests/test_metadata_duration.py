"""Duration of a movie from each online metadata source, without network."""
from types import SimpleNamespace

import pytest

from xtreamhub.media import MediaBase, MediaMetadata, MediaType
from xtreamhub.metadata import tmdb
from xtreamhub.metadata.allocine import iso_duration_s
from xtreamhub.metadata.imdb_ import runtime_s
from xtreamhub.metadata.resolver import MetadataResolver


@pytest.mark.parametrize("text, expected", [
    ("PT1H56M", 116 * 60),
    ("PT2H00M00S", 7200),
    ("PT45M", 45 * 60),
    ("PT1H30M15S", 5415),
    ("", 0),
    ("1h30", 0),
    (None, 0),
])
def test_allocine_duration(text, expected):
    assert iso_duration_s(text) == expected


@pytest.mark.parametrize("runtimes, expected", [
    (["136"], 136 * 60),
    (["USA:142", "120"], 142 * 60),
    ([], 0),
    (None, 0),
    (["unknown"], 0),
])
def test_imdb_duration(runtimes, expected):
    assert runtime_s(runtimes) == expected


def tmdb_result(**values):
    defaults = {"id": 42, "poster_path": None, "backdrop_path": None, "vote_average": 7.5, "overview": "", "genre_ids": []}
    return SimpleNamespace(**{**defaults, **values})


class FakeTMDb:
    """Stands for the Movie and TV classes of tmdbv3api."""
    def __init__(self, results, details=None, error=None):
        self.results = results
        self.details_answer = details
        self.error = error
        self.details_calls = []

    def __call__(self):
        return self

    def search(self, name):
        return self.results

    def details(self, media_id, append_to_response=None):
        self.details_calls.append((media_id, append_to_response))
        if self.error:
            raise self.error
        return self.details_answer


@pytest.fixture
def parser():
    return tmdb.MetadataTMDb("key", "fr-FR")


def test_tmdb_movie_duration_comes_from_one_light_details_request(parser, monkeypatch):
    movie = FakeTMDb([tmdb_result(title="Dune", release_date="2021-09-15")], details=SimpleNamespace(runtime=155))
    monkeypatch.setattr(tmdb, "Movie", movie)

    metadata = parser.parse("Dune", 2021)

    assert metadata.duration_s == 155 * 60
    assert movie.details_calls == [(42, "")]  # No videos, images, ... appended: the answer stays small


def test_tmdb_serie_duration_is_the_one_of_its_episodes(parser, monkeypatch):
    serie = FakeTMDb([tmdb_result(name="Fargo", first_air_date="2014-04-15")], details=SimpleNamespace(episode_run_time=[53, 60]))
    monkeypatch.setattr(tmdb, "TV", serie)

    assert parser.parse("Fargo", 2014, serie=True).duration_s == 53 * 60


def test_tmdb_failing_details_keep_the_rest_of_the_metadata(parser, monkeypatch):
    movie = FakeTMDb([tmdb_result(title="Dune", release_date="2021-09-15")], error=ConnectionError("down"))
    monkeypatch.setattr(tmdb, "Movie", movie)

    metadata = parser.parse("Dune", 2021)

    assert metadata.title == "Dune"
    assert metadata.duration_s == 0


def test_duration_is_kept_in_the_cache():
    class Parser:
        calls = 0

        def parse(self, name, year=None, serie=False):
            Parser.calls += 1
            return MediaMetadata(title=name, cover_url="http://cover", duration_s=5400)

    cache = {}
    resolver = MetadataResolver(cache, Parser())
    media = MediaBase(None, MediaType.Movie, MediaMetadata(title="Dune"))

    assert resolver.resolve(media).duration_s == 5400
    assert MetadataResolver(cache, Parser()).resolve(media).duration_s == 5400
    assert Parser.calls == 1  # The second answer came from the cache
