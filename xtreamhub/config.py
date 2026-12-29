"""Typed, validated view of the YAML configuration.

Everything the application reads from the configuration file goes through `load_config`, so a typo or a
missing key is reported once at startup with its path (`groups[2].order.by`) instead of a KeyError later.
"""
import datetime
import ipaddress
import re
from dataclasses import dataclass, field

import yaml

from .utils.passwordhash import is_password_hash

MEDIA_PROVIDER_TYPES = ("m3u", "filesystem", "xtreamcode", "c411")
XMLTV_PROVIDER_TYPES = ("xtreamcode",)
XTREAMCODE_METHODS = ("m3u", "api")
METADATA_SOURCES = ("imdb", "tmdb")
TORRENT_TYPES = ("qbittorrent",)
GROUP_MODES = ("channels", "movies")
ORDER_BY = ("name", "rate", "year")
ORDER_TYPES = ("asc", "desc", "custom")
FILTER_KEYS = ("filter_name", "filter_genre", "filter_year", "filter_category", "filter_type")
MEDIA_TYPE_NAMES = ("live", "movie", "serie")

DEFAULT_CACHE_EXPIRATION_SECONDS = 30 * 24 * 3600
DEFAULT_CACHE_MISS_EXPIRATION_SECONDS = 24 * 3600
# A folder is refreshed when the system reports a change in it. Some changes are never reported (network
# share, change made outside a container): the folder is also listed again at this period.
DEFAULT_FILESYSTEM_REFRESH_PERIOD_SECONDS = 600
DEFAULT_C411_URI = "https://c411.org"
MAX_C411_PAGES = 20  # One request each, at every refresh
DEFAULT_C411_REFRESH_PERIOD_SECONDS = 3600


class ConfigError(Exception):
    pass


# Model

@dataclass(frozen=True)
class FilterConfig:
    include: tuple = ()
    exclude: tuple = ()


@dataclass(frozen=True)
class OrderConfig:
    by: str
    type: str = "asc"
    custom: tuple = ()


@dataclass(frozen=True)
class GlobalConfig:
    cache_db: str
    cache_expiration_seconds: int = DEFAULT_CACHE_EXPIRATION_SECONDS
    cache_miss_expiration_seconds: int = DEFAULT_CACHE_MISS_EXPIRATION_SECONDS
    metadata_source: str | None = None
    timezone_seconds: int = 0
    age_countries: tuple[str, ...] = ()   # Countries whose age rating is shown after the titles, best first. Empty: not shown
    refresh_category: str | None = None   # Category of the "Refresh" movie, None: not published
    ffmpeg: str = "ffmpeg"                # Program generating the live videos (Refresh movie)
    font_file: str | None = None          # Font of the live videos, None: a DejaVu / Arial font found on the system

    @property
    def timezone(self) -> datetime.timezone:
        return make_timezone(self.timezone_seconds)


@dataclass(frozen=True)
class TmdbConfig:
    api_key: str
    language: str = "en-US"
    thumb_size: str = "w500"
    backdrop_size: str = "w1280"


@dataclass(frozen=True)
class HttpClientConfig:
    verify_https: bool = True
    proxies: dict | None = None
    chunk_size: int = 8192


@dataclass(frozen=True)
class CredentialConfig:
    username: str
    password: str
    max_connections: int = 5
    enable: bool = True
    expiration_date: datetime.date | None = None  # Last day the account works, in the timezone of the global section
    groups: tuple[str, ...] | None = None         # Groups this user sees, None: all of them


@dataclass(frozen=True)
class ServerConfig:
    credentials: tuple[CredentialConfig, ...]
    bind_addr: str = "0.0.0.0"
    bind_port: int = 8081
    external_url: str | None = None
    allow_all_origin: bool = True
    max_concurrent_connections: int = 200
    request_timeout_seconds: int = 30
    max_auth_failures: int = 10
    auth_lockout_seconds: int = 300
    trusted_proxies: tuple = ()


