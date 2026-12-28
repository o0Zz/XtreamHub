from xtreamhub.providers.base import RefreshAttempt
from xtreamhub.streams.refreshprogress import RefreshProgress


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class FakeProvider:
    def __init__(self, name, media_count=0, attempt=None):
        self.name = name
        self.media_list = [object()] * media_count
        self.attempt = attempt

    def get_name(self):
        return self.name

    def get_media_list(self):
        return self.media_list

    def get_last_refresh_attempt(self):
        return self.attempt


def test_progress_of_each_provider_then_completed():
    clock = Clock()
    # The refresh "local" was doing when the request came does not count: it may have listed the folder before
    local = FakeProvider("local", media_count=3, attempt=RefreshAttempt(started=90.0, ended=101.0, ok=True))
    iptv = FakeProvider("iptv", media_count=5)
    progress = RefreshProgress([local, iptv], clock)

    clock.now = 104.0
    assert not progress.is_done()
    assert progress.text() == "Refreshing the library... 4 s\n\nlocal: in progress...\niptv: in progress..."

    local.attempt = RefreshAttempt(started=102.0, ended=103.0, ok=True)
    iptv.attempt = RefreshAttempt(started=100.0, ended=106.0, ok=False)
    clock.now = 107.0
    assert progress.is_done()
    assert progress.text() == "Refresh completed in 7 s, 1 failed\n\nlocal: done, 3 media\niptv: failed, previous media kept"

    # The duration shown no longer grows while the result stays on screen
    clock.now = 115.0
    assert progress.text().startswith("Refresh completed in 7 s")


def test_without_provider_the_refresh_is_done_at_once():
    progress = RefreshProgress([], Clock())

    assert progress.is_done()
    assert progress.text() == "Refresh completed in 0 s\n"
