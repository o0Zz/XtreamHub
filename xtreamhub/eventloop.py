"""Serializes every change of the published state on one thread.

Providers and groups work (network, disk) on their own threads and only post an event here when they are done.
The handler therefore never runs concurrently with itself: no lock is needed around the state it owns.
"""
import logging
import queue

from .utils.threadstoppable import ThreadStoppable

_LOGGER = logging.getLogger(__name__)

_STOP = object()


class EventLoop(ThreadStoppable):
    def __init__(self, on_events):
        """on_events(events): called with every event posted since the last call, oldest first."""
        ThreadStoppable.__init__(self)
        self.m_on_events = on_events
        self.m_queue = queue.Queue()

    def post(self, event) -> None:
        """Thread safe, never blocks."""
        self.m_queue.put(event)

    def process_pending(self) -> int:
        """Handle the events already posted on the calling thread (tests, -dump). Returns their count."""
        return self.__handle(self.__drain())

    def on_run(self):
        while True:
            events = [self.m_queue.get()]
            # Take everything already waiting: ten providers done at the same time give one catalog publication
            events.extend(self.__drain())

            stop = any(event is _STOP for event in events)
            self.__handle([event for event in events if event is not _STOP])
            if stop:
                return

    def stop(self):
        self.m_queue.put(_STOP)
        ThreadStoppable.stop(self)

    def __drain(self) -> list:
        events = []
        while True:
            try:
                events.append(self.m_queue.get_nowait())
            except queue.Empty:
                return events

    def __handle(self, events) -> int:
        if events:
            try:
                self.m_on_events(events)
            except Exception:
                # The loop must survive a failing handler: the next event gets its chance
                _LOGGER.exception(f"Exception while handling {len(events)} event(s)")
        return len(events)