@dataclass(frozen=True)
class MediaProviderConfig:
    name: str
    type: str
    uri: str
    refresh_period_seconds: int | None = None
    username: str | None = None
    password: str | None = None
    method: str = "api"
    filter_name: FilterConfig | None = None
    max_connection_count: int = 0
    api_key: str | None = None                  # c411
    query: dict = field(default_factory=dict)   # c411: parameters of GET /api/torrents
    download: bool = False                      # c411: playing a media sends its torrent to the torrent client
    pages: int = 1                              # c411: pages of the listing to read, one request each


@dataclass(frozen=True)
class XmltvProviderConfig:
    name: str
    type: str
    uri: str
    username: str
    password: str
    refresh_period_seconds: int | None = None
    override_timezone_seconds: int | None = None

    @property
    def override_timezone(self) -> datetime.timezone | None:
        if self.override_timezone_seconds is None:
            return None
        return make_timezone(self.override_timezone_seconds)


@dataclass(frozen=True)
class ChannelConfig:
    channel_name: str
    filter_name: FilterConfig | None = None


@dataclass(frozen=True)
class GroupConfig:
    name: str
    mode: str
    media_providers: tuple[str, ...]
    enable: bool = False
    category_name: str | None = None
    filters: dict = field(default_factory=dict)  # "filter_name" -> FilterConfig, see FILTER_KEYS
    order: OrderConfig | None = None
    verify_alive_seconds: int = 0
    channels: tuple[ChannelConfig, ...] = ()


@dataclass(frozen=True)
class TorrentConfig:
    """The torrent client that receives the downloads."""
    type: str                        # One of TORRENT_TYPES
    uri: str
    username: str | None = None      # None: the client lets this host in without login
    password: str | None = None
    max_downloads: int = 0           # Torrents sent at most in max_downloads_hours, for all the users together. 0: no limit
    max_downloads_hours: int = 24


@dataclass(frozen=True)
class AdminUserConfig:
    username: str
    password_hash: str   # See utils/passwordhash.py


@dataclass(frozen=True)
class AdminConfig:
    """The web administration, on its own port."""
    users: tuple[AdminUserConfig, ...]
    bind_addr: str = "0.0.0.0"
    bind_port: int = 8082
    trusted_proxies: tuple = ()


@dataclass(frozen=True)
class AppConfig:
    global_: GlobalConfig
    server: ServerConfig
    http_client: HttpClientConfig
    media_providers: tuple[MediaProviderConfig, ...]
    groups: tuple[GroupConfig, ...]
    xmltv_providers: tuple[XmltvProviderConfig, ...] = ()
    tmdb: TmdbConfig | None = None
    torrent: TorrentConfig | None = None
    logger: dict | None = None
    admin: AdminConfig | None = None


def make_timezone(offset_seconds: int) -> datetime.timezone:
    return datetime.timezone(datetime.timedelta(seconds=offset_seconds), name="UTC%+ds" % offset_seconds)


# Parsing helpers: every getter knows the path of what it reads, for error messages

_MISSING = object()


