import datetime

import pytest
from xtreamcodeserver.providers.inmemory.proxy_registry import XTreamCodeProxyMemoryRegistry
from xtreamcodeserver.stream.playlistproxystream import XTreamCodePlaylistProxyStream

from xtreamhub.filters import FilterName
from xtreamhub.media import MediaType
from xtreamhub.metadata.resolver import MetadataResolver
from xtreamhub.providers.base import ProviderError
from xtreamhub.providers.xtreamcode import ProviderXTreamCode
from xtreamhub.streams.limited import LimitedStream
from xtreamhub.utils.connectionlimiter import ConnectionLimiter
from xtreamhub.utils.httpclient import HTTPError

from .fakes import FakeHTTPClient

URI = "http://provider.example.org:8080"
API = "/player_api.php"

PLAYLIST = f"""#EXTM3U
#EXTINF:-1 tvg-id="tf1.fr" tvg-name="FR | TF1 HD" tvg-logo="http://logo/tf1.png" group-title="TNT",FR | TF1 HD
{URI}/bob/secret/1
#EXTINF:-1 tvg-id="" tvg-name="My Serie S01E02" tvg-logo="http://logo/serie.png" group-title="Series",My Serie S01E02
{URI}/series/bob/secret/20.mkv
#EXTINF:-1 tvg-id="" tvg-name="Dune 2021" tvg-logo="http://logo/dune.png" group-title="Films",Dune 2021
{URI}/movie/bob/secret/30.mkv
#EXTINF:-1 tvg-id="" tvg-name="Only In Playlist" tvg-logo="" group-title="Films",Only In Playlist
{URI}/movie/bob/secret/31.mp4
"""


def routes(**overrides):
    answers = {
        (API, None): {"user_info": {"exp_date": "1893456000"}},
        (API, "get_live_categories"): [{"category_id": "1", "category_name": "TNT"}],
        (API, "get_live_streams"): [
            {"name": "FR | TF1 HD", "stream_id": 1, "stream_icon": "http://logo/tf1.png", "epg_channel_id": "tf1.fr", "category_id": "1"},
            {"name": "Broken, no id"},
        ],
        (API, "get_vod_categories"): [{"category_id": 7, "category_name": "Films"}],
        (API, "get_vod_streams"): [
            {"name": "Dune 2021", "stream_id": 30, "stream_icon": "http://logo/dune.png", "container_extension": "mkv", "rating": "8,1", "added": "1700000000", "category_id": "7"},
            {"name": "Unknown category", "stream_id": 32, "stream_icon": "", "container_extension": "avi", "rating": None, "added": None, "category_id": "99"},
        ],
        ("/get.php", None): PLAYLIST,
    }
    answers.update({(API if action != "playlist" else "/get.php", None if action in ("playlist", "user_info") else action): answer for action, answer in overrides.items()})
    return answers


def make_provider(method, http_client=None, **kwargs):
    http_client = http_client or FakeHTTPClient(routes())
    provider = ProviderXTreamCode("iptv", URI + "/", "bob", "secret", method, kwargs.pop("filters", []), kwargs.pop("resolver", None), None, None,
                                  proxy_registry=XTreamCodeProxyMemoryRegistry(), http_client=http_client, **kwargs)
    return provider, http_client


def by_filename(provider):
    return {media.get_metadata().filename: media for media in provider.get_media_list()}


def test_api_method():
    provider, http_client = make_provider("api")

    provider.refresh()
    medias = by_filename(provider)

    assert set(medias) == {"FR | TF1 HD", "Dune 2021", "Unknown category"}  # The stream without id is skipped, not fatal
    live = medias["FR | TF1 HD"]
    assert live.get_type() == MediaType.Live
    assert live.get_uri() == f"{URI}/live/bob/secret/1.ts"
    assert isinstance(live.get_stream(), XTreamCodePlaylistProxyStream)
    assert live.get_metadata().category == "TNT"
    assert live.get_metadata().epg_channel_id == "tf1.fr"

    movie = medias["Dune 2021"]
    assert movie.get_type() == MediaType.Movie
    assert movie.get_uri() == f"{URI}/movie/bob/secret/30.mkv"
    assert movie.get_metadata().category == "Films"  # Category ids are compared whatever their JSON type
    assert movie.get_metadata().rate == 8.1
    assert movie.get_metadata().extension == "mkv"
    assert medias["Unknown category"].get_metadata().category == ""

    assert provider.get_expiration_date() == datetime.datetime(2030, 1, 1, tzinfo=datetime.UTC)
    assert all(query["username"] == "bob" and query["password"] == "secret" for _, query, _ in http_client.requests)
    assert "/get.php" not in [path for path, _, _ in http_client.requests]


def test_m3u_method_does_not_publish_movies_twice():
    provider, _ = make_provider("m3u")

    provider.refresh()
    medias = by_filename(provider)

    # "Dune 2021" is in the playlist and in the API: only the API one (rate, date) is kept
    assert sorted(medias) == ["Dune 2021", "FR | TF1 HD", "My Serie S01E02.mkv", "Only In Playlist.mp4", "Unknown category"]
    assert medias["Dune 2021"].get_metadata().rate == 8.1
    assert medias["FR | TF1 HD"].get_type() == MediaType.Live
    serie = medias["My Serie S01E02.mkv"]
    assert (serie.get_type(), serie.get_metadata().season, serie.get_metadata().episode) == (MediaType.Serie, 1, 2)
    assert medias["Only In Playlist.mp4"].get_type() == MediaType.Movie


