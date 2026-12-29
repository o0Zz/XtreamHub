import pytest

from xtreamhub.media import MediaGenre, MediaMetadata, MediaType
from xtreamhub.providers.base import ProviderError
from xtreamhub.providers.c411 import ProviderC411
from xtreamhub.utils.httpclient import HTTPError

from .fakes import FakeHTTPClient, FakeStream


def torrent(name, kind="movie", title=None, year=2026, season_episode=None, info_hash="a" * 40, **media):
    """A torrent as GET /api/torrents gives it (only the fields the provider reads)."""
    return {
        "infoHash": info_hash,
        "name": name,
        "subcategory": {"id": 6, "name": "Film"},
        "seasonEpisode": season_episode,
        "createdAt": "2026-10-28T23:27:28Z",
        "posterUrl": f"https://image.tmdb.org/t/p/w500/{name}.jpg",
        "media": None if kind is None else {"kind": kind, "title": title or name, "year": year, **media},
    }


def make_provider(answer, query=None, metadata_resolver=None, pages=1):
    http_client = FakeHTTPClient({("/api/torrents", None): answer})
    provider = ProviderC411("c411", "https://c411.org/", "the-key", query, [], metadata_resolver, 3600, None, http_client, pages=pages)
    return provider, http_client


class PosterResolver:
    """Finds a poster for every media it is asked about."""

    def __init__(self):
        self.asked = []

    def resolve(self, media, provider_lookup=None, provider_name=None):
        self.asked.append(media.get_metadata().title)
        return MediaMetadata(cover_url="https://tmdb/found.jpg", age="6")


def test_one_request_with_the_key_in_a_header_and_the_configured_query():
    provider, http_client = make_provider({"data": []}, query={"category": "1", "perPage": "50"})

    provider.refresh()

    assert len(http_client.requests) == 1
    path, query, _ = http_client.requests[0]
    assert path == "/api/torrents"
    assert query == {"page": "1", "perPage": "50", "sortBy": "seeders", "sortOrder": "desc", "category": "1"}
    assert "the-key" not in str(query)
    assert http_client.headers[0] == {"Authorization": "Bearer the-key"}


def test_a_movie_gets_the_title_poster_and_metadata_of_the_site():
    provider, _ = make_provider({"data": [torrent(
        "La.Bataille.de.Gaulle.2026.VFF.1080p.WEB.H265-GL0P", title="La Bataille de Gaulle", info_hash="2f39" + "0" * 36,
        genres=["Histoire", "Drame", "Inconnu"], rating=7.9, overview="Pendant la guerre", runtime=160,
        directors=["Antonin Baudry"], cast=["Simon Abkarian"], backdropUrl="https://image.tmdb.org/t/p/w1280/b.jpg")]})

    provider.refresh()

    [media] = provider.get_media_list()
    metadata = media.get_metadata()
    assert media.get_type() == MediaType.Movie
    assert metadata.filename == metadata.title == "La Bataille de Gaulle"
    assert metadata.cover_url == "https://image.tmdb.org/t/p/w500/La.Bataille.de.Gaulle.2026.VFF.1080p.WEB.H265-GL0P.jpg"
    assert metadata.backdrop_url == "https://image.tmdb.org/t/p/w1280/b.jpg"
    assert metadata.year == 2026
    assert metadata.rate == 7.9
    assert metadata.genres == [MediaGenre.history, MediaGenre.drama]
    assert metadata.description == "Pendant la guerre"
    assert metadata.duration_s == 160 * 60
    assert metadata.director == "Antonin Baudry"
    assert metadata.actors == ["Simon Abkarian"]
    assert metadata.category == "Film"
    assert metadata.added_timestamp > 0
    assert media.get_uri() == "https://c411.org/torrents/2f39" + "0" * 36


def test_episodes_are_series_and_what_cannot_be_published_is_skipped():
    provider, _ = make_provider({"data": [
        torrent("Tulsa.King.S04E09.MULTi.1080p", kind="tv", title="Tulsa King", season_episode="S04E09"),
        torrent("Blade.Runner.2099.S01", kind="tv", title="Blade Runner 2099", season_episode="S01"),  # Whole season: no episode number
        # Non regression: a season pack published as its last episode, the site gave it one
        torrent("Silo.S03.MULTi.VFF.1080p", kind="tv", title="Silo", season_episode="S03E10"),
        torrent("Some.Application", kind=None),
        torrent("Some.Game", kind="game"),
    ]})

    provider.refresh()

    [media] = provider.get_media_list()
    metadata = media.get_metadata()
    assert media.get_type() == MediaType.Serie
    assert (metadata.title, metadata.season, metadata.episode) == ("Tulsa King", 4, 9)
    assert metadata.filename == "Tulsa King S04E09"