class _Section:
    def __init__(self, data, path):
        if not isinstance(data, dict):
            raise ConfigError(f"{path}: expected a mapping, got {type(data).__name__}")
        self.data = data
        self.path = path

    def _path(self, key):
        return f"{self.path}.{key}" if self.path else key

    def has(self, key):
        return self.data.get(key) is not None

    def refuse_former_name(self, former_key, current: str) -> None:
        """A key that was renamed is an error that tells the new name, never a setting silently ignored."""
        if self.has(former_key):
            raise ConfigError(f"{self._path(former_key)}: not used anymore, replace it by {current}")

    def get(self, key, expected_type, default=_MISSING, choices=None):
        value = self.data.get(key)
        if value is None:
            if default is _MISSING:
                raise ConfigError(f"{self._path(key)}: missing")
            return default

        # bool is an int for python: refuse "bind_port: true"
        if (expected_type is int and isinstance(value, bool)) or not isinstance(value, expected_type):
            raise ConfigError(f"{self._path(key)}: expected {expected_type.__name__}, got {type(value).__name__} ({value!r})")

        if choices is not None and value not in choices:
            raise ConfigError(f"{self._path(key)}: unknown value {value!r} (expected one of: {', '.join(choices)})")

        return value

    def section(self, key, default=_MISSING):
        value = self.data.get(key)
        if value is None:
            if default is _MISSING:
                raise ConfigError(f"{self._path(key)}: missing")
            return default
        return _Section(value, self._path(key))

    def sections(self, key, required=False):
        value = self.data.get(key)
        if value is None:
            if required:
                raise ConfigError(f"{self._path(key)}: missing")
            return []
        if not isinstance(value, list):
            raise ConfigError(f"{self._path(key)}: expected a list, got {type(value).__name__}")
        return [_Section(item, f"{self._path(key)}[{index}]") for index, item in enumerate(value)]

    def list_of(self, key, item_type, default=()):
        value = self.data.get(key)
        if value is None:
            return tuple(default)
        if not isinstance(value, list):
            raise ConfigError(f"{self._path(key)}: expected a list, got {type(value).__name__}")
        for index, item in enumerate(value):
            if not isinstance(item, item_type):
                raise ConfigError(f"{self._path(key)}[{index}]: expected {item_type.__name__}, got {type(item).__name__} ({item!r})")
        return tuple(value)


def _parse_refresh_period(section: _Section, default: int | None = None) -> int | None:
    seconds = section.get("refresh_period_seconds", int, default=default)
    if seconds is not None and seconds <= 0:
        raise ConfigError(f"{section.path}.refresh_period_seconds: expected a positive number, got {seconds} (remove it to load the source once)")
    return seconds


def _parse_networks(section: _Section, key: str) -> tuple:
    networks = section.list_of(key, str)
    for index, network in enumerate(networks):
        try:
            ipaddress.ip_network(network, strict=False)
        except ValueError:
            raise ConfigError(f"{section.path}.{key}[{index}]: expected an address or a network like 172.16.0.0/12, got {network!r}") from None
    return networks


def _parse_filter(section: _Section, key: str, item_type=str, regex=False, choices=None) -> FilterConfig | None:
    filter_section = section.section(key, default=None)
    if filter_section is None:
        return None

    include = filter_section.list_of("include", item_type)
    exclude = filter_section.list_of("exclude", item_type)

    for name, values in (("include", include), ("exclude", exclude)):
        for index, value in enumerate(values):
            path = f"{filter_section.path}.{name}[{index}]"
            if regex:
                try:
                    re.compile(value)
                except re.error as e:
                    raise ConfigError(f"{path}: invalid regular expression {value!r} ({e})") from None
            if choices is not None and value not in choices:
                raise ConfigError(f"{path}: unknown value {value!r} (expected one of: {', '.join(choices)})")

    return FilterConfig(include=include, exclude=exclude)


def _parse_filters(section: _Section) -> dict:
    filters = {
        "filter_name": _parse_filter(section, "filter_name", regex=True),
        "filter_genre": _parse_filter(section, "filter_genre"),
        "filter_year": _parse_filter(section, "filter_year", item_type=int),
        "filter_category": _parse_filter(section, "filter_category", regex=True),
        "filter_type": _parse_filter(section, "filter_type", choices=MEDIA_TYPE_NAMES),
    }
    return {key: value for key, value in filters.items() if value is not None}


def _parse_order(section: _Section) -> OrderConfig | None:
    order = section.section("order", default=None)
    if order is None or not order.has("by"):
        return None

    order_type = order.get("type", str, default="asc", choices=ORDER_TYPES)
    custom = order.list_of("custom", str)
    if order_type == "custom" and not custom:
        raise ConfigError(f"{order.path}.custom: missing (required when type is 'custom')")

    return OrderConfig(by=order.get("by", str, choices=ORDER_BY), type=order_type, custom=custom)


