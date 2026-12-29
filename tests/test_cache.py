import sqlite3
import threading

import pytest

from xtreamhub.utils.cache import SqliteCache


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def test_value_is_kept_and_replaced(tmp_path):
    path = str(tmp_path / "folder" / "cache.sqlite")  # The folder is created
    cache = SqliteCache(path, 60)
    cache["Amélie"] = {"genres": ["comedy"], "rate": 8.3, "cover": None}
    assert cache["Amélie"] == {"genres": ["comedy"], "rate": 8.3, "cover": None}
    cache["Amélie"] = "new"
    cache.close()

    cache = SqliteCache(path, 60)
    assert cache["Amélie"] == "new"
    with pytest.raises(KeyError):
        cache["unknown"]
    cache.close()


def test_clear_forgets_everything_and_the_cache_still_works(tmp_path):
    cache = SqliteCache(str(tmp_path / "cache.sqlite"), 60)
    cache["a"] = 1
    cache.clear()
    with pytest.raises(KeyError):
        cache["a"]
    cache["a"] = 2
    assert cache["a"] == 2
    cache.close()


def test_value_expires_after_its_last_write(tmp_path):
    clock = Clock()
    cache = SqliteCache(str(tmp_path / "cache.sqlite"), 60, clock)
    cache["old"] = 1
    cache["renewed"] = 1
    clock.now += 50
    cache["renewed"] = 2
    clock.now += 20
    with pytest.raises(KeyError):
        cache["old"]
    assert cache["renewed"] == 2
    cache.close()


def test_expired_values_leave_the_file_at_the_next_start(tmp_path):
    clock = Clock()
    path = str(tmp_path / "cache.sqlite")
    cache = SqliteCache(path, 60, clock)
    cache["old"] = 1
    cache.close()
    clock.now += 100
    SqliteCache(path, 60, clock).close()

    connection = sqlite3.connect(path)
    assert connection.execute("SELECT COUNT(*) FROM cache").fetchone() == (0,)
    connection.close()


def test_table_of_the_previous_versions_is_never_read(tmp_path):
    path = str(tmp_path / "cache.sqlite")
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE metadata (id INTEGER PRIMARY KEY, timestamp INTEGER, key TEXT UNIQUE, value BLOB)")
    connection.execute("INSERT INTO metadata (timestamp, key, value) VALUES (9999999999, 'Dune', x'80')")
    connection.commit()
    connection.close()

    cache = SqliteCache(path, 60)
    with pytest.raises(KeyError):
        cache["Dune"]
    cache.close()


def test_used_by_several_threads(tmp_path):
    cache = SqliteCache(str(tmp_path / "cache.sqlite"), 60)
    errors = []

    def work(name):
        try:
            for index in range(50):
                cache[f"{name}-{index}"] = index
                assert cache[f"{name}-{index}"] == index
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=work, args=(name,)) for name in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    cache.close()
