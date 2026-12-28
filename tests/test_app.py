import dataclasses
import logging
import threading
import time

import pytest

from xtreamhub.app import Application, XmltvProviderRefreshed
from xtreamhub.config import parse_config
from xtreamhub.epg.model import XMLTV_EPGChannel
from xtreamcodeserver import XTreamCodeType

PLAYLIST = """#EXTM3U
#EXTINF:-1 tvg-id="tf1.fr" tvg-name="FR | TF1 HD" tvg-logo="http://logo/tf1.png" group-title="TNT",FR | TF1 HD
http://provider.example.org:8080/username/password/1
#EXTINF:-1 tvg-id="tf1.fr" tvg-name="FR | TF1 SD" tvg-logo="http://logo/tf1.png" group-title="TNT",FR | TF1 SD
http://provider.example.org:8080/username/password/2
#EXTINF:-1 tvg-name="Big Film 2020" tvg-logo="http://logo/film.png" group-title="Films",Big Film 2020
http://provider.example.org:8080/movie/username/password/3.mkv
"""


@pytest.fixture
def application(tmp_path):
    media = tmp_path / "media"
    (media / "Films").mkdir(parents=True)
    (media / "Films" / "Local Film 2019.mkv").write_bytes(b"")
    (media / "My Serie").mkdir()
    (media / "My Serie" / "My.Serie.S01E01.mkv").write_bytes(b"")
    (media / "My Serie" / "My.Serie.S01E02.mkv").write_bytes(b"")
    (media / "My Serie" / "notes.txt").write_bytes(b"")
    playlist = tmp_path / "playlist.m3u"
    playlist.write_text(PLAYLIST, encoding="utf-8")

    config = parse_config({
        "global": {"cache_db": str(tmp_path / "cache.sqlite")},
        "server": {"credentials": [{"username": "alice", "password": "secret"}], "bind_addr": "127.0.0.1", "bind_port": 0},
        "media_providers": [
            {"name": "local", "type": "filesystem", "uri": str(media), "filter_name": {"include": [r".*\.mkv"]}},
            {"name": "playlist", "type": "m3u", "uri": str(playlist)},
        ],
        "groups": [
            {"name": "local", "mode": "movies", "enable": True, "media_providers": ["local"], "order": {"by": "name"}},
            {"name": "films", "mode": "movies", "enable": True, "media_providers": ["playlist"], "filter_type": {"include": ["movie"]}},
            {"name": "tnt", "mode": "channels", "enable": True, "media_providers": ["playlist"], "category_name": "TNT",
             "order": {"by": "name", "type": "custom", "custom": [".*HD.*", ".*SD.*"]},
             "list": [{"channel_name": "TF1", "filter_name": {"include": ["TF1"]}}]},
            {"name": "disabled", "mode": "movies", "enable": False, "media_providers": ["playlist"], "category_name": "Never"},
        ],
    })

    application = Application(config)
    yield application
    application.close()


def names(application, category_type):
    return sorted(entry.get_name() for entry in application.m_entry_provider.get_entries(category_type))


def test_catalog_is_published_when_providers_refresh(application):
    for provider in application.m_media_providers.values():
        provider.refresh()

    # Providers only post events: nothing is published before the event loop handles them
    assert names(application, XTreamCodeType.VOD) == []
    assert application.m_event_loop.process_pending() == 2

    assert names(application, XTreamCodeType.LIVE) == ["FR | TF1 HD"]
    assert names(application, XTreamCodeType.VOD) == ["Big Film 2020", "Local Film 2019.mkv"]
    assert names(application, XTreamCodeType.SERIE) == ["My Serie"]
    serie = application.m_entry_provider.get_entries(XTreamCodeType.SERIE)[0]
    assert len(serie.get_all_episodes()) == 2

    category_names = {category["category_name"] for category_type in (XTreamCodeType.LIVE, XTreamCodeType.VOD, XTreamCodeType.SERIE)
                      for category in application.m_entry_provider.get_categories(category_type)}
    assert category_names == {"TNT", "Films", "My Serie"}


def test_refresh_action_reloads_every_media_provider(application, monkeypatch):
    calls = []
    for provider in application.m_media_providers.values():
        monkeypatch.setattr(provider, "force_refresh", lambda name=provider.get_name(): calls.append(name))

    reply = application.m_server.invoke_action("refresh", {"username": "alice", "password": "secret", "action": "refresh"})

    assert reply == {"refresh": "requested", "media_providers": ["local", "playlist"]}
    assert sorted(calls) == ["local", "playlist"]


def test_no_refresh_movie_unless_configured(application):
    application.publish_catalog()
    assert names(application, XTreamCodeType.VOD) == []


