import os

import pytest

from xtreamhub.providers.base import ProviderError
from xtreamhub.providers.filesystem import ProviderFilesystem


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "Films").mkdir()
    (tmp_path / "Films" / "Old Name 2019.mkv").write_bytes(b"")
    return tmp_path


def make_provider(folder, done):
    # Not started: no watcher, the tests drive refresh() like the periodic loop does
    return ProviderFilesystem("local", str(folder), [], None, 600, done.append)


def filenames(provider):
    return [media.get_metadata().filename for media in provider.get_media_list()]


def test_periodic_refresh_publishes_nothing_when_the_folder_did_not_change(folder):
    done = []
    provider = make_provider(folder, done)

    provider.refresh()
    assert filenames(provider) == ["Old Name 2019.mkv"]
    published = provider.get_media_list()

    provider.refresh()
    provider.refresh()

    assert len(done) == 1
    assert provider.get_media_list() is published


def test_periodic_refresh_sees_a_change_the_system_did_not_report(folder):
    # Non regression: a file renamed from outside the container stayed published under its old name
    done = []
    provider = make_provider(folder, done)
    provider.refresh()

    os.rename(folder / "Films" / "Old Name 2019.mkv", folder / "Films" / "New Name 2019.mkv")
    provider.refresh()

    assert filenames(provider) == ["New Name 2019.mkv"]
    assert len(done) == 2


def test_periodic_refresh_sees_a_file_replaced_under_the_same_name(folder):
    done = []
    provider = make_provider(folder, done)
    provider.refresh()

    os.utime(folder / "Films" / "Old Name 2019.mkv", (1_000_000_000, 1_000_000_000))
    provider.refresh()

    assert len(done) == 2
    assert provider.get_media_list()[0].get_metadata().added_timestamp == 1_000_000_000


def test_requested_refresh_reloads_an_unchanged_folder(folder):
    # A refresh asked by a player must search again the metadata that were not found
    done = []
    provider = make_provider(folder, done)
    provider.refresh()

    provider.force_refresh()
    provider.refresh()
    assert len(done) == 2

    provider.refresh()  # The request is consumed: back to "only when it changed"
    assert len(done) == 2


def test_failed_refresh_is_tried_again_on_the_next_period(folder):
    done = []
    provider = make_provider(folder, done)
    provider.m_onrefresh_done_cb = None

    def failing_reload():
        raise ProviderError("disk error")

    reload = provider._reload
    provider._reload = failing_reload
    with pytest.raises(ProviderError):
        provider.refresh()

    provider._reload = reload
    provider.refresh()
    assert filenames(provider) == ["Old Name 2019.mkv"]


def test_missing_folder_fails_the_refresh(tmp_path):
    provider = make_provider(tmp_path / "missing", [])
    with pytest.raises(ProviderError):
        provider.refresh()


def test_watcher_reloads_on_a_rename_as_on_a_creation_or_a_deletion(folder):
    # Non regression: renames and moves inside the folder were ignored, the old name stayed published
    from watchdog.events import FileCreatedEvent, FileDeletedEvent, FileMovedEvent

    from xtreamhub.providers.filesystem import _RefreshOnChange

    provider = make_provider(folder, [])
    handler = _RefreshOnChange(provider)

    for event in (FileCreatedEvent("a.mkv"), FileDeletedEvent("a.mkv"), FileMovedEvent("a.mkv", "b.mkv")):
        provider.m_reload_requested.clear()
        handler.dispatch(event)
        assert provider.m_reload_requested.is_set(), event


def test_only_video_files_are_published(folder):
    for name in ("film.srt", "film.nfo", "poster.jpg", "film.mkv.part", "Other.WEBM"):
        (folder / "Films" / name).write_bytes(b"")
    done = []
    provider = make_provider(folder, done)
    provider.refresh()
    assert filenames(provider) == ["Old Name 2019.mkv", "Other.WEBM"]

    (folder / "Films" / "new.srt").write_bytes(b"")
    provider.refresh()
    assert len(done) == 1  # Nothing to publish


def test_watcher_ignores_what_is_not_a_video(folder):
    from watchdog.events import DirDeletedEvent, FileCreatedEvent, FileMovedEvent

    from xtreamhub.providers.filesystem import _RefreshOnChange

    provider = make_provider(folder, [])
    handler = _RefreshOnChange(provider)
    for event, expected in ((FileCreatedEvent("a.srt"), False), (FileMovedEvent("a.part", "a.mkv"), True), (DirDeletedEvent("Films"), True)):
        provider.m_reload_requested.clear()
        handler.dispatch(event)
        assert provider.m_reload_requested.is_set() is expected, event
