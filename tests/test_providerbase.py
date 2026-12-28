import threading
import time

import pytest

from xtreamhub.filters import FilterName
from xtreamhub.media import MediaMetadata, MediaType
from xtreamhub.providers.base import ProviderBase, ProviderError, RefreshAborted

from .fakes import make_media


class ScriptedProvider(ProviderBase):
    """Each refresh plays the next step of `script`: a list of media, or an exception to raise."""

    def __init__(self, script, filters=(), resolver=None, on_done=None, period=None):
        ProviderBase.__init__(self, "scripted", filters, resolver, period, on_done)
        self.script = list(script)
        self.reloads = 0

    def _reload(self):
        self.reloads += 1
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, Exception):
            raise step
        return step() if callable(step) else step

    def _lookup_metadata(self, media):
        return MediaMetadata(cover_url="http://provider/" + media.get_metadata().filename)


class RecordingResolver:
    def __init__(self):
        self.resolved = []

    def resolve(self, media, provider_lookup=None, provider_name=None):
        self.resolved.append(media.get_metadata().filename)
        return provider_lookup(media)


def filenames(provider):
    return [media.get_metadata().filename for media in provider.get_media_list()]


def test_refresh_filters_enriches_and_notifies():
    done = []
    resolver = RecordingResolver()
    provider = ScriptedProvider([[make_media("a.mkv"), make_media("b.avi"), make_media("TF1.mkv", MediaType.Live)]],
                                filters=[FilterName([r"\.mkv$"], None)], resolver=resolver, on_done=done.append)

    provider.refresh()

    assert filenames(provider) == ["a.mkv", "TF1.mkv"]
    assert resolver.resolved == ["a.mkv"]  # Filtered out media and live channels are not searched
    assert provider.get_media_list()[0].get_metadata().cover_url == "http://provider/a.mkv"
    assert done == [provider]


def test_failed_refresh_keeps_previous_media():
    done = []
    provider = ScriptedProvider([[make_media("a.mkv")], ProviderError("server down")], on_done=done.append)
    provider.refresh()

    with pytest.raises(ProviderError):
        provider.refresh()

    assert filenames(provider) == ["a.mkv"]
    assert done == [provider]  # Nothing new: nobody is notified


def test_published_list_is_never_modified():
    provider = ScriptedProvider([[make_media("a.mkv")], [make_media("b.mkv")]])
    provider.refresh()
    first = provider.get_media_list()

    provider.refresh()

    assert [media.get_metadata().filename for media in first] == ["a.mkv"]
    assert filenames(provider) == ["b.mkv"]


def test_thread_survives_failures_and_refreshes_on_demand():
    refreshed = threading.Semaphore(0)
    provider = ScriptedProvider([RuntimeError("bug"), ProviderError("down"), [make_media("a.mkv")]], on_done=lambda provider: refreshed.release())

    provider.start()
    try:
        for _ in range(50):
            provider.force_refresh()
            if refreshed.acquire(timeout=0.2):
                break
        assert filenames(provider) == ["a.mkv"]
        assert provider.reloads >= 3
    finally:
        provider.stop()

    assert not provider.is_alive()


def test_every_refresh_of_the_thread_is_recorded_successful_or_not():
    provider = ScriptedProvider([ProviderError("down"), [make_media("a.mkv")]])
    assert provider.get_last_refresh_attempt() is None

    provider.start()
    try:
        deadline = time.monotonic() + 10
        while provider.get_last_refresh_attempt() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        failed = provider.get_last_refresh_attempt()
        assert failed.ok is False and failed.started <= failed.ended

        provider.force_refresh()
        while provider.get_last_refresh_attempt() is failed and time.monotonic() < deadline:
            time.sleep(0.01)
        succeeded = provider.get_last_refresh_attempt()
        assert succeeded.ok is True and succeeded.started >= failed.ended
    finally:
        provider.stop()


@pytest.mark.parametrize("period, ok, expected", [
    (86400, True, 86400),
    (86400, False, 300),   # Not a day without media because the source was down for a minute
    (60, False, 60),
    (None, True, None),
    (None, False, 300),
])
def test_failed_refresh_is_tried_again_soon(monkeypatch, period, ok, expected):
    provider = ScriptedProvider([[] if ok else ProviderError("down")], period=period)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        provider.m_is_running = False

    monkeypatch.setattr(provider, "sleep", sleep)
    provider.m_is_running = True
    provider.on_run()
    assert waits == [expected]


def test_stop_aborts_a_refresh_in_progress():
    provider = ScriptedProvider([None])
    started, release = threading.Event(), threading.Event()

    def slow_reload():
        started.set()
        release.wait(10)
        provider._check_not_stopped()
        return [make_media("a.mkv")]

    provider.script = [slow_reload]
    provider.start()
    assert started.wait(10)
    stopper = threading.Thread(target=provider.stop)
    stopper.start()
    while not provider.is_stop_requested():
        pass
    release.set()
    stopper.join(10)

    assert not provider.is_alive()
    assert filenames(provider) == []


def test_check_not_stopped():
    provider = ScriptedProvider([[]])
    provider._check_not_stopped()
    provider.stop()
    with pytest.raises(RefreshAborted):
        provider._check_not_stopped()
