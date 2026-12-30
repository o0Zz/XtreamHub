import datetime

import pytest
from xtreamhub.server import catalog
from xtreamhub.epg.model import XMLTV_EPGChannel, XMLTV_EPGProgramme
from xtreamhub.media import MediaType
from xtreamcodeserver import XTreamCodeCategory, XTreamCodeSerie, XTreamCodeType, XTreamCodeVod

from .fakes import FakeStream, make_media


class FakeGroup:
    def __init__(self, media_list, category_name=None):
        self.media_list = media_list
        self.category_name = category_name

    def get_media_list(self):
        return self.media_list

    def get_category_name(self):
        return self.category_name


def by_name(categories):
    return {category.get_name(): category for category in categories.values()}


def test_group_category_overrides_media_category():
    groups = [
        FakeGroup([make_media("a.mkv", category="Folder A"), make_media("b.mkv", category="Folder B")]),
        FakeGroup([make_media("c.mkv", category="Folder C")], category_name="Forced"),
        FakeGroup([make_media("orphan.mkv")]),  # No category at all: not published
    ]

    categories, count = catalog.build_categories(groups)

    assert count == 3
    assert set(by_name(categories)) == {"Folder A", "Folder B", "Forced"}


def test_same_name_different_type_gives_different_categories():
    # Non regression: the library gives both the same id, the second type used to be dropped
    medias = [make_media("TF1", MediaType.Live), make_media("film.mkv", MediaType.Movie), make_media("s.S01E01.mkv", MediaType.Serie, season=1, episode=1)]

    categories, count = catalog.build_categories([FakeGroup(medias, category_name="Mixed")])
    reversed_categories, _ = catalog.build_categories([FakeGroup(medias[::-1], category_name="Mixed")])

    assert count == 3
    assert sorted(category.get_type() for category in categories.values()) == [XTreamCodeType.VOD, XTreamCodeType.LIVE, XTreamCodeType.SERIE]
    assert all(len(category) == 1 for category in categories.values())
    # Ids do not depend on the order of the media: stable between two refreshes
    assert {category_id: category.get_type() for category_id, category in categories.items()} == \
           {category_id: category.get_type() for category_id, category in reversed_categories.items()}
    # The id of a category alone under its name is the default one of the library
    alone, _ = catalog.build_categories([FakeGroup(medias[1:2], category_name="Mixed")])
    assert list(alone) == [XTreamCodeCategory(name="Mixed", category_type=XTreamCodeType.VOD).get_entry_id()]


def test_refresh_movie_joins_its_category_or_creates_it():
    categories, _ = catalog.build_categories([FakeGroup([make_media("film.mkv"), make_media("TF1", MediaType.Live)], category_name="Tools")])

    catalog.add_refresh_entry(categories, "Tools", FakeStream())
    catalog.add_refresh_entry(categories, "Other", FakeStream())

    vod = {category.get_name(): category for category in categories.values() if category.get_type() == XTreamCodeType.VOD}
    assert sorted(entry.get_name() for entry in vod["Tools"].get_entries()) == ["Refresh", "film.mkv"]
    assert [entry.get_name() for entry in vod["Other"].get_entries()] == ["Refresh"]
    assert vod["Other"].get_entries()[0].get_cover_url() == catalog.REFRESH_COVER_URL
    assert len(categories) == 3


def test_refresh_movie_category_never_replaces_a_live_one_of_the_same_name():
    categories, _ = catalog.build_categories([FakeGroup([make_media("TF1", MediaType.Live)], category_name="Tools")])

    catalog.add_refresh_entry(categories, "Tools", FakeStream())

    assert sorted(category.get_type() for category in categories.values()) == [XTreamCodeType.VOD, XTreamCodeType.LIVE]


def test_movie_fields():
    media = make_media("Film 2020.mkv", MediaType.Movie, FakeStream("http://provider/movie/1.mkv"), title="Film", cover_url="http://cover")
    metadata = media.get_metadata()
    metadata.set_rate(7.5)
    metadata.description = "A film"
    metadata.genres = ["comedy", "sci-fi"]
    metadata.release_date = datetime.datetime(2020, 5, 17)
    metadata.duration_s = 5400
    metadata.age = "12"

    categories, _ = catalog.build_categories([FakeGroup([media], "Movies")])
    vod = by_name(categories)["Movies"].get_entries()[0]

    assert vod.get_name() == "Film 2020.mkv"
    assert vod.get_container_extension() == "mkv"
    assert vod.get_stream() is media.get_stream()
    assert vod.get_cover_url() == "http://cover"
    info = vod.get_info_json()["info"]
    assert info["age"] == "12"
    assert info["genre"] == "Comedy, Sci-fi"
    listed = vod.get_streams_json()
    assert (listed["age"], listed["genre"], listed["releasedate"], listed["duration_secs"]) == ("12", "Comedy, Sci-fi", "2020-05-17", "5400")


