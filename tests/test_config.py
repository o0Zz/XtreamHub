import copy
import os

import pytest

from xtreamhub.utils.passwordhash import verify_password
from xtreamhub.config import ConfigError, load_config, parse_config

EXAMPLE = os.path.join(os.path.dirname(__file__), "..", "config", "example.yaml")

MINIMAL = {
    "global": {"cache_db": "cache.sqlite"},
    "server": {"credentials": [{"username": "alice", "password": "secret"}]},
    "media_providers": [
        {"name": "local", "type": "filesystem", "uri": "/media"},
        {"name": "iptv", "type": "xtreamcode", "uri": "http://provider", "username": "u", "password": "p", "refresh_period_seconds": 60, "max_connection_count": 1},
    ],
    "groups": [
        {"name": "movies", "mode": "movies", "enable": True, "media_providers": ["local"],
         "filter_type": {"include": ["movie"]}, "filter_year": {"exclude": [1999]}, "order": {"by": "rate", "type": "desc"}},
        {"name": "tnt", "mode": "channels", "enable": True, "media_providers": ["iptv"], "verify_alive_seconds": 30,
         "order": {"by": "name", "type": "custom", "custom": [".*HD.*"]},
         "list": [{"channel_name": "TF1", "filter_name": {"include": ["TF1"]}}]},
    ],
}


def broken(path, value):
    """MINIMAL with the value at `path` replaced (or removed when value is `...`)."""
    data = copy.deepcopy(MINIMAL)
    node = data
    for key in path[:-1]:
        node = node[key]
    if value is ...:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return data


def test_example_configuration_is_valid():
    config = load_config(EXAMPLE)

    assert config.global_.metadata_source == "tmdb"
    assert config.tmdb.api_key
    assert [provider.type for provider in config.media_providers] == ["xtreamcode", "filesystem"]
    assert config.xmltv_providers[0].name == "xmltv_iptv1"
    assert config.groups[-1].channels[0].channel_name == "TF1"


def test_the_example_administrator_logs_in_with_the_password_its_comment_tells():
    [user] = load_config(EXAMPLE).admin.users
    assert user.username == "admin" and verify_password("admin", user.password_hash)


def test_minimal_configuration_and_defaults():
    config = parse_config(MINIMAL)

    assert config.global_.cache_expiration_seconds == 30 * 24 * 3600
    assert config.global_.metadata_source is None
    assert config.global_.refresh_category is None
    assert config.global_.ffmpeg == "ffmpeg"
    assert config.global_.font_file is None
    assert config.tmdb is None
    assert config.http_client.verify_https is True
    assert config.http_client.proxies is None
    assert config.server.bind_port == 8081
    assert config.server.credentials[0].max_connections == 5
    assert config.xmltv_providers == ()

    local, iptv = config.media_providers
    assert local.refresh_period_seconds == 600
    assert local.max_connection_count == 0
    assert iptv.method == "api"
    assert iptv.max_connection_count == 1

    movies, tnt = config.groups
    assert set(movies.filters) == {"filter_type", "filter_year"}
    assert movies.filters["filter_year"].exclude == (1999,)
    assert movies.order.by == "rate" and movies.order.type == "desc"
    assert tnt.verify_alive_seconds == 30
    assert tnt.order.custom == (".*HD.*",)
    assert tnt.channels[0].filter_name.include == ("TF1",)


def test_timezone():
    data = copy.deepcopy(MINIMAL)
    data["global"]["timezone_seconds"] = 7200

    assert parse_config(data).global_.timezone.utcoffset(None).total_seconds() == 7200


def test_empty_proxies_mean_no_proxy():
    data = copy.deepcopy(MINIMAL)
    data["http_client"] = {"verify_https": False, "proxies": {"http": None, "https": None}}
    assert parse_config(data).http_client.proxies is None

    data["http_client"]["proxies"]["https"] = "socks5://127.0.0.1:1080"
    assert parse_config(data).http_client.proxies == {"https": "socks5://127.0.0.1:1080"}


