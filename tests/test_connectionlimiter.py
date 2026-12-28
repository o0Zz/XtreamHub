import threading
import time

import pytest

from xtreamhub.streams.limited import LimitedStream, StreamBusy, limit_stream
from xtreamhub.utils.connectionlimiter import ConnectionBusy, ConnectionLimiter

from .fakes import FakeStream


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make_limiter(max_connections=1, **kwargs):
    clock = Clock()
    kwargs.setdefault("viewer_grace_seconds", 30)
    kwargs.setdefault("viewer_wait_seconds", 0.05)
    return ConnectionLimiter(max_connections, clock=clock, **kwargs), clock


def test_background_uses_free_connections_only():
    limiter, _ = make_limiter(2)

    assert limiter.try_acquire_background()
    assert limiter.try_acquire_background()
    assert not limiter.try_acquire_background()

    limiter.release_background()
    assert limiter.try_acquire_background()
    assert limiter.get_usage() == (0, 2)


def test_viewer_blocks_background_until_the_grace_period_is_over():
    limiter, clock = make_limiter(1)

    limiter.acquire_viewer()
    assert not limiter.try_acquire_background()

    limiter.release_viewer()
    clock.now += 29
    assert not limiter.try_acquire_background()  # A HLS player comes back every few seconds

    clock.now += 2
    assert limiter.try_acquire_background()


def test_background_may_use_what_the_viewers_leave():
    limiter, _ = make_limiter(2)
    limiter.acquire_viewer()

    assert limiter.try_acquire_background()
    assert not limiter.try_acquire_background()


def test_viewer_is_never_refused():
    limiter, _ = make_limiter(1)
    assert limiter.try_acquire_background()

    start = time.monotonic()
    limiter.acquire_viewer()  # Waits a little for the background work, then goes on anyway

    assert 0.04 <= time.monotonic() - start < 2
    assert limiter.get_usage() == (1, 1)


def test_viewers_never_wait_for_each_other():
    limiter, _ = make_limiter(1, viewer_wait_seconds=5)

    start = time.monotonic()
    for _ in range(3):  # A player probes, seeks and plays in parallel
        limiter.acquire_viewer()

    assert time.monotonic() - start < 1
    assert limiter.get_usage() == (3, 0)


def test_viewer_gets_the_connection_as_soon_as_background_releases_it():
    limiter, _ = make_limiter(1, viewer_wait_seconds=10)
    limiter.try_acquire_background()
    threading.Timer(0.1, limiter.release_background).start()

    start = time.monotonic()
    limiter.acquire_viewer()

    assert time.monotonic() - start < 5
    assert limiter.get_usage() == (1, 0)


def test_background_waits_for_the_viewer_to_leave():
    limiter = ConnectionLimiter(1, viewer_grace_seconds=0)
    limiter.acquire_viewer()
    threading.Timer(0.1, limiter.release_viewer).start()

    assert limiter.try_acquire_background(timeout=10)


def test_background_wait_can_time_out_or_be_aborted():
    limiter = ConnectionLimiter(1)
    limiter.acquire_viewer()

    assert not limiter.try_acquire_background(timeout=0.05)
    assert not limiter.try_acquire_background(timeout=None, should_abort=lambda: True)
    with pytest.raises(ConnectionBusy), limiter.background(timeout=0):
        pass
    assert limiter.get_usage() == (1, 0)


def test_background_context_manager_releases_on_error():
    limiter, _ = make_limiter(1)

    with pytest.raises(RuntimeError), limiter.background():
        raise RuntimeError("boom")

    assert limiter.get_usage() == (0, 0)


def test_invalid_limit():
    with pytest.raises(ValueError):
        ConnectionLimiter(0)


# LimitedStream

class OpenableStream(FakeStream):
    def __init__(self, opens=True, **kwargs):
        FakeStream.__init__(self, **kwargs)
        self.opens = opens
        self.closed = 0
        self.clones = []

    def clone(self):
        self.clones.append(OpenableStream(self.opens, uri=self.uri, available=self.available))
        return self.clones[-1]

    def open(self, http_req_path, http_req_headers):
        if isinstance(self.opens, Exception):
            raise self.opens
        return self.opens

    def close(self):
        self.closed += 1


def test_limit_stream_without_limiter_returns_the_stream_itself():
    stream = FakeStream()

    assert limit_stream(stream, None) is stream
    assert isinstance(limit_stream(stream, make_limiter()[0]), LimitedStream)


def test_playback_holds_a_viewer_connection_from_open_to_close():
    limiter, _ = make_limiter(1)
    stream = LimitedStream(OpenableStream(), limiter)

    assert stream.open("/live/a/b/1.ts", {})
    assert limiter.get_usage() == (1, 0)

    stream.close()
    stream.close()  # The server may close twice
    assert limiter.get_usage() == (0, 0)


@pytest.mark.parametrize("opens", [False, OSError("refused")])
def test_failed_open_releases_the_connection(opens):
    limiter, _ = make_limiter(1)
    stream = LimitedStream(OpenableStream(opens), limiter)

    if isinstance(opens, Exception):
        with pytest.raises(OSError):
            stream.open("/live/a/b/1.ts", {})
    else:
        assert stream.open("/live/a/b/1.ts", {}) is False

    assert limiter.get_usage() == (0, 0)


def test_clone_shares_the_limiter_but_not_the_connection():
    limiter, _ = make_limiter(1)
    inner = OpenableStream()
    stream = LimitedStream(inner, limiter)

    first, second = stream.clone(), stream.clone()
    first.open("/a", {})
    second.open("/a", {})
    assert limiter.get_usage() == (2, 0)
    assert len(inner.clones) == 2

    first.close()
    assert limiter.get_usage() == (1, 0)


def test_forgotten_stream_releases_its_connection():
    limiter, _ = make_limiter(1)
    stream = LimitedStream(OpenableStream(), limiter)
    stream.open("/a", {})

    del stream

    assert limiter.get_usage() == (0, 0)


def test_alive_check_is_background_work():
    limiter, clock = make_limiter(1)
    inner = OpenableStream(available=True)
    stream = LimitedStream(inner, limiter, alive_check_wait_seconds=0)

    assert stream.is_available() is True
    assert limiter.get_usage() == (0, 0)

    limiter.acquire_viewer()
    with pytest.raises(StreamBusy):
        stream.is_available()
    assert inner.is_available_calls == 1  # The provider was not contacted while somebody watches


def test_everything_else_is_delegated():
    stream = LimitedStream(OpenableStream(uri="http://p/1"), make_limiter()[0])

    assert stream.get_uri() == "http://p/1"
