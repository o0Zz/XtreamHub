import logging
import threading
from abc import abstractmethod

_LOGGER = logging.getLogger(__name__)

class ThreadStoppable(threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)
        self.m_thread_name = type(self).__name__
        self.m_signal_event = threading.Event()
        self.m_lock = threading.RLock()
        self.m_is_running = False
        self.m_stop_requested = False

    @abstractmethod
    def on_run(self):
        raise NotImplementedError("Must be implemented by Subclasses !")

    def run(self):
        self.on_run()

        with self.m_lock:
            self.m_is_running = False

    def sleep(self, aTimeSeconds = None):
        self.m_signal_event.wait(aTimeSeconds)
        self.m_signal_event.clear()

    def start(self):
        _LOGGER.info(f"Starting {self.m_thread_name} ...")

        with self.m_lock:
            self.m_is_running = True

        return threading.Thread.start(self)

    def signal(self):
        self.m_signal_event.set()

    def stop(self):
        _LOGGER.info(f"Stopping {self.m_thread_name} ...")

        with self.m_lock:
            was_started = self.m_is_running or self.is_alive()
            self.m_is_running = False
            self.m_stop_requested = True
            self.m_signal_event.set()

        if was_started:
            self.join()

        _LOGGER.info(f"{self.m_thread_name} stopped !")

    def is_running(self):
        with self.m_lock:
            return self.m_is_running

    def is_stop_requested(self):
        """True once stop() has been called. Unlike is_running() it is False before start(),
        so work can also be run synchronously (tests, -dump) without being aborted."""
        with self.m_lock:
            return self.m_stop_requested
