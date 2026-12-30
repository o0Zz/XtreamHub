import datetime
import json

from xtreamhub.media import MediaMetadata


def test_update_only_fills_missing_fields():
    metadata = MediaMetadata(filename="film.mkv", title="Local title")
    online = MediaMetadata(title="Online title", cover_url="http://cover")
    online.set_rate("7,5")
    online.description = "A film"

    metadata.update(online)

    assert metadata.title == "Local title"
    assert metadata.cover_url == "http://cover"
    assert metadata.rate == 7.5
    assert metadata.description == "A film"


def test_update_fills_missing_filename():
    # Non regression: used to raise AttributeError (set_name does not exist)
    metadata = MediaMetadata()
    metadata.update(MediaMetadata(filename="film.mkv"))

    assert metadata.filename == "film.mkv"


def test_dict_round_trip():
    metadata = MediaMetadata(filename="serie.S01E02.mkv", title="Serie", season=1, episode=2, episode_title="Pilot")
    metadata.genres = ["comedy"]
    metadata.release_date = datetime.datetime(2024, 5, 1)

    copy = MediaMetadata.from_dict(json.loads(json.dumps(metadata.to_dict())))  # As the cache keeps it

    assert copy.to_dict() == metadata.to_dict()
    assert copy.release_date == metadata.release_date
    assert copy.year == 2024
    assert copy.is_serie()
    assert copy.extension == ".mkv"


def test_a_full_release_date_replaces_the_year_of_a_name_only():
    full = MediaMetadata(release_date=datetime.datetime(2021, 9, 15))
    for known, expected in ((datetime.datetime(2021, 1, 1), full.release_date), (datetime.datetime(2020, 1, 1), datetime.datetime(2020, 1, 1)),
                            (datetime.datetime(2021, 5, 3), datetime.datetime(2021, 5, 3)), (None, full.release_date)):
        metadata = MediaMetadata(release_date=known)
        metadata.update(full)
        assert metadata.release_date == expected
        metadata.update(MediaMetadata())
        assert metadata.release_date == expected
