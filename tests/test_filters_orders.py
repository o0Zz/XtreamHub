import datetime

import pytest

from xtreamhub.filters import FilterCategory, FilterGenre, FilterName, FilterType, FilterYear, matches_all
from xtreamhub.media import MediaGenre, MediaType
from xtreamhub.metadata.base import MetadataBase
from xtreamhub.orders import OrderName, OrderRate, OrderType, OrderYear

from .fakes import make_media


def media(filename="Dune 2021.mkv", media_type=MediaType.Movie, year=2021, rate=8.0, genres=("sci-fi", "adventure"), category="Films"):
    result = make_media(filename, media_type, category=category, rate=rate, genres=list(genres))
    if year:
        result.get_metadata().release_date = datetime.datetime(year, 1, 1)
    return result


@pytest.mark.parametrize("media_filter, expected", [
    (FilterName(None, None), True),
    (FilterName([r"\.mkv$"], None), True),
    (FilterName(["dune"], None), True),                      # Case is ignored
    (FilterName([r"\.avi$", r"^Dune"], None), True),         # One include is enough
    (FilterName([r"\.avi$"], None), False),
    (FilterName(None, ["2021"]), False),
    (FilterName(["Dune"], ["2021"]), False),                 # Exclusion wins
    (FilterCategory(["^films$"], None), True),
    (FilterCategory(None, ["Films"]), False),
    (FilterGenre(["Sci-Fi"], None), True),
    (FilterGenre(["horror", "adventure"], None), True),
    (FilterGenre(["horror"], None), False),
    (FilterGenre(None, ["ADVENTURE"]), False),
    (FilterYear([2020, 2021], None), True),
    (FilterYear([2020], None), False),
    (FilterYear(None, [2021]), False),
    (FilterType(["movie", "serie"], None), True),
    (FilterType(["live"], None), False),
    (FilterType(None, ["movie"]), False),
])
def test_filters(media_filter, expected):
    assert media_filter.match(media()) is expected


def test_media_without_category_never_matches_a_category_filter():
    assert FilterCategory(None, None).match(media(category=None)) is False


def test_unknown_year_is_zero():
    assert FilterYear([0], None).match(media(year=None)) is True
    assert FilterYear([2021], None).match(media(year=None)) is False


def test_filter_that_fails_rejects_the_media_without_raising():
    class Broken:
        def get_metadata(self):
            raise RuntimeError("boom")

    assert FilterName([".*"], None).match(Broken()) is False


def test_matches_all():
    assert matches_all([], media())
    assert matches_all([FilterName(["Dune"], None), FilterYear([2021], None)], media())
    assert not matches_all([FilterName(["Dune"], None), FilterYear([1984], None)], media())


def filenames(medias):
    return [item.get_metadata().filename for item in medias]


def test_orders():
    medias = [media("b", year=2001, rate=5.0), media("c", year=1999, rate=9.0), media("a", year=2010, rate=7.0)]

    assert filenames(OrderName(OrderType.Asc).order(medias)) == ["a", "b", "c"]
    assert filenames(OrderName(OrderType.Desc).order(medias)) == ["c", "b", "a"]
    assert filenames(OrderRate(OrderType.Desc).order(medias)) == ["c", "a", "b"]
    assert filenames(OrderYear(OrderType.Asc).order(medias)) == ["c", "b", "a"]
    assert filenames(medias) == ["b", "c", "a"]  # The list given is not modified


def test_custom_order_ranks_by_first_matching_expression():
    medias = [media("TF1 SD"), media("TF1 backup"), media("TF1 FHD"), media("TF1 HD"), media("TF1 HD 2")]

    ordered = OrderName(OrderType.Custom, [".*FHD.*", ".*hd.*", ".*SD.*"]).order(medias)

    # "TF1 FHD" also matches ".*hd.*": the first expression wins. Unmatched media come last, incoming order kept.
    assert filenames(ordered) == ["TF1 FHD", "TF1 HD", "TF1 HD 2", "TF1 SD", "TF1 backup"]


def test_genres_from_source_names():
    assert MetadataBase.genres_from_str([" Science-Fiction ", "Aventure", "Inconnu", "adventure"]) == [MediaGenre.scifi, MediaGenre.adventure]
    assert MetadataBase.genres_from_str(["Comédie"]) == ["comedy"]  # A genre is equal to its text