def test_m3u_method_falls_back_on_playlist_movies_when_the_api_is_down():
    provider, _ = make_provider("m3u", FakeHTTPClient(routes(get_vod_streams=HTTPError("HTTP status 500", 500))))

    provider.refresh()

    assert sorted(by_filename(provider)) == ["Dune 2021.mkv", "FR | TF1 HD", "My Serie S01E02.mkv", "Only In Playlist.mp4"]


@pytest.mark.parametrize("method, broken", [
    ("api", {"get_live_streams": HTTPError("HTTP status 502", 502)}),
    ("api", {"get_vod_streams": "<html>Maintenance</html>"}),
    ("api", {"get_vod_streams": {"error": "auth"}}),
    ("m3u", {"playlist": HTTPError("timeout")}),
    ("m3u", {"playlist": "<html>Maintenance</html>"}),
])
def test_unreadable_server_fails_the_refresh_and_keeps_previous_media(method, broken):
    provider, http_client = make_provider(method)
    provider.refresh()
    before = sorted(by_filename(provider))

    http_client.routes = routes(**broken)
    with pytest.raises(ProviderError) as error:
        provider.refresh()

    assert sorted(by_filename(provider)) == before
    assert "secret" not in str(error.value)


def test_expiration_date_failure_is_not_fatal():
    provider, _ = make_provider("api", FakeHTTPClient(routes(user_info={"user_info": {"auth": 0}})))

    provider.refresh()

    assert provider.get_expiration_date() is None
    assert len(provider.get_media_list()) == 3


def test_filters_are_applied():
    provider, _ = make_provider("api", filters=[FilterName(["Dune"], None)])

    provider.refresh()

    assert list(by_filename(provider)) == ["Dune 2021"]


def test_special_characters_in_credentials_are_encoded():
    http_client = FakeHTTPClient(routes())
    provider = ProviderXTreamCode("iptv", URI, "b&b", "p/ss word", "api", [], None, None, None,
                                  proxy_registry=XTreamCodeProxyMemoryRegistry(), http_client=http_client)

    provider.refresh()

    assert http_client.requests[0][1] == {"username": "b&b", "password": "p/ss word"}
    assert by_filename(provider)["Dune 2021"].get_uri() == f"{URI}/movie/b%26b/p%2Fss%20word/30.mkv"


def test_the_year_of_the_name_is_known():
    provider, _ = make_provider("api")
    provider.refresh()
    medias = by_filename(provider)
    assert (medias["Dune 2021"].get_metadata().year, medias["Unknown category"].get_metadata().year) == (2021, 0)


def test_movie_metadata_comes_from_the_server():
    vod_info = {
        "movie_data": {"name": "Dune 2021", "container_extension": "mkv"},
        "info": {"name": "Dune", "cover_big": "http://cover/dune.jpg", "plot": "Arrakis.", "genre": "Science Fiction / Aventure, Inconnu",
                 "cast": "Timothée Chalamet, Zendaya", "director": "Denis Villeneuve", "releasedate": "2021-09-15", "rating": "8.1",
                 "duration_secs": "9300", "age": "", "mpaa_rating": "PG-13", "backdrop_path": ["http://backdrop/dune.jpg"]},
    }
    calls = []

    def get_vod_info(query):
        calls.append(query["vod_id"])
        return vod_info if query["vod_id"] == "30" else {"movie_data": {"name": "x", "container_extension": "avi"}, "info": []}

    http_client = FakeHTTPClient(routes(get_vod_info=get_vod_info))
    provider, _ = make_provider("api", http_client, resolver=MetadataResolver({}))

    provider.refresh()
    dune = by_filename(provider)["Dune 2021"].get_metadata()

    assert sorted(calls) == ["30", "32"]  # Movies only, live channels are not searched
    assert dune.description == "Arrakis."
    assert dune.genres == ["sci-fi", "adventure"]
    assert dune.actors == ["Timothée Chalamet", "Zendaya"]
    assert dune.director == "Denis Villeneuve"
    assert dune.release_date == datetime.datetime(2021, 9, 15)
    assert dune.duration_s == 9300
    assert dune.age == "13"
    assert dune.backdrop_url == "http://backdrop/dune.jpg"
    assert dune.cover_url == "http://logo/dune.png"  # What the listing gave is kept

    provider.refresh()
    assert sorted(calls) == ["30", "32"]  # Cached: the server is not asked again


def test_streams_and_requests_share_the_limiter_of_the_server():
    limiter = ConnectionLimiter(1)
    provider, http_client = make_provider("m3u", limiter=limiter)

    provider.refresh()

    assert all(isinstance(media.get_stream(), LimitedStream) for media in provider.get_media_list())
    assert all(request_limiter is limiter for _, _, request_limiter in http_client.requests)
    assert by_filename(provider)["FR | TF1 HD"].get_uri() == f"{URI}/bob/secret/1"