def _parse_group(section: _Section, provider_names) -> GroupConfig:
    name = section.get("name", str)
    mode = section.get("mode", str, choices=GROUP_MODES)

    media_providers = section.list_of("media_providers", str)
    for index, provider_name in enumerate(media_providers):
        if provider_name not in provider_names:
            raise ConfigError(f"{section.path}.media_providers[{index}]: unknown media provider {provider_name!r}")

    channels = ()
    if mode == "channels":
        channels = tuple(
            ChannelConfig(channel_name=channel.get("channel_name", str), filter_name=_parse_filter(channel, "filter_name", regex=True))
            for channel in section.sections("list", required=True)
        )

    return GroupConfig(
        name=name,
        mode=mode,
        media_providers=media_providers,
        enable=section.get("enable", bool, default=False),
        category_name=section.get("category_name", str, default=None),
        filters=_parse_filters(section),
        order=_parse_order(section),
        verify_alive_seconds=section.get("verify_alive_seconds", int, default=0),
        channels=channels,
    )


def _parse_query(section: _Section) -> dict:
    query = section.section("query", default=None)
    if query is None:
        return {}
    for key, value in query.data.items():
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ConfigError(f"{query.path}.{key}: expected str or int, got {type(value).__name__} ({value!r})")
    return {str(key): str(value) for key, value in query.data.items()}


def _parse_pages(section: _Section) -> int:
    pages = section.get("pages", int, default=1)
    if not 1 <= pages <= MAX_C411_PAGES:
        raise ConfigError(f"{section.path}.pages: expected 1 to {MAX_C411_PAGES}, got {pages}")
    return pages


def _parse_media_provider(section: _Section) -> MediaProviderConfig:
    provider_type = section.get("type", str, choices=MEDIA_PROVIDER_TYPES)
    is_xtreamcode = provider_type == "xtreamcode"
    is_c411 = provider_type == "c411"
    default_refresh_period_seconds = {"filesystem": DEFAULT_FILESYSTEM_REFRESH_PERIOD_SECONDS, "c411": DEFAULT_C411_REFRESH_PERIOD_SECONDS}.get(provider_type)

    return MediaProviderConfig(
        name=section.get("name", str),
        type=provider_type,
        uri=section.get("uri", str, default=DEFAULT_C411_URI) if is_c411 else section.get("uri", str),
        api_key=section.get("api_key", str) if is_c411 else None,
        query=_parse_query(section) if is_c411 else {},
        download=section.get("download", bool, default=False) if is_c411 else False,
        pages=_parse_pages(section) if is_c411 else 1,
        refresh_period_seconds=_parse_refresh_period(section, default_refresh_period_seconds),
        username=section.get("username", str) if is_xtreamcode else None,
        password=section.get("password", str) if is_xtreamcode else None,
        method=section.get("method", str, default="api", choices=XTREAMCODE_METHODS),
        filter_name=_parse_filter(section, "filter_name", regex=True),
        max_connection_count=section.get("max_connection_count", int, default=0),
    )


def _parse_xmltv_provider(section: _Section) -> XmltvProviderConfig:
    return XmltvProviderConfig(
        name=section.get("name", str),
        type=section.get("type", str, choices=XMLTV_PROVIDER_TYPES),
        uri=section.get("uri", str),
        username=section.get("username", str),
        password=section.get("password", str),
        refresh_period_seconds=_parse_refresh_period(section),
        override_timezone_seconds=section.get("override_timezone_seconds", int, default=None),
    )


def _parse_date(section: _Section, key: str) -> datetime.date | None:
    """YAML reads an unquoted 2027-06-30 as a date, a quoted one as a string: both are accepted."""
    value = section.data.get(key)
    if value is None or (isinstance(value, datetime.date) and not isinstance(value, datetime.datetime)):
        return value
    try:
        return datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{section.path}.{key}: expected a date like 2027-06-30, got {value!r}") from None