def test_serie_fields():
    episodes = [make_media(f"s.S01E0{number}.mkv", MediaType.Serie, title="Serie", season=1, episode=number, rate=8, genres=["comedy"], director="Someone",
                           actors=["A", "B"], release_date=datetime.datetime(2020, 5, 17), age="6") for number in (1, 2)]
    categories, _ = catalog.build_categories([FakeGroup(episodes, "Series")])

    [serie] = by_name(categories)["Series"].get_entries()
    listed = serie.get_serie_json()
    assert {key: listed[key] for key in ("genre", "rating", "releaseDate", "director", "cast", "age")} == {
        "genre": "Comedy", "rating": "8.0", "releaseDate": "2020-05-17", "director": "Someone", "cast": "A, B", "age": "6"}
    assert len(serie.get_all_episodes()) == 2


def test_live_fields():
    media = make_media("FR | TF1 HD", MediaType.Live, cover_url="http://logo")
    media.get_metadata().epg_channel_id = "tf1.fr"

    categories, _ = catalog.build_categories([FakeGroup([media], "TNT")])
    live = by_name(categories)["TNT"].get_entries()[0]

    assert live.get_name() == "FR | TF1 HD"
    assert live.get_epg_channel_id() == "tf1.fr"
    assert live.get_cover_url() == "http://logo"


def test_episodes_are_grouped_by_serie_and_season():
    def episode(filename, season, number):
        return make_media(filename, MediaType.Serie, title="My Serie", season=season, episode=number)

    groups = [FakeGroup([
        episode("My Serie S01E01.mkv", 1, 1),
        episode("My Serie S01E02.mkv", 1, 2),
        episode("My Serie S02E01.mkv", 2, 1),
        make_media("Other S01E01.mkv", MediaType.Serie, title="Other", season=1, episode=1),
    ], "Series")]

    categories, count = catalog.build_categories(groups)
    series = {serie.get_name(): serie for serie in by_name(categories)["Series"].get_entries()}

    assert count == 4
    assert set(series) == {"My Serie", "Other"}
    assert [season.get_season_number() for season in series["My Serie"].get_all_seasons()] == [1, 2]
    assert [len(season.get_all_episodes()) for season in series["My Serie"].get_all_seasons()] == [2, 1]
    assert len(series["My Serie"].get_all_episodes()) == 3


def test_broken_media_does_not_prevent_the_others():
    groups = [FakeGroup([
        make_media("Serie without numbers", MediaType.Serie, title="Broken"),
        make_media("bad extension.toolong", MediaType.Serie, title="Broken too", season=1, episode=1),
        make_media("good.mkv", MediaType.Movie),
        make_media("unknown", MediaType.Unknown),
    ], "All")]
    groups[0].media_list[1].get_metadata().set_extension(".toolong")

    categories, count = catalog.build_categories(groups)

    assert count == 1
    # The serie categories only received broken media: they are not published
    assert [(category.get_name(), category.get_type()) for category in categories.values()] == [("All", XTreamCodeType.VOD)]


def test_epg_channels():
    start = datetime.datetime(2026, 1, 1, 20, 0, tzinfo=datetime.UTC)
    channel = XMLTV_EPGChannel("tf1.fr", "TF1", "http://logo")
    channel.programmes.append(XMLTV_EPGProgramme(start, start + datetime.timedelta(hours=1), "Journal", "Les infos"))

    epg_channels = catalog.build_epg_channels([channel])

    assert len(epg_channels) == 1
    assert epg_channels[0].get_channel_id() == "tf1.fr"


@pytest.mark.parametrize("age", ["12", "0", ""])
def test_the_age_is_given_in_the_lists_and_the_details_and_not_in_the_names(age):
    medias = [make_media("Shrek", age=age), make_media("s.S01E01.mkv", MediaType.Serie, title="Serie", season=1, episode=1, age=age)]
    categories, _ = catalog.build_categories([FakeGroup(medias, "Kids")])
    vod, serie = [entry for category in categories.values() for entry in category.get_entries()]

    assert (vod.get_name(), serie.get_name()) == ("Shrek", "Serie")
    assert vod.get_streams_json()["age"] == vod.get_info_json()["info"]["age"] == age
    assert serie.get_serie_json()["age"] == serie.get_serie_info_json()["info"]["age"] == age
    # The ids the library gives to these names: players keep their favourites
    assert vod.get_entry_id() == XTreamCodeVod("Shrek", "mkv", FakeStream()).get_entry_id()
    assert serie.get_entry_id() == XTreamCodeSerie("Serie").get_entry_id()
