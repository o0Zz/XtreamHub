"""Edits config.yaml for the web administration. The file stays the only source of truth, comments included."""
import datetime
import hashlib
import importlib.util
import io
import os
import shutil
import threading

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from ..config import AppConfig, ConfigError, load_config
from ..utils.redact import redact_url

# What the administration shows instead of a secret. Sent back as is, it means "unchanged".
SECRET = "********"
_SECRET_KEYS = frozenset(["password", "api_key"])

# section -> (path of the list in the file, key naming an item, keys that can be edited)
LISTS = {
    "users": (("server", "credentials"), "username",
              frozenset(["username", "password", "max_connections", "enable", "expiration_date", "groups"])),
    "media_providers": (("media_providers",), "name",
                        frozenset(["name", "type", "uri", "username", "password", "method", "refresh_period_seconds", "max_connection_count",
                                   "filter_name", "api_key", "query", "download", "pages"])),
    "xmltv_providers": (("xmltv_providers",), "name",
                        frozenset(["name", "type", "uri", "username", "password", "refresh_period_seconds", "override_timezone_seconds"])),
    "groups": (("groups",), "name",
               frozenset(["name", "mode", "enable", "category_name", "media_providers", "filter_name", "filter_genre", "filter_year",
                          "filter_category", "filter_type", "order", "verify_alive_seconds", "list"])),
}

# Paths, ports and logger are only edited by hand: a mistake there locks the administrator out
SETTINGS = {
    "global": frozenset(["metadata_source", "timezone_seconds", "cache_expiration_seconds", "cache_miss_expiration_seconds", "refresh_category"]),
    "tmdb": frozenset(["api_key", "language", "thumb_size", "backdrop_size"]),
    "torrent": frozenset(["type", "uri", "username", "password", "max_downloads_per_hour", "max_downloads_per_day"]),
}


# Sections of older files that are edited under the name they have
_FORMER_NAMES = {"server": "http_proxy_server"}


class ConfigConflict(Exception):
    """The file changed since the administrator loaded the page."""


def _mask(key: str, value):
    if value is None:
        return None
    if key in _SECRET_KEYS:
        return SECRET
    if key == "uri" and isinstance(value, str):
        return redact_url(value)
    return value


def _to_json(key: str, value):
    """Plain JSON value, without any secret."""
    value = _mask(key, value)
    if isinstance(value, dict):
        return {str(name): _to_json(str(name), item) for name, item in value.items()}
    if isinstance(value, list):
        return [_to_json("", item) for item in value]
    if isinstance(value, datetime.date):
        return value.isoformat()
    return value


