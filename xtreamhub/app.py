"""Wires providers, groups and the XTreamCode server together and owns their life cycle.

Threading model
- every media / xmltv provider has its own thread: it downloads, parses and enriches its media, then posts
  an event. It never touches a group or the server.
- a channel group with verify_alive_seconds has its own thread testing streams, it posts an event when the
  stream published for a channel changes.
- the event loop thread is the only one that refreshes groups and publishes the catalog and the EPG
  (see _on_events), so these never run concurrently.
- the HTTP server threads only read what was published.
"""
import dataclasses
import logging
import os
import time
import urllib.parse
from dataclasses import dataclass

from xtreamcodeserver.providers.inmemory.epg_provider import XTreamCodeEPGMemoryProvider
from xtreamcodeserver.providers.inmemory.proxy_registry import XTreamCodeProxyMemoryRegistry

from xtreamcodeserver import XTreamCodeServer

from . import factory
from .config import AppConfig, CredentialConfig
from .server import catalog
from .server.credentials import ExpiringCredentialsProvider
from .server.entryprovider import UserEntryProvider
from .utils.eventloop import EventLoop
from .groups.channels import ChannelGroup
from .streams.livemessage import LiveMessageStream
from .metadata.resolver import MetadataResolver
from .streams.refreshprogress import RefreshProgress
from .utils.cache import SqliteCache
from .utils.connectionlimiter import ConnectionLimiter
from .utils.httpclient import HTTPClient
from .utils.stopwatch import Stopwatch

_LOGGER = logging.getLogger(__name__)

# player_api.php action a player calls to reload the media providers now (not part of the XTreamCode API)
REFRESH_ACTION = "refresh"


@dataclass(frozen=True)
class MediaProviderRefreshed:
    provider: object


@dataclass(frozen=True)
class XmltvProviderRefreshed:
    provider: object


@dataclass(frozen=True)
class GroupChanged:
    group: object


@dataclass(frozen=True)
class UsersChanged:
    pass