def _parse_user_groups(section: _Section, group_names) -> tuple[str, ...] | None:
    if not section.has("groups"):
        return None
    groups = section.list_of("groups", str)
    for index, name in enumerate(groups):
        if name not in group_names:
            raise ConfigError(f"{section.path}.groups[{index}]: unknown group {name!r}")
    return groups


def _parse_admin(section: _Section | None) -> AdminConfig | None:
    if section is None:
        return None
    users = tuple(AdminUserConfig(username=user.get("username", str), password_hash=user.get("password_hash", str))
                  for user in section.sections("users", required=True))
    if not users:
        raise ConfigError(f"{section.path}.users: at least one account is required")
    for index, user in enumerate(users):
        if not is_password_hash(user.password_hash):
            raise ConfigError(f"{section.path}.users[{index}].password_hash: not a hash printed by 'python -m xtreamhub -hash-password'")
    return AdminConfig(
        users=users,
        bind_addr=section.get("bind_addr", str, default="0.0.0.0"),
        bind_port=section.get("bind_port", int, default=8082),
        trusted_proxies=_parse_networks(section, "trusted_proxies"),
    )


def _parse_server(section: _Section, group_names=()) -> ServerConfig:
    credentials = tuple(
        CredentialConfig(
            # YAML reads an all-digit username or password as a number: accept it
            username=str(credential.get("username", (str, int))),
            password=str(credential.get("password", (str, int))),
            max_connections=credential.get("max_connections", int, default=5),
            enable=credential.get("enable", bool, default=True),
            expiration_date=_parse_date(credential, "expiration_date"),
            groups=_parse_user_groups(credential, group_names),
        )
        for credential in section.sections("credentials", required=True)
    )
    if not credentials:
        raise ConfigError(f"{section.path}.credentials: at least one account is required")
    usernames = [credential.username for credential in credentials]
    for username in usernames:
        if usernames.count(username) > 1:
            raise ConfigError(f"{section.path}.credentials: duplicated username {username!r}")

    return ServerConfig(
        credentials=credentials,
        bind_addr=section.get("bind_addr", str, default="0.0.0.0"),
        bind_port=section.get("bind_port", int, default=8081),
        external_url=section.get("external_url", str, default=None),
        allow_all_origin=section.get("allow_all_origin", bool, default=True),
        max_concurrent_connections=section.get("max_concurrent_connections", int, default=200),
        request_timeout_seconds=section.get("request_timeout_seconds", int, default=30),
        max_auth_failures=section.get("max_auth_failures", int, default=10),
        auth_lockout_seconds=section.get("auth_lockout_seconds", int, default=300),
        trusted_proxies=_parse_networks(section, "trusted_proxies"),
    )


def _unique(items, path):
    seen = set()
    for item in items:
        if item.name in seen:
            raise ConfigError(f"{path}: duplicated name {item.name!r}")
        seen.add(item.name)
    return tuple(items)


def _parse_torrent(root) -> TorrentConfig | None:
    section = root.section("torrent", default=None)
    if section is None:
        return None
    # YAML reads an all-digit password as a number: accept it
    password = section.get("password", (str, int), default=None)
    max_downloads = section.get("max_downloads", int, default=0)
    if max_downloads < 0:
        raise ConfigError(f"{section.path}.max_downloads: expected 0 (no limit) or more, got {max_downloads}")
    max_downloads_hours = section.get("max_downloads_hours", int, default=24)
    if max_downloads_hours < 1:
        raise ConfigError(f"{section.path}.max_downloads_hours: expected 1 or more, got {max_downloads_hours}")
    return TorrentConfig(
        type=section.get("type", str, choices=TORRENT_TYPES),
        uri=section.get("uri", str),
        username=section.get("username", str, default=None),
        password=None if password is None else str(password),
        max_downloads=max_downloads,
        max_downloads_hours=max_downloads_hours,
    )