def _to_yaml(value):
    """Strings are always quoted: "no", "12" or "2027-06-30" stay strings for every YAML parser."""
    if isinstance(value, str):
        return DoubleQuotedScalarString(value)
    if isinstance(value, dict):
        return {key: _to_yaml(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_to_yaml(item) for item in value]
    return value


def _merge(target: dict, changes: dict, path: str) -> None:
    """Apply `changes` to `target` in place, touching only what differs: this is what keeps the comments.

    None empties a key, which is not removed (its comments would go with it). A key that is not in `changes` is kept.
    """
    for key, value in changes.items():
        current = target.get(key)
        if value == _to_json(key, current) and isinstance(value, bool) == isinstance(current, bool):  # True == 1
            continue  # Unchanged, or a secret sent back as it was shown
        if key in _SECRET_KEYS and value == SECRET:
            raise ConfigError(f"{path}.{key}: missing")
        if key == "uri" and isinstance(value, str) and "***" in value:
            raise ConfigError(f"{path}.uri: enter the complete address, credentials included")
        if isinstance(value, dict) and isinstance(current, dict) and key != "query":
            _merge(current, value, f"{path}.{key}")
        else:
            target[key] = _to_yaml(value)


def _check_keys(changes, allowed, path: str) -> None:
    if not isinstance(changes, dict):
        raise ConfigError(f"{path}: expected a mapping")
    unknown = sorted(str(key) for key in set(changes) - allowed)
    if unknown:
        raise ConfigError(f"{path}: {', '.join(unknown)} cannot be edited here")


def _items_of(data: dict, section: str) -> list:
    path, _key, _allowed = LISTS[section]
    for name in path[:-1]:
        data = data[name] if data.get(name) is not None else data[_FORMER_NAMES[name]]
    if data.get(path[-1]) is None:
        data[path[-1]] = []
    items = data[path[-1]]
    if isinstance(items, CommentedSeq):
        # [ { username: ... }, ... ] on one line is unreadable once the items have rights
        for node in (items, *items):
            node.fa.set_block_style()
    return items


def _find(items: list, key: str, name: str):
    return next((item for item in items if str(item.get(key)) == name), None)


def _save_item(data: dict, section: str, original: str | None, item: dict) -> None:
    _path, key, _allowed = LISTS[section]
    items = _items_of(data, section)
    label = f"{section}[{item.get(key) or original}]"
    if original is None:
        target = {}
        _merge(target, {name: value for name, value in item.items() if value is not None}, label)
        items.append(target)
        return
    target = _find(items, key, original)
    if target is None:
        raise ConfigError(f"{section}: {original!r} does not exist anymore")
    _merge(target, item, label)

    # Followed by what refers to it
    renamed = item.get(key)
    if renamed and renamed != original and section in ("groups", "media_providers"):
        owners, field = (_items_of(data, "users"), "groups") if section == "groups" else (_items_of(data, "groups"), "media_providers")
        for owner in owners:
            names = owner.get(field)
            if isinstance(names, list):
                for index, name in enumerate(names):
                    if name == original:
                        names[index] = _to_yaml(renamed)


def _delete_item(data: dict, section: str, name: str) -> None:
    _path, key, _allowed = LISTS[section]
    items = _items_of(data, section)
    target = _find(items, key, name)
    if target is None:
        raise ConfigError(f"{section}: {name!r} does not exist anymore")
    items.remove(target)


def _rename_key(data: dict, former: str, name: str) -> bool:
    """`former` becomes `name`, at the same place, with its comments. False when there is nothing to rename."""
    if data.get(former) is None or data.get(name) is not None:
        return False
    data.pop(name, None)
    if isinstance(data, CommentedMap):
        data.insert(list(data).index(former), name, data[former])
        if former in data.ca.items:
            data.ca.items[name] = data.ca.items.pop(former)
    else:
        data[name] = data[former]
    del data[former]
    return True


def _rename_former_settings(data: dict) -> None:
    _rename_key(data["global"], "movie_parser", "metadata_source")
    if _rename_key(data, "qbittorrent", "torrent"):
        if isinstance(data["torrent"], CommentedMap):
            data["torrent"].insert(0, "type", _to_yaml("qbittorrent"))
        else:
            data["torrent"]["type"] = "qbittorrent"


def _save_settings(data: dict, settings: dict) -> None:
    _rename_former_settings(data)
    for name, changes in settings.items():
        if changes is None:
            if data.get(name) is not None:
                data[name] = None
            continue
        if data.get(name) is None:
            data[name] = {}
            changes = {key: value for key, value in changes.items() if value is not None}
        _merge(data[name], changes, name)


class ConfigFile:
    def __init__(self, path: str):
        self.m_path = path
        self.m_lock = threading.Lock()

    def __read(self) -> tuple[str, str]:
        with open(self.m_path, "rb") as stream:
            content = stream.read()
        return content.decode("utf-8"), hashlib.sha256(content).hexdigest()

    def get_stamp(self) -> tuple:
        """Changes when the file changes. Cheap: does not read it."""
        stat = os.stat(self.m_path)
        return stat.st_mtime_ns, stat.st_size

    def load(self) -> AppConfig:
        return load_config(self.m_path)

    def read(self) -> dict:
        """What the administration can edit, without the secrets. `version` is to be given back when saving."""
        text, version = self.__read()
        data = yaml.safe_load(text)
        _rename_former_settings(data)
        answer = {"version": version}
        for section, (_path, _key, allowed) in LISTS.items():
            answer[section] = [{key: _to_json(key, value) for key, value in item.items() if key in allowed} for item in _items_of(data, section)]
        for section, allowed in SETTINGS.items():
            answer[section] = {key: _to_json(key, value) for key, value in (data.get(section) or {}).items() if key in allowed}
        return answer

    def save_item(self, version: str, section: str, original: str | None, item: dict) -> AppConfig:
        """Create (original: None) or change an item. Only the keys of `item` are changed."""
        self.__check_section(section)
        self.__check_version(version)
        _check_keys(item, LISTS[section][2], section)
        return self.__edit(version, lambda data: _save_item(data, section, original, item))

    def delete_item(self, version: str, section: str, name: str) -> AppConfig:
        self.__check_section(section)
        self.__check_version(version)
        return self.__edit(version, lambda data: _delete_item(data, section, name))

    def save_settings(self, version: str, settings: dict) -> AppConfig:
        self.__check_version(version)
        _check_keys(settings, frozenset(SETTINGS), "settings")
        for name, changes in settings.items():
            if changes is not None:
                _check_keys(changes, SETTINGS[name], name)
        return self.__edit(version, lambda data: _save_settings(data, settings))

    @staticmethod
    def __check_version(version) -> None:
        if not isinstance(version, str):
            raise ConfigConflict()

    def save_admin(self, username: str, new_username: str, password_hash: str) -> AppConfig:
        """Change the login of a web administrator."""
        def change(data):
            user = _find(data["admin"]["users"], "username", username)
            if user is None:
                raise ConfigError(f"admin.users: {username!r} does not exist anymore")
            if new_username != username:
                user["username"] = _to_yaml(new_username)
            user["password_hash"] = _to_yaml(password_hash)
        return self.__edit(None, change)

    @staticmethod
    def __check_section(section) -> None:
        if section not in LISTS:
            raise ConfigError(f"unknown section {section!r}")

    def __edit(self, version: str | None, change) -> AppConfig:
        """Apply change(data) to the file. version: None when the change does not depend on what the page showed. Raises ConfigError, the file being untouched, when the result is not valid."""
        with self.m_lock:
            text, current_version = self.__read()
            if version is not None and version != current_version:
                raise ConfigConflict()

            editor = YAML()
            editor.preserve_quotes = True
            editor.width = 10000  # Never fold a long line
            editor.indent(mapping=2, sequence=4, offset=2)
            try:
                document = editor.load(text)
                expected = yaml.safe_load(text)
            except (YAMLError, yaml.YAMLError) as e:
                raise ConfigError(f"the configuration file is not valid YAML ({type(e).__name__})") from None
            change(document)
            change(expected)

            buffer = io.StringIO()
            editor.dump(document, buffer)
            # The application reads the file with another parser than the one that wrote it: both must agree
            if yaml.safe_load(buffer.getvalue()) != expected:
                raise ConfigError("this change cannot be written safely, edit the configuration file by hand")
            return self.__replace(buffer.getvalue())

    def __replace(self, text: str) -> AppConfig:
        temporary = self.m_path + ".tmp"
        stat = os.stat(self.m_path)
        try:
            # It holds passwords: never readable by more users than the file it replaces
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            config = load_config(temporary)
            if config.global_.metadata_source == "imdb" and importlib.util.find_spec("imdb") is None:
                raise ConfigError("global.metadata_source: 'imdb' is not installed here")
            os.chmod(temporary, stat.st_mode & 0o777)
            if hasattr(os, "chown"):
                os.chown(temporary, stat.st_uid, stat.st_gid)
            shutil.copy2(self.m_path, self.m_path + ".bak")
            os.replace(temporary, self.m_path)
            return config
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
