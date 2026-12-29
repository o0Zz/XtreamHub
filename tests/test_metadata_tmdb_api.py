"""TMDb source, against recorded shapes of answers. No network."""
import datetime
import logging

import pytest

from xtreamhub.media import MediaGenre
from xtreamhub.metadata.tmdb import MetadataTMDb
from xtreamhub.utils.httpclient import HTTPError

from .fakes import FakeHTTPClient

DUNE_1984 = {"id": 841, "title": "Dune", "release_date": "1984-12-14", "poster_path": "/old.jpg", "vote_average": 6.2, "genre_ids": [878]}
DUNE_2021 = {"id": 42, "title": "Dune", "release_date": "2021-09-15", "poster_path": "/dune.jpg", "backdrop_path": "/sand.jpg", "vote_average": 7.8,
             "overview": "Paul Atreides", "genre_ids": [878, 12, 99999]}
FARGO = {"id": 7, "name": "Fargo", "first_air_date": "2014-04-15", "poster_path": None, "vote_average": 8.3, "genre_ids": [80, 10765, 878]}


def make_source(**routes):
    http_client = FakeHTTPClient({(f"/3/{path.replace('__', '/')}", None): answer for path, answer in routes.items()})
    return MetadataTMDb(http_client, "the-key", "fr-FR"), http_client


def test_movie_of_the_right_year_with_two_small_requests():
    source, http_client = make_source(search__movie={"results": [DUNE_1984, DUNE_2021]}, movie__42={"runtime": 155})

    metadata = source.search("Dune (2021)", 2021)

    assert (metadata.title, metadata.year, metadata.rate, metadata.description, metadata.duration_s) == ("Dune", 2021, 7.8, "Paul Atreides", 155 * 60)
    assert metadata.cover_url == "https://image.tmdb.org/t/p/w500/dune.jpg"
    assert metadata.backdrop_url == "https://image.tmdb.org/t/p/w1280/sand.jpg"
    assert metadata.genres == [MediaGenre.scifi, MediaGenre.adventure]
    assert [(path, query) for path, query, _limiter in http_client.requests] == [
        ("/3/search/movie", {"api_key": "the-key", "language": "fr-FR", "query": "Dune"}),
        ("/3/movie/42", {"api_key": "the-key", "language": "fr-FR", "append_to_response": "release_dates"}),  # No videos, images, ...: the answer stays small
    ]


def test_serie_has_a_date_and_the_genres_of_the_series():
    source, _ = make_source(search__tv={"results": [FARGO]}, tv__7={"episode_run_time": [53, 60]})

    metadata = source.search("Fargo", None, serie=True)

    assert metadata.release_date == datetime.datetime(2014, 4, 15)
    assert metadata.duration_s == 53 * 60
    assert metadata.genres == [MediaGenre.crime, MediaGenre.scifi, MediaGenre.fantasy]
    assert metadata.cover_url is None


def test_a_movie_that_is_a_serie_for_tmdb_is_found():
    source, _ = make_source(search__movie={"results": []}, search__tv={"results": [FARGO]}, tv__7={"episode_run_time": []})
    metadata = source.search("Fargo")
    assert (metadata.title, metadata.duration_s) == ("Fargo", 0)


def test_closest_title_when_the_year_is_unknown():
    source, _ = make_source(search__movie={"results": [{**DUNE_2021, "id": 1, "title": "Dune World Story"}, DUNE_2021]}, movie__42={"runtime": None})
    assert source.search("Dune").title == "Dune"


def test_nothing_found():
    source, _ = make_source(search__movie={"results": []}, search__tv={"results": []})
    assert source.search("Unknown") is None
    assert source.search("") is None


def test_a_failing_search_is_told_but_failing_details_are_not():
    source, _ = make_source(search__movie=HTTPError("down"))
    with pytest.raises(HTTPError):
        source.search("Dune")

    source, _ = make_source(search__movie={"results": [DUNE_2021]}, movie__42=HTTPError("down"))
    metadata = source.search("Dune", 2021)
    assert (metadata.title, metadata.duration_s) == ("Dune", 0)


def test_the_key_is_never_logged(caplog):
    from xtreamhub.utils.httpclient import HTTPClient

    caplog.set_level(logging.DEBUG)
    http_client = HTTPClient(proxies={"https": "http://127.0.0.1:1"})  # Refused at once
    with pytest.raises(HTTPError) as error:
        MetadataTMDb(http_client, "the-key", "fr-FR").search("Dune")
    http_client.close()
    text = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("xtreamhub"))
    assert "api.themoviedb.org" in text
    assert "the-key" not in text + str(error.value)


def test_the_age_comes_with_the_details_without_another_request():
    ratings = {"results": [{"iso_3166_1": "FR", "release_dates": [{"certification": ""}, {"certification": "TP"}]}, {"iso_3166_1": "DE", "release_dates": []},
                           {"iso_3166_1": "GB", "release_dates": [{"certification": "12A"}, {"certification": "15"}]}]}
    movie = {"search__movie": {"results": [DUNE_2021]}, "movie__42": {"runtime": 155, "release_dates": ratings}}

    source, http_client = make_source(**movie)
    metadata = source.search("Dune", 2021)
    assert (metadata.age, metadata.duration_s) == ("15", 155 * 60)  # DE does not know, GB rated two versions
    assert [query.get("append_to_response") for _path, query, _limiter in http_client.requests] == [None, "release_dates"]

    ratings["results"] = ratings["results"][:1]
    assert make_source(**movie)[0].search("Dune", 2021).age == "0"
    ratings["results"] = []
    assert make_source(**movie)[0].search("Dune", 2021).age == ""

    serie, _ = make_source(search__tv={"results": [FARGO]}, tv__7={"content_ratings": {"results": [{"iso_3166_1": "DE", "rating": "16"}]}})
    assert serie.search("Fargo", serie=True).age == "16"


@pytest.mark.parametrize("rating, age", [
    ("12", "12"), ("12A", "12"), ("TP", "0"), ("0", "0"), (6, "6"), ("PG", "8"), ("PG-13", "13"), ("R", "17"), ("R18", "18"), ("TV-Y7", "7"), ("tv-ma", "17"),
    ("NR", ""), ("", ""), (None, ""),
])
def test_age_from_rating(rating, age):
    assert MetadataTMDb.age_from_rating(rating) == age