def test_the_same_movie_in_several_releases_is_listed_once_the_first_kept():
    provider, _ = make_provider({"data": [
        torrent("Spider-Man.2026.1080p", title="Spider-Man : Brand New Day", info_hash="1" * 40),
        torrent("Spider-Man.2026.2160p", title="Spider-Man : Brand New Day", info_hash="2" * 40),
        torrent("Spider-Man.2002.1080p", title="Spider-Man : Brand New Day", year=2002, info_hash="3" * 40),
    ]})

    provider.refresh()

    assert [media.get_uri()[-40:] for media in provider.get_media_list()] == ["1" * 40, "3" * 40]


def test_the_spellings_of_a_title_are_one_serie():
    provider, _ = make_provider({"data": [
        torrent("Dexter.S02E07", kind="tv", title="Dexter - Résurrection", season_episode="S02E07", info_hash="1" * 40),
        torrent("Dexter.S02E07.1080p", kind="tv", title="Dexter: Resurrection", season_episode="S02E07", info_hash="2" * 40),
        torrent("Dexter.S02E08", kind="tv", title="Dexter : Résurrection", season_episode="S02E08", info_hash="3" * 40),
    ]})

    provider.refresh()

    assert [(media.get_metadata().title, media.get_metadata().episode) for media in provider.get_media_list()] == [
        ("Dexter - Résurrection", 7), ("Dexter - Résurrection", 8)]


def test_titles_without_letters_are_not_the_same_movie():
    provider, _ = make_provider({"data": [torrent("a", title="???"), torrent("b", title="!!!")]})

    provider.refresh()

    assert len(provider.get_media_list()) == 2


def test_several_pages_make_one_list():
    def page(query):
        number = int(query["page"])
        return {"data": [torrent("Michael", title="Michael"), torrent(f"Movie.{number}", title=f"Movie {number}")], "meta": {"totalPages": 3}}
    provider, http_client = make_provider(page, pages=2)
    provider.refresh()
    assert [media.get_metadata().title for media in provider.get_media_list()] == ["Michael", "Movie 1", "Movie 2"]
    assert [query["page"] for _, query, _ in http_client.requests] == ["1", "2"]

    provider, http_client = make_provider(page, pages=10)
    provider.refresh()
    assert len(http_client.requests) == 3  # Not after the last page


def test_homonyms_without_a_year_are_all_kept():
    provider, _ = make_provider({"data": [
        torrent("Home.1080p", title="Home", year=None, info_hash="1" * 40),
        torrent("Home.720p", title="Home", year=None, info_hash="2" * 40),
    ]})

    provider.refresh()

    assert len(provider.get_media_list()) == 2


def test_the_metadata_source_completes_what_the_site_gives():
    no_poster = torrent("Rare.Movie", title="Rare Movie")
    no_poster["posterUrl"] = None
    resolver = PosterResolver()
    provider, _ = make_provider({"data": [torrent("Michael"), no_poster]}, metadata_resolver=resolver)

    provider.refresh()

    assert resolver.asked == ["Michael", "Rare Movie"]
    metadata = [media.get_metadata() for media in provider.get_media_list()]
    assert [item.cover_url for item in metadata] == ["https://image.tmdb.org/t/p/w500/Michael.jpg", "https://tmdb/found.jpg"]  # The one of the site is kept
    assert [item.age for item in metadata] == ["6", "6"]


def test_an_unreadable_torrent_does_not_prevent_the_others():
    provider, _ = make_provider({"data": [{"media": {"kind": "movie"}}, torrent("Michael")]})

    provider.refresh()

    assert [media.get_metadata().title for media in provider.get_media_list()] == ["Michael"]


class RecordingDownloader:
    def __init__(self):
        self.streams = []

    def stream(self, title, infohash, torrent_url, limiter=None):
        self.streams.append((title, infohash, torrent_url))
        return FakeStream(uri=f"torrent://{infohash}")


def test_with_a_downloader_playing_a_media_downloads_its_torrent():
    downloader = RecordingDownloader()
    http_client = FakeHTTPClient({("/api/torrents", None): {"data": [torrent("Michael.2026.1080p", title="Michael", info_hash="f" * 40)]}})
    provider = ProviderC411("c411", "https://c411.org", "the-key", None, [], None, 3600, None, http_client, downloader=downloader)

    provider.refresh()

    [media] = provider.get_media_list()
    assert media.get_uri() == "torrent://" + "f" * 40
    assert media.get_metadata().extension == "mp4"
    assert downloader.streams == [("Michael", "f" * 40, "https://c411.org/api?t=get&id=" + "f" * 40 + "&apikey=the-key")]


@pytest.mark.parametrize("answer, message", [
    (HTTPError("GET https://c411.org/api/torrents: HTTP status 401", 401), "check api_key"),
    (HTTPError("GET https://c411.org/api/torrents: HTTP status 500", 500), "HTTP status 500"),
    (["not", "a", "listing"], "unexpected answer"),
])
def test_a_failed_refresh_keeps_the_previous_media(answer, message):
    provider, http_client = make_provider({"data": [torrent("Michael")]})
    provider.refresh()
    published = provider.get_media_list()

    http_client.routes[("/api/torrents", None)] = answer
    with pytest.raises(ProviderError, match=message):
        provider.refresh()

    assert provider.get_media_list() is published
