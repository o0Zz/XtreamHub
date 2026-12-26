import os
import time

from xtreamhub.utils.sqlitedict import SqliteDict


class TestSQLiteDict:

    sqlitedict = None
    db_path = "test_sqlitedict.sqlite"

    def setup_class(cls):
        pass

    def teardown_class(cls):
        if cls.sqlitedict is not None:
            cls.sqlitedict.close()

        if os.path.exists(cls.db_path):
            os.remove(cls.db_path)

    def test_sqlitedict_init(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        assert TestSQLiteDict.sqlitedict is not None
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_clear(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key"] = "value"
        TestSQLiteDict.sqlitedict.clear()
        assert len(TestSQLiteDict.sqlitedict) == 0
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_set_get(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key"] = "value"
        assert TestSQLiteDict.sqlitedict["key"] == "value"
        assert "key" in TestSQLiteDict.sqlitedict
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_delete(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key"] = "value"
        del TestSQLiteDict.sqlitedict["key"]
        assert "key" not in TestSQLiteDict.sqlitedict
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_keys(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key1"] = "value1"
        TestSQLiteDict.sqlitedict["key2"] = "value2"
        keys = list(TestSQLiteDict.sqlitedict.keys())
        assert "key1" in keys
        assert "key2" in keys
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_values(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key1"] = "value1"
        TestSQLiteDict.sqlitedict["key2"] = "value2"
        values = list(TestSQLiteDict.sqlitedict.values())
        assert "value1" in values
        assert "value2" in values
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_items(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key1"] = "value1"
        TestSQLiteDict.sqlitedict["key2"] = "value2"
        items = list(TestSQLiteDict.sqlitedict.items())
        assert ("key1", "value1") in items
        assert ("key2", "value2") in items
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_has_key(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key"] = "value"
        assert "key" in TestSQLiteDict.sqlitedict
        assert "nonexistent" not in TestSQLiteDict.sqlitedict
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_autocommit(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        TestSQLiteDict.sqlitedict["key"] = "value"
        assert TestSQLiteDict.sqlitedict["key"] == "value"
        TestSQLiteDict.sqlitedict.commit()

        # Ensure the data is still there after comm
        sqlitedict2 = SqliteDict(self.db_path, flag='c', tablename="test_table", autocommit=True, cache_expiration_seconds=60)
        assert sqlitedict2["key"] == "value"

        sqlitedict2.close()
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_cache_expiration(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=1)
        TestSQLiteDict.sqlitedict["key"] = "value"

        # Wait for cache expiration
        time.sleep(2)

        assert "key" not in TestSQLiteDict.sqlitedict
        assert len(TestSQLiteDict.sqlitedict) == 0
        TestSQLiteDict.sqlitedict.close()

    def test_sqlitedict_cache_expiration_replacement(self):
        TestSQLiteDict.sqlitedict = SqliteDict(self.db_path, flag='n', tablename="test_table", autocommit=True, cache_expiration_seconds=1)
        TestSQLiteDict.sqlitedict["key"] = "value"

        # Wait for cache expiration
        time.sleep(2)

        # Replace the item
        TestSQLiteDict.sqlitedict["key"] = "new_value"

        assert TestSQLiteDict.sqlitedict["key"] == "new_value"
        TestSQLiteDict.sqlitedict.close()
