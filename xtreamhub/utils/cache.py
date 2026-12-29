import json
import logging
import os
import sqlite3
import threading
import time

_LOGGER = logging.getLogger(__name__)


class SqliteCache:
    """Key -> JSON value kept in a SQLite file, forgotten `expiration_seconds` after it was written. Thread safe."""

    def __init__(self, path: str, expiration_seconds: int, clock=time.time):
        self.m_expiration_seconds = expiration_seconds
        self.m_clock = clock
        self.m_lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

        _LOGGER.info(f"Opening the cache {path}")
        # One connection for every thread, used under the lock. isolation_level None: each write is committed at once
        self.m_connection = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        # Fast and safe on a SD card: no wait for the disk at each write, a power cut loses the last ones only
        self.m_connection.execute("PRAGMA journal_mode = WAL")
        self.m_connection.execute("PRAGMA synchronous = NORMAL")
        self.m_connection.execute("DROP TABLE IF EXISTS metadata")  # Written with pickle by the versions up to 1.2
        self.m_connection.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, timestamp INTEGER, value TEXT)")
        self.m_connection.execute("DELETE FROM cache WHERE timestamp <= ?", (self.__oldest(),))

    def __oldest(self) -> float:
        return self.m_clock() - self.m_expiration_seconds

    def __getitem__(self, key: str):
        with self.m_lock:
            row = self.m_connection.execute("SELECT value FROM cache WHERE key = ? AND timestamp > ?", (key, self.__oldest())).fetchone()
        if row is None:
            raise KeyError(key)
        return json.loads(row[0])

    def __setitem__(self, key: str, value) -> None:
        text = json.dumps(value, ensure_ascii=False)
        with self.m_lock:
            self.m_connection.execute("REPLACE INTO cache (key, timestamp, value) VALUES (?, ?, ?)", (key, int(self.m_clock()), text))

    def clear(self) -> None:
        with self.m_lock:
            self.m_connection.execute("DELETE FROM cache")

    def close(self) -> None:
        with self.m_lock:
            self.m_connection.close()
