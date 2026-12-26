"""Shares the few connections an IPTV provider allows between the viewers and the background work.

Most providers allow one connection at a time. Two kinds of work use them:
- viewers: a stream somebody is watching
- background: catalog refresh, stream alive checks

A viewer is never refused and never waits for long: this module must not be able to break playback.
Background work waits until no viewer needs the connection.
"""
import contextlib
import threading
import time

# Seconds a connection stays reserved for the viewers after the last one closed. A HLS player opens a short
# connection every few seconds: without this the background work would slip in between two of them.
VIEWER_GRACE_SECONDS = 30.0

# Seconds a viewer waits for a background connection to end before going on anyway
VIEWER_WAIT_SECONDS = 3.0


class ConnectionBusy(Exception):
    """No connection became available for background work in the given time."""


class ConnectionLimiter:
    def __init__(self, max_connections: int, viewer_grace_seconds: float = VIEWER_GRACE_SECONDS, viewer_wait_seconds: float = VIEWER_WAIT_SECONDS, clock=time.monotonic):
        if max_connections < 1:
            raise ValueError("max_connections must be at least 1")

        self.m_max_connections = max_connections
        self.m_viewer_grace_seconds = viewer_grace_seconds
        self.m_viewer_wait_seconds = viewer_wait_seconds
        self.m_clock = clock
        self.m_condition = threading.Condition()
        self.m_viewers = 0
        self.m_background = 0
        self.m_last_viewer_activity = None

    def acquire_viewer(self) -> None:
        """Always succeeds. Waits a few seconds at most, for the background work to free a connection."""
        with self.m_condition:
            self.m_viewers += 1  # Counted at once: no new background work starts from now on
            self.m_last_viewer_activity = self.m_clock()
            # Only the background work is waited for. Several viewer connections at once are normal (a player
            # probes, seeks and plays in parallel): they never wait for each other.
            self.m_condition.wait_for(lambda: self.m_background <= max(0, self.m_max_connections - self.m_viewers), timeout=self.m_viewer_wait_seconds)

    def release_viewer(self) -> None:
        with self.m_condition:
            self.m_viewers = max(0, self.m_viewers - 1)
            self.m_last_viewer_activity = self.m_clock()
            self.m_condition.notify_all()

    def __free_for_background(self) -> int:
        viewers = self.m_viewers
        if viewers == 0 and self.m_last_viewer_activity is not None and self.m_clock() - self.m_last_viewer_activity < self.m_viewer_grace_seconds:
            viewers = 1  # A viewer just left: it is probably coming back (HLS)
        return self.m_max_connections - viewers - self.m_background

    def try_acquire_background(self, timeout: float | None = 0, should_abort=None) -> bool:
        """Take a connection for background work when the viewers leave one.

        timeout: seconds to wait (0: do not wait, None: wait as long as needed).
        should_abort: optional callable checked while waiting, a True answer gives up.
        """
        deadline = None if timeout is None else self.m_clock() + timeout
        with self.m_condition:
            while self.__free_for_background() <= 0:
                if should_abort is not None and should_abort():
                    return False
                remaining = None if deadline is None else deadline - self.m_clock()
                if remaining is not None and remaining <= 0:
                    return False
                # Woken up by a release. The short tick is for what nobody notifies: end of the grace period, abort
                self.m_condition.wait(0.5 if remaining is None else min(0.5, remaining))

            self.m_background += 1
            return True

    def release_background(self) -> None:
        with self.m_condition:
            self.m_background = max(0, self.m_background - 1)
            self.m_condition.notify_all()

    @contextlib.contextmanager
    def background(self, timeout: float | None = 0, should_abort=None):
        """with limiter.background(...): raises ConnectionBusy when no connection could be taken."""
        if not self.try_acquire_background(timeout, should_abort):
            raise ConnectionBusy()
        try:
            yield
        finally:
            self.release_background()

    def get_usage(self) -> tuple[int, int]:
        """(viewers, background) connections in use."""
        with self.m_condition:
            return self.m_viewers, self.m_background
