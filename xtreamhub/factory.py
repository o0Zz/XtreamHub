"""Builds the application objects (filters, orders, groups, providers) described by the configuration."""
from .config import ConfigError, FilterConfig, GroupConfig, MediaProviderConfig, OrderConfig, XmltvProviderConfig
from .filters import FilterCategory, FilterGenre, FilterName, FilterType, FilterYear
from .groups.channels import ChannelGroup
from .groups.movies import MovieGroup
from .orders import OrderName, OrderRate, OrderType, OrderYear

_FILTER_CLASSES = {
    "filter_name": FilterName,
    "filter_genre": FilterGenre,
    "filter_year": FilterYear,
    "filter_category": FilterCategory,
    "filter_type": FilterType,
}

_ORDER_CLASSES = {
    "name": OrderName,
    "rate": OrderRate,
    "year": OrderYear,
}

_ORDER_TYPES = {
    "asc": OrderType.Asc,
    "desc": OrderType.Desc,
    "custom": OrderType.Custom,
}


def build_filter(key: str, config: FilterConfig):
    return _FILTER_CLASSES[key](list(config.include), list(config.exclude))


def build_filters(filters: dict) -> list:
    """filters: "filter_name" -> FilterConfig (see config.FILTER_KEYS)."""
    return [build_filter(key, config) for key, config in filters.items()]


def build_order(config: OrderConfig | None):
    if config is None:
        return None
    return _ORDER_CLASSES[config.by](_ORDER_TYPES[config.type], list(config.custom))


def build_group(config: GroupConfig, media_providers: dict, on_changed=None):
    """media_providers: name -> provider, for every provider of the configuration.
    on_changed(group): called from a group thread when the group publishes other media without being refreshed."""
    providers = [media_providers[name] for name in config.media_providers]
    order = build_order(config.order)

    if config.mode == "movies":
        return MovieGroup(providers, config.name, config.category_name, order, build_filters(config.filters))

    group = ChannelGroup(providers, config.name, config.category_name, config.verify_alive_seconds, on_changed=on_changed)
    for channel in config.channels:
        filters = [build_filter("filter_name", channel.filter_name)] if channel.filter_name is not None else []
        group.add_channel(channel.channel_name, filters, order)
    return group


def build_metadata_source(config, http_client):
    """config: AppConfig. Returns None when no online metadata source is configured."""
    # Imported on demand: cinemagoer is optional
    if config.global_.metadata_source == "tmdb":
        from .metadata.tmdb import MetadataTMDb
        return MetadataTMDb(http_client, config.tmdb.api_key, config.tmdb.language, config.tmdb.thumb_size, config.tmdb.backdrop_size)
    if config.global_.metadata_source == "imdb":
        try:
            from .metadata.imdb_ import MetadataImdb
            return MetadataImdb()
        except ImportError:
            raise ConfigError("global.metadata_source: 'imdb' needs the optional dependency (uv sync --extra imdb)") from None
    return None


def build_age_resolver(config, cache, http_client):
    """config: AppConfig. None when the ages are not asked for."""
    if not config.global_.age_countries:
        return None
    from .metadata.age import AgeResolver
    return AgeResolver(cache, build_metadata_source(config, http_client), config.global_.age_countries)


def build_torrent_client(config, verify_https: bool = True):
    """config: TorrentConfig. A new type: its class here, its name in config.TORRENT_TYPES and in admin/static/app.js."""
    from .torrent.qbittorrent import QBittorrentClient
    return {"qbittorrent": QBittorrentClient}[config.type](config.uri, config.username, config.password, verify_https)


def build_torrent_downloader(config, http_client, find_local=None):
    """config: AppConfig. find_local: see TorrentDownloader. None when no torrent section is configured."""
    if config.torrent is None:
        return None
    from .torrent.downloader import TorrentDownloader
    return TorrentDownloader(build_torrent_client(config.torrent, config.http_client.verify_https), http_client,
                             ffmpeg=config.global_.ffmpeg, font_file=config.global_.font_file, find_local=find_local,
                             max_downloads=config.torrent.max_downloads, max_downloads_hours=config.torrent.max_downloads_hours)


def build_media_provider(config: MediaProviderConfig, metadata_resolver, onrefresh_done_cb, proxy_registry, http_client, limiter=None, downloader=None):
    """downloader: torrent.downloader.TorrentDownloader, given to the providers whose configuration asks to download."""
    filters = [build_filter("filter_name", config.filter_name)] if config.filter_name is not None else []

    if config.type == "m3u":
        from .providers.m3u import ProviderM3u
        return ProviderM3u(config.name, config.uri, filters, metadata_resolver, config.refresh_period_seconds, onrefresh_done_cb, http_client, limiter)
    if config.type == "c411":
        from .providers.c411 import ProviderC411
        return ProviderC411(config.name, config.uri, config.api_key, config.query, filters, metadata_resolver, config.refresh_period_seconds,
                            onrefresh_done_cb, http_client, limiter, downloader=downloader if config.download else None, pages=config.pages)
    if config.type == "filesystem":
        from .providers.filesystem import ProviderFilesystem
        return ProviderFilesystem(config.name, config.uri, filters, metadata_resolver, config.refresh_period_seconds, onrefresh_done_cb)

    from .providers.xtreamcode import ProviderXTreamCode
    return ProviderXTreamCode(config.name, config.uri, config.username, config.password, config.method, filters, metadata_resolver,
                              config.refresh_period_seconds, onrefresh_done_cb, proxy_registry=proxy_registry, http_client=http_client, limiter=limiter)


def build_xmltv_provider(config: XmltvProviderConfig, onrefresh_done_cb, http_client, limiter=None):
    from .epg.provider import XMLTVProviderXTreamCode
    return XMLTVProviderXTreamCode(config.name, config.uri, config.username, config.password, config.refresh_period_seconds,
                                   onrefresh_done_cb=onrefresh_done_cb, http_client=http_client, limiter=limiter, override_timezone=config.override_timezone)
