import logging
import threading

from ..filters import matches_all
from ..media import MediaType
from ..streams.limited import StreamBusy
from ..utils.stopwatch import Stopwatch
from ..utils.threadstoppable import ThreadStoppable
from .base import GroupBase

_LOGGER = logging.getLogger(__name__)


class Channel:
    """One published channel and the candidate streams found for it, best first."""

    def __init__(self, name, filters, order):
        self.name = name
        self.filters = filters
        self.order = order
        self.candidates = []
        self.best = None


class _AliveCheckThread(ThreadStoppable):
    def __init__(self, group, period_seconds):
        ThreadStoppable.__init__(self)
        self.m_group = group
        self.m_period_seconds = period_seconds

    def on_run(self):
        while True:
            self.sleep(self.m_period_seconds)  # Also woken up as soon as the group is refreshed
            if self.is_stop_requested():
                return

            try:
                self.m_group.check_alive(should_abort=self.is_stop_requested)
            except Exception:
                _LOGGER.exception(f"{self.m_group.get_name()}: Exception while checking streams")


class ChannelGroup(GroupBase):
    """A fixed list of channels. Each channel publishes one live stream chosen among the ones matching its filters.

    The first stream in the configured order is published. When verify_alive_seconds is set, a background thread
    tests the streams and switches a channel to its first working stream, then calls on_changed(group).

    Threading: refresh() runs on the application event loop and never touches the network. check_alive() runs
    on the group's own thread. Both only hold the lock to read or swap the channel state.
    """

    def __init__(self, media_providers, group_name, category_name, verify_alive_seconds, on_changed=None):
        GroupBase.__init__(self, group_name, category_name, media_providers)
        self.m_on_changed = on_changed
        self.m_channels = []
        self.m_lock = threading.Lock()
        self.m_thread = _AliveCheckThread(self, verify_alive_seconds) if verify_alive_seconds else None

    def has_alive_check(self) -> bool:
        return self.m_thread is not None

    def add_channel(self, name, filters, order) -> None:
        self.m_channels.append(Channel(name, filters, order))

    def start(self) -> None:
        if self.m_thread is not None:
            self.m_thread.start()

    def stop(self) -> None:
        if self.m_thread is not None:
            self.m_thread.stop()

    def refresh(self) -> None:
        watch = Stopwatch()
        live_media = [media for provider in self.m_media_providers for media in provider.get_media_list() if media.get_type() == MediaType.Live]

        selection = []
        for channel in self.m_channels:
            # No break on the first match: a media can feed several channels
            candidates = [media for media in live_media if matches_all(channel.filters, media)]
            if channel.order is not None:
                candidates = channel.order.order(candidates)
            selection.append(candidates)

        with self.m_lock:
            for channel, candidates in zip(self.m_channels, selection, strict=True):
                # Media objects are rebuilt by every provider refresh: the stream that was selected
                # (maybe by the alive check) is found again through its uri
                previous_uri = channel.best.get_uri() if channel.best is not None else None
                channel.candidates = candidates
                channel.best = next((media for media in candidates if media.get_uri() == previous_uri), candidates[0] if candidates else None)

        _LOGGER.info(f"{self.m_name}: {len(self.m_channels)} channels refreshed in {watch}")

        if self.m_thread is not None:
            self.m_thread.signal()

    def check_alive(self, should_abort=lambda: False) -> bool:
        """Test the candidate streams (network) and select the first working one of every channel.
        Returns True when at least one channel now publishes another stream."""
        with self.m_lock:
            snapshot = [(channel, channel.candidates) for channel in self.m_channels]

        watch = Stopwatch()
        changed = False
        for channel, candidates in snapshot:
            if should_abort():
                _LOGGER.warning(f"{self.m_name}: Alive check aborted !")
                break

            if len(candidates) < 2:
                continue  # Nothing to choose

            try:
                # No working stream: keep publishing the preferred one, it may come back
                best = next((media for media in candidates if self.__is_alive(media)), candidates[0])
            except StreamBusy:
                # Somebody is watching: testing now would take the connection of the viewer. Next period.
                _LOGGER.info(f"{self.m_name}: Provider connections are used by viewers, alive check postponed")
                break

            with self.m_lock:
                # The candidates were replaced by a refresh while we were testing: this result is obsolete
                if channel.candidates is candidates and channel.best is not best:
                    _LOGGER.info(f"{self.m_name}: '{channel.name}' now uses '{best.get_metadata().filename}'")
                    channel.best = best
                    changed = True

        _LOGGER.info(f"{self.m_name}: Streams checked in {watch} (Changed: {changed})")

        if changed and self.m_on_changed is not None:
            self.m_on_changed(self)

        return changed

    def __is_alive(self, media) -> bool:
        try:
            return bool(media.get_stream().is_available())
        except StreamBusy:
            raise
        except Exception as e:
            # A server that refuses the connection or times out is a dead stream, not a reason to stop checking.
            # Only the type is logged: the text of network errors holds the URL and its credentials.
            _LOGGER.debug(f"{self.m_name}: '{media.get_metadata().filename}' is not available ({type(e).__name__})")
            return False

    def get_media_list(self) -> list:
        with self.m_lock:
            selection = [(channel.name, channel.best) for channel in self.m_channels]

        for name, media in selection:
            if media is None:
                _LOGGER.warning(f"{self.m_name}: No media found for: {name}")

        return [media for _, media in selection if media is not None]

    def dump(self) -> None:
        with self.m_lock:
            snapshot = [(channel.name, channel.best, list(channel.candidates)) for channel in self.m_channels]

        for name, best, candidates in snapshot:
            _LOGGER.info(f"{name}:")
            for media in candidates:
                _LOGGER.info(f"    {'*' if media is best else ' '} {media.get_metadata().filename}")