@pytest.mark.parametrize("data, message", [
    (broken(["global"], ...), "global: missing"),
    (broken(["global", "cache_db"], ...), "global.cache_db: missing"),
    (broken(["global", "metadata_source"], "netflix"), "global.metadata_source: unknown value 'netflix'"),
    (broken(["global", "metadata_source"], "tmdb"), "tmdb: missing"),
    (broken(["server", "credentials"], []), "server.credentials: at least one account"),
    (broken(["server", "bind_port"], "8081"), "server.bind_port: expected int, got str"),
    (broken(["media_providers", 0, "type"], "ftp"), "media_providers[0].type: unknown value 'ftp'"),
    (broken(["media_providers", 1, "password"], ...), "media_providers[1].password: missing"),
    (broken(["media_providers", 1, "name"], "local"), "media_providers: duplicated name 'local'"),
    (broken(["groups", 0, "media_providers"], ["nowhere"]), "groups[0].media_providers[0]: unknown media provider 'nowhere'"),
    (broken(["groups", 0, "mode"], "series"), "groups[0].mode: unknown value 'series'"),
    (broken(["groups", 0, "order", "by"], "size"), "groups[0].order.by: unknown value 'size'"),
    (broken(["groups", 0, "filter_type", "include"], ["film"]), "groups[0].filter_type.include[0]: unknown value 'film'"),
    (broken(["groups", 0, "filter_year", "exclude"], ["1999"]), "groups[0].filter_year.exclude[0]: expected int"),
    (broken(["groups", 1, "list"], ...), "groups[1].list: missing"),
    (broken(["groups", 1, "list", 0, "filter_name", "include"], ["TF1("]), "groups[1].list[0].filter_name.include[0]: invalid regular expression"),
    (broken(["groups", 1, "order", "custom"], ...), "groups[1].order.custom: missing"),
])
def test_errors_name_the_faulty_key(data, message):
    with pytest.raises(ConfigError) as error:
        parse_config(data)

    assert message in str(error.value)


def test_unreadable_file(tmp_path):
    with pytest.raises(ConfigError, match="Unable to read"):
        load_config(str(tmp_path / "missing.yaml"))

    bad = tmp_path / "bad.yaml"
    bad.write_text("global: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid YAML"):
        load_config(str(bad))

    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ConfigError, match="is empty"):
        load_config(str(empty))


def test_c411_provider():
    data = copy.deepcopy(MINIMAL)
    data["media_providers"].append({"name": "c411", "type": "c411", "api_key": "key", "query": {"category": 1, "sortBy": "seeders"}})

    c411 = parse_config(data).media_providers[-1]

    assert c411.uri == "https://c411.org"
    assert c411.api_key == "key"
    assert c411.query == {"category": "1", "sortBy": "seeders"}
    assert c411.refresh_period_seconds == 3600

    del data["media_providers"][-1]["api_key"]
    with pytest.raises(ConfigError, match=r"media_providers\[2\].api_key: missing"):
        parse_config(data)

    data["media_providers"][-1]["api_key"] = "key"
    data["media_providers"][-1]["query"] = {"category": [1, 2]}
    with pytest.raises(ConfigError, match=r"media_providers\[2\].query.category: expected str or int"):
        parse_config(data)


def test_c411_pages():
    data = copy.deepcopy(MINIMAL)
    data["media_providers"].append({"name": "c411", "type": "c411", "api_key": "key"})
    assert parse_config(data).media_providers[-1].pages == 1
    data["media_providers"][-1]["pages"] = 3
    assert parse_config(data).media_providers[-1].pages == 3
    data["media_providers"][-1]["pages"] = 0
    with pytest.raises(ConfigError, match=r"media_providers\[2\].pages: expected 1 to 20, got 0"):
        parse_config(data)