def test_refresh_movie_reloads_every_media_provider_and_follows_them(application, monkeypatch):
    application.m_config = dataclasses.replace(application.m_config, global_=dataclasses.replace(application.m_config.global_, refresh_category="Tools"))
    calls = []
    for provider in application.m_media_providers.values():
        monkeypatch.setattr(provider, "force_refresh", lambda name=provider.get_name(): calls.append(name))

    application.publish_catalog()
    assert names(application, XTreamCodeType.VOD) == ["Refresh"]
    [category] = application.m_entry_provider.get_categories(XTreamCodeType.VOD)
    assert category["category_name"] == "Tools"

    session = application.m_refresh_stream.m_starter.get()  # What opening the movie does
    assert sorted(calls) == ["local", "playlist"]
    assert not session.is_done()
    assert "local: in progress..." in session.text()


def test_dump(application, caplog):
    with caplog.at_level(logging.INFO):
        application.dump()

    assert "Local Film 2019.mkv" in caplog.text
    assert "FR | TF1 HD" in caplog.text


def test_start_stop(application):
    application.start()
    try:
        deadline = time.monotonic() + 10
        while application.m_server.m_http_server is None and time.monotonic() < deadline:
            time.sleep(0.01)

        assert application.m_server.is_running()
        assert "username=alice" in application.get_url()
        assert "secret" not in application.get_url()
    finally:
        application.stop()

    assert not any(provider.is_alive() for provider in application.m_media_providers.values())


def test_several_events_give_one_publication(application, monkeypatch):
    publications = []
    publish = application.publish_catalog
    monkeypatch.setattr(application, "publish_catalog", lambda: (publications.append(1), publish()))

    for provider in application.m_media_providers.values():
        provider.refresh()
        provider.refresh()
    application.m_event_loop.process_pending()

    assert publications == [1]


def test_alive_change_is_published(application):
    # Non regression: the alive check changed the stream of a channel but the server kept the old one
    playlist = application.m_media_providers["playlist"]
    playlist.refresh()
    application.m_event_loop.process_pending()
    assert names(application, XTreamCodeType.LIVE) == ["FR | TF1 HD"]

    for media in playlist.get_media_list():
        media.get_stream().is_available = lambda name=media.get_metadata().filename: "SD" in name
    assert application.m_groups["tnt"].check_alive() is True
    application.m_event_loop.process_pending()

    assert names(application, XTreamCodeType.LIVE) == ["FR | TF1 SD"]


def test_concurrent_refreshes_publish_a_consistent_catalog(application):
    application.m_event_loop.start()
    try:
        threads = [threading.Thread(target=provider.refresh) for provider in application.m_media_providers.values() for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        application.m_event_loop.stop()

    assert names(application, XTreamCodeType.LIVE) == ["FR | TF1 HD"]
    assert names(application, XTreamCodeType.VOD) == ["Big Film 2020", "Local Film 2019.mkv"]
    assert names(application, XTreamCodeType.SERIE) == ["My Serie"]


def test_the_guide_is_replaced_and_not_kept_twice(application):
    class Guide:
        def __init__(self, name):
            self.name = name
            self.channels = None

        def get_name(self):
            return self.name

        def take_xmltv_channel_list(self):
            channels, self.channels = self.channels, None
            return channels

    first, second = Guide("first"), Guide("second")
    application.m_xmltv_providers = {"first": first, "second": second}

    def publish(guide, *channel_ids):
        guide.channels = {channel_id: XMLTV_EPGChannel(channel_id) for channel_id in channel_ids}
        application._on_events([XmltvProviderRefreshed(guide)])
        return sorted(channel.get_channel_id() for channel in application.m_epg_provider.get_channels())

    assert publish(first, "a", "b") == ["a", "b"]
    assert publish(second, "c") == ["a", "b", "c"]
    assert publish(first, "a") == ["a", "c"]  # Non regression: a channel that left the guide stayed published
    application._on_events([XmltvProviderRefreshed(first)])  # Already taken
    assert application.m_epg_provider.get_channel("a") is not None


def test_nothing_starts_when_the_port_cannot_be_used(application):
    application.m_server.setup(bind_addr="256.0.0.1", bind_port=1)
    with pytest.raises(OSError):
        application.start()
    assert not application.m_event_loop.is_running()
    assert not any(provider.is_running() for provider in application.m_media_providers.values())


def test_a_download_finds_its_file_in_the_folder_providers(application, tmp_path):
    find = application._Application__find_local_file
    assert find("Local Film 2019.mkv") is None  # Not listed yet

    for provider in application.m_media_providers.values():
        provider.refresh()

    path = tmp_path / "media" / "Films" / "Local Film 2019.mkv"
    assert find("local film 2019.MKV").get_uri() == str(path)
    assert find("Other Film 2019.mkv") is None
    assert find("3.mkv") is None  # Of the playlist
    path.unlink()
    assert find("Local Film 2019.mkv") is None