class Application:
    def __init__(self, config: AppConfig):
        self.m_config = config
        self.m_event_loop = EventLoop(self._on_events)

        self.m_http_client = HTTPClient(config.http_client.verify_https, config.http_client.proxies)

        # One limiter per server that limits its connections, shared by everything that connects to it:
        # API requests, EPG download, alive checks and the streams the viewers watch
        self.m_limiters = {}
        for provider in config.media_providers:
            hostname = urllib.parse.urlsplit(provider.uri).hostname
            if provider.max_connection_count > 0 and hostname:
                self.m_limiters[hostname] = ConnectionLimiter(provider.max_connection_count)

        self.m_cache = SqliteCache(config.global_.cache_db, config.global_.cache_expiration_seconds)

        self.m_credentials_provider = ExpiringCredentialsProvider(config.global_.timezone)
        self.m_credentials_provider.set_users(config.server.credentials)

        self.m_entry_provider = UserEntryProvider()
        self.m_entry_provider.set_users(config.server.credentials)
        self.m_epg_provider = XTreamCodeEPGMemoryProvider()
        self.m_epg_channels = {}  # name of an xmltv provider -> its published channels. Event loop thread only

        # Shared by the server (resolves /proxy/ tokens) and the xtreamcode media providers (generate them)
        proxy_registry = XTreamCodeProxyMemoryRegistry()

        self.m_server = XTreamCodeServer(self.m_entry_provider, self.m_epg_provider, self.m_credentials_provider, proxy_registry)
        self.m_server.setup(bind_addr=config.server.bind_addr,
                            bind_port=config.server.bind_port,
                            external_url=config.server.external_url,
                            allow_all_origin=config.server.allow_all_origin,
                            timezone=config.global_.timezone,
                            chunk_size=config.http_client.chunk_size,
                            max_concurrent_connections=config.server.max_concurrent_connections,
                            request_timeout_seconds=config.server.request_timeout_seconds,
                            max_auth_failures=config.server.max_auth_failures,
                            auth_lockout_seconds=config.server.auth_lockout_seconds,
                            trusted_proxies=list(config.server.trusted_proxies))

        metadata_resolver = MetadataResolver(self.m_cache, factory.build_metadata_source(config, self.m_http_client), config.global_.cache_miss_expiration_seconds)
        self.m_downloader = factory.build_torrent_downloader(config, self.m_http_client, self.__find_local_file)
        self.m_media_providers = {
            provider.name: factory.build_media_provider(provider, metadata_resolver, lambda provider: self.m_event_loop.post(MediaProviderRefreshed(provider)), proxy_registry,
                                                         self.m_http_client, self.__limiter_of(provider.uri), self.m_downloader)
            for provider in config.media_providers
        }
        self.m_xmltv_providers = {
            provider.name: factory.build_xmltv_provider(provider, lambda provider: self.m_event_loop.post(XmltvProviderRefreshed(provider)),
                                                         self.m_http_client, self.__limiter_of(provider.uri))
            for provider in config.xmltv_providers
        }

        self.m_groups = {}
        for group in config.groups:
            if not group.enable:
                _LOGGER.info(f"Ignoring group '{group.name}' (Enable = false)")
                continue
            self.m_groups[group.name] = factory.build_group(group, self.m_media_providers, on_changed=lambda group: self.m_event_loop.post(GroupChanged(group)))

        self.m_server.register_action(REFRESH_ACTION, self.__on_refresh_action)

        # One stream for the life of the application: the refresh in progress is shared by every player that opens it
        self.m_refresh_stream = LiveMessageStream(self.__start_refresh_session, name="refresh",
                                                  ffmpeg=config.global_.ffmpeg, font_file=config.global_.font_file)

    def __limiter_of(self, uri: str):
        return self.m_limiters.get(urllib.parse.urlsplit(uri).hostname)

    def __find_local_file(self, file_name: str):
        """Stream of the file of that name in the folder providers, None when there is none. Any thread: reads what they published."""
        file_name = file_name.casefold()
        for config in self.m_config.media_providers:
            if config.type != "filesystem":
                continue
            for media in self.m_media_providers[config.name].get_media_list():
                # The file may have moved since the last refresh
                if os.path.basename(media.get_uri()).casefold() == file_name and media.get_stream().is_available():
                    return media.get_stream().clone()
        return None

    def get_url(self) -> str:
        # Never write the password to the log file
        return f"{self.m_server.get_base_url()}/get.php?username={self.m_config.server.credentials[0].username}&password=<see config>"

    def dump(self) -> None:
        """Load every provider once and log what each group would publish."""
        for provider in self.m_media_providers.values():
            provider.refresh()
        self.m_event_loop.process_pending()

        for group in self.m_groups.values():
            if isinstance(group, ChannelGroup) and group.has_alive_check():
                group.check_alive()
            group.dump()

    def start(self) -> None:
        """Raises OSError when the server cannot listen on its address. Nothing is started then."""
        self.m_server.start()
        self.m_event_loop.start()

        for group in self.m_groups.values():
            group.start()

        for provider in self.m_media_providers.values():
            provider.start()

        for provider in self.m_xmltv_providers.values():
            provider.start()

    def stop(self) -> None:
        self.m_server.stop()

        for provider in self.m_media_providers.values():
            provider.stop()

        for provider in self.m_xmltv_providers.values():
            provider.stop()

        for group in self.m_groups.values():
            group.stop()

        # Last: nothing can post anymore
        self.m_event_loop.stop()

    def close(self) -> None:
        if self.m_downloader is not None:
            self.m_downloader.close()
        self.m_http_client.close()
        self.m_cache.close()

    def force_refresh(self) -> None:
        for provider in self.m_media_providers.values():
            provider.force_refresh()

    def clear_cache(self) -> None:
        """Forget the metadata that were found and search them all again. The published media stay until then. Any thread."""
        _LOGGER.info("Metadata cache cleared")
        self.m_cache.clear()
        self.force_refresh()

    def __on_refresh_action(self, query: dict) -> dict:
        """player_api.php?action=refresh: runs on an HTTP thread, the providers reload on their own thread."""
        _LOGGER.info("Refresh requested from a player")
        self.force_refresh()
        return {"refresh": "requested", "media_providers": sorted(self.m_media_providers)}

    def __start_refresh_session(self) -> RefreshProgress:
        """A player opened the Refresh movie: runs on an HTTP thread, the providers reload on their own thread."""
        _LOGGER.info("Refresh requested from the Refresh movie")
        progress = RefreshProgress(self.m_media_providers.values())  # Before the request: no refresh is missed
        self.force_refresh()
        return progress

    def get_config(self) -> AppConfig:
        return self.m_config

    def apply_users(self, users: tuple[CredentialConfig, ...]) -> None:
        """Replace the accounts of the players without a restart. Any thread.

        The streams of an account that was removed, disabled, or that lost its password or its groups are cut."""
        previous = {user.username: user for user in self.m_config.server.credentials}
        self.m_config = dataclasses.replace(self.m_config, server=dataclasses.replace(self.m_config.server, credentials=tuple(users)))
        self.m_credentials_provider.set_users(users)
        self.m_entry_provider.set_users(users)
        self.m_event_loop.post(UsersChanged())

        current = {user.username: user for user in users}
        for username, before in previous.items():
            after = current.get(username)
            if after is None or not self.m_credentials_provider.is_enabled(after) or (after.password, after.groups) != (before.password, before.groups):
                self.m_server.disconnect_user(username)

    def disconnect_stream(self, stream_id: int) -> bool:
        return self.m_server.disconnect_stream(stream_id)

    def refresh_provider(self, name: str) -> bool:
        """Media or xmltv provider. False when it does not exist."""
        provider = self.m_media_providers.get(name) or self.m_xmltv_providers.get(name)
        if provider is None:
            return False
        provider.force_refresh()
        return True

    def get_status(self) -> dict:
        """What the administration shows, read from memory only."""
        streams = self.m_server.get_active_streams()
        for stream in streams:
            entry = self.m_entry_provider.get_entry(stream["entry_id"]) if stream["entry_id"] is not None else None
            stream["media"] = entry.get_name() if entry is not None else None

        types = {provider.name: provider.type for provider in self.m_config.media_providers}
        providers = []
        for name, provider in self.m_media_providers.items():
            attempt = provider.get_last_refresh_attempt()
            providers.append({"name": name, "type": types[name], "count": len(provider.get_media_list()),
                              "ok": attempt.ok if attempt else None,
                              "refreshed_seconds_ago": int(time.monotonic() - attempt.ended) if attempt else None})
        epg = [{"name": name, "count": provider.get_channel_count()} for name, provider in self.m_xmltv_providers.items()]
        groups = [{"name": name, "count": len(group.get_media_list())} for name, group in self.m_groups.items()]
        return {"streams": streams, "media_providers": providers, "xmltv_providers": epg, "groups": groups}

    def publish_catalog(self) -> None:
        watch = Stopwatch()
        categories, media_count = catalog.build_categories(self.m_groups.values())
        if self.m_config.global_.refresh_category:
            catalog.add_refresh_entry(categories, self.m_config.global_.refresh_category, self.m_refresh_stream)
        watch.lap("build")
        self.m_entry_provider.set_categories(categories)
        self.m_entry_provider.set_restricted_catalogs({names: self.__build_restricted_catalog(names) for names in self.m_entry_provider.get_restrictions()})
        watch.lap("publication")
        _LOGGER.info(f"XTreamCodeServer entries updated (Groups: {len(self.m_groups)}, Categories: {len(categories)}, Media: {media_count}) in {watch}")

    def __build_restricted_catalog(self, group_names: frozenset) -> dict:
        categories, _count = catalog.build_categories([group for name, group in self.m_groups.items() if name in group_names], self.m_groups.values())
        if self.m_config.global_.refresh_category:
            catalog.add_refresh_entry(categories, self.m_config.global_.refresh_category, self.m_refresh_stream)
        return categories

    def _on_events(self, events) -> None:
        """Event loop thread only. `events` holds everything that happened since the last call."""
        catalog_changed = False

        # A provider that refreshed several times in a row is only handled once
        for provider in dict.fromkeys(event.provider for event in events if isinstance(event, MediaProviderRefreshed)):
            expiration_date = provider.get_expiration_date()
            if expiration_date:
                self.m_credentials_provider.set_expiration_date(expiration_date)

            watch = Stopwatch()
            for group in self.m_groups.values():
                if group.has_media_provider(provider):
                    group.refresh()
            _LOGGER.info(f"Groups of '{provider.get_name()}' refreshed in {watch}")
            catalog_changed = True

        if any(isinstance(event, (GroupChanged, UsersChanged)) for event in events):
            catalog_changed = True

        if catalog_changed:
            self.publish_catalog()

        for provider in dict.fromkeys(event.provider for event in events if isinstance(event, XmltvProviderRefreshed)):
            watch = Stopwatch()
            channels = provider.take_xmltv_channel_list()
            if channels is None:
                continue  # Published by a previous event
            self.m_epg_channels[provider.get_name()] = catalog.build_epg_channels(channels.values())
            # The last provider of the configuration wins when several know a channel
            self.m_epg_provider.set_channels([channel for name in self.m_xmltv_providers for channel in self.m_epg_channels.get(name, ())])
            _LOGGER.info(f"EPG of '{provider.get_name()}' published in {watch}")