def test_c411_download_needs_a_torrent_client():
    data = copy.deepcopy(MINIMAL)
    data["media_providers"].append({"name": "c411", "type": "c411", "api_key": "key", "download": True})

    with pytest.raises(ConfigError, match=r"media_providers\[2\].download: needs the torrent section"):
        parse_config(data)

    data["torrent"] = {"type": "qbittorrent", "uri": "http://nas:8080", "username": "admin", "password": 1234}
    config = parse_config(data)

    assert config.media_providers[-1].download is True
    assert config.torrent.password == "1234"  # An all-digit password read as a number
    assert parse_config(MINIMAL).torrent is None

    data["torrent"] = {"type": "other", "uri": "http://nas:8080"}
    with pytest.raises(ConfigError, match=r"torrent\.type: unknown value 'other'"):
        parse_config(data)


def test_a_folder_is_listed_periodically_unless_a_period_is_given():
    # Non regression: a folder was only reloaded on a system notification, and some never come
    data = copy.deepcopy(MINIMAL)

    def by_name(config):
        return {provider.name: provider.refresh_period_seconds for provider in config.media_providers}

    assert by_name(parse_config(data))["local"] == 600
    data["media_providers"][0]["refresh_period_seconds"] = None
    assert by_name(parse_config(data))["local"] == 600
    data["media_providers"][0]["refresh_period_seconds"] = 60
    assert by_name(parse_config(data))["local"] == 60
    # The other provider types keep "no period": refreshed on demand only
    data["media_providers"].append({"name": "playlist", "type": "m3u", "uri": "http://example.org/playlist.m3u"})
    assert by_name(parse_config(data))["playlist"] is None


@pytest.mark.parametrize("path, value, message", [
    (["media_providers", 0, "refresh_period_seconds"], 0, r"media_providers\[0\].refresh_period_seconds: expected a positive number"),
    (["server", "trusted_proxies"], ["172.16.0.0/12", "nonsense"], r"server.trusted_proxies\[1\]: expected an address or a network"),
])
def test_values_that_broke_the_application_later(path, value, message):
    with pytest.raises(ConfigError, match=message):
        parse_config(broken(path, value))


@pytest.mark.parametrize("path, message", [
    (("http_proxy_server",), "http_proxy_server: not used anymore, replace it by server"),
    (("qbittorrent",), "qbittorrent: not used anymore, replace it by torrent"),
    (("global", "movie_parser"), r"global\.movie_parser: not used anymore, replace it by metadata_source"),
])
def test_a_former_name_is_refused_with_the_new_one(path, message):
    data = copy.deepcopy(MINIMAL)
    section = data["global"] if len(path) == 2 else data
    section[path[-1]] = {"uri": "http://nas:8080"} if len(path) == 1 else "imdb"
    if path[-1] == "http_proxy_server":
        del data["server"]  # The new name is told, not that it is missing
    with pytest.raises(ConfigError, match=message):
        parse_config(data)


def test_download_limit():
    data = copy.deepcopy(MINIMAL)
    data["torrent"] = {"type": "qbittorrent", "uri": "http://nas:8080"}
    assert (parse_config(data).torrent.max_downloads, parse_config(data).torrent.max_downloads_hours) == (0, 24)
    data["torrent"].update(max_downloads=5, max_downloads_hours=12)
    assert (parse_config(data).torrent.max_downloads, parse_config(data).torrent.max_downloads_hours) == (5, 12)
    for key, value in (("max_downloads", -1), ("max_downloads_hours", 0)):
        broken = {**data, "torrent": {**data["torrent"], key: value}}
        with pytest.raises(ConfigError, match=rf"torrent\.{key}: expected"):
            parse_config(broken)


def test_age_countries():
    data = copy.deepcopy(MINIMAL)
    data["global"].update(metadata_source="tmdb", age_countries=["DE", "FR"])
    data["tmdb"] = {"api_key": "k"}
    assert parse_config(data).global_.age_countries == ("DE", "FR")
    data["global"]["age_countries"] = ["de"]
    with pytest.raises(ConfigError, match=r"global\.age_countries\[0\]: expected a country code"):
        parse_config(data)
    data["global"].update(metadata_source=None, age_countries=["DE"])
    with pytest.raises(ConfigError, match="needs metadata_source"):
        parse_config(data)