def parse_config(data) -> AppConfig:
    root = _Section(data, "")
    root.refuse_former_name("http_proxy_server", "server")
    root.refuse_former_name("qbittorrent", 'torrent, with type: "qbittorrent"')

    global_section = root.section("global")
    global_section.refuse_former_name("movie_parser", "metadata_source")
    global_config = GlobalConfig(
        cache_db=global_section.get("cache_db", str),
        cache_expiration_seconds=global_section.get("cache_expiration_seconds", int, default=DEFAULT_CACHE_EXPIRATION_SECONDS),
        cache_miss_expiration_seconds=global_section.get("cache_miss_expiration_seconds", int, default=DEFAULT_CACHE_MISS_EXPIRATION_SECONDS),
        metadata_source=global_section.get("metadata_source", str, default=None, choices=METADATA_SOURCES),
        timezone_seconds=global_section.get("timezone_seconds", int, default=0),
        age_countries=global_section.list_of("age_countries", str),
        refresh_category=global_section.get("refresh_category", str, default=None),
        ffmpeg=global_section.get("ffmpeg", str, default="ffmpeg"),
        font_file=global_section.get("font_file", str, default=None),
    )
    for index, country in enumerate(global_config.age_countries):
        if not re.fullmatch("[A-Z]{2}", country):
            raise ConfigError(f"global.age_countries[{index}]: expected a country code of two capital letters (DE, GB, FR...), got {country!r}")
    if global_config.age_countries and global_config.metadata_source != "tmdb":
        raise ConfigError("global.age_countries: needs metadata_source: \"tmdb\", the only source of ages")

    tmdb = None
    if global_config.metadata_source == "tmdb":
        tmdb_section = root.section("tmdb")
        tmdb = TmdbConfig(
            api_key=tmdb_section.get("api_key", str),
            language=tmdb_section.get("language", str, default="en-US"),
            thumb_size=tmdb_section.get("thumb_size", str, default="w500"),
            backdrop_size=tmdb_section.get("backdrop_size", str, default="w1280"),
        )

    http_client_section = root.section("http_client", default=_Section({}, "http_client"))
    proxies = http_client_section.section("proxies", default=None)
    http_client = HttpClientConfig(
        verify_https=http_client_section.get("verify_https", bool, default=True),
        # requests wants no entry at all for "no proxy"
        proxies={scheme: url for scheme, url in proxies.data.items() if url} or None if proxies is not None else None,
        chunk_size=http_client_section.get("chunk_size", int, default=8192),
    )

    media_providers = _unique([_parse_media_provider(section) for section in root.sections("media_providers", required=True)], "media_providers")
    provider_names = {provider.name for provider in media_providers}

    torrent = _parse_torrent(root)
    for index, provider in enumerate(media_providers):
        if provider.download and torrent is None:
            raise ConfigError(f"media_providers[{index}].download: needs the torrent section")

    groups = _unique([_parse_group(section, provider_names) for section in root.sections("groups", required=True)], "groups")

    return AppConfig(
        global_=global_config,
        server=_parse_server(root.section("server"), {group.name for group in groups}),
        http_client=http_client,
        media_providers=media_providers,
        groups=groups,
        xmltv_providers=_unique([_parse_xmltv_provider(section) for section in root.sections("xmltv_providers")], "xmltv_providers"),
        tmdb=tmdb,
        torrent=torrent,
        logger=root.data.get("logger"),
        admin=_parse_admin(root.section("admin", default=None)),
    )


def load_config(path: str) -> AppConfig:
    try:
        with open(path, encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
    except OSError as e:
        raise ConfigError(f"Unable to read configuration file '{path}': {e}") from None
    except yaml.YAMLError as e:
        raise ConfigError(f"Invalid YAML in '{path}': {e}") from None

    if data is None:
        raise ConfigError(f"Configuration file '{path}' is empty")

    return parse_config(data)
