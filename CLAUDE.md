# XtreamHub

IPTV aggregator: reads media from providers (Xtream Codes, m3u, local folders), filters / orders / enriches
them, and serves the result through an Xtream Codes compatible API (the `xtreamcodeserver` library).

## Strong requirement: fast and light

It runs on a Raspberry Pi (ARM, little RAM, SD card / USB disk, often shared with other services). Every change
must keep it fast and light, check this before anything else:
- No new request per media when the listing already holds the value. When one is unavoidable, it is done once and
  cached (metadata cache), never repeated at each refresh. Ask the smallest answer (no `append_to_response` extras).
- Never open, probe or parse the media files themselves (no ffprobe on a refresh).
- No heavy dependency, no background work that runs when nobody watches. ffmpeg only while a player plays.
- Memory: lists are built once per refresh and replaced, no copy per viewer. Stream, do not load whole bodies.
- A first start with an empty cache must stay usable: requests go through the limiter, viewers first.

## Commands

```
uv sync                                   # install (dev group included)
uv run pytest                             # unit tests, no network, ~10 s
uv run pytest -m network                  # live tests, need TMDB_API_KEY / XTREAM_URI / XTREAM_USERNAME / XTREAM_PASSWORD
uv run ruff check xtreamhub tests         # lint, must stay clean
uv run python -m xtreamhub -config config/<your>.yaml [-dump]
docker build . -t xtreamhub:latest
```

## Layout

```
xtreamhub/
  __main__.py        arguments and signals only
  config.py          YAML -> validated dataclasses (AppConfig). The only place that reads the raw YAML
  factory.py         config -> objects (filters, orders, groups, providers)
  app.py             Application: owns every object and its life cycle, handles the events
  admin/             web administration: server.py (JSON API), configfile.py (edits the YAML), sessions.py, static/ (plain HTML/CSS/JS)
  server/            what the players see: catalog.py (pure functions: groups of media -> XTreamCode categories / EPG),
                     entryprovider.py (UserEntryProvider: one more catalog per distinct set of allowed groups),
                     credentials.py (accounts of the players: enable, expiration date)
  streams/           what gets played: limited.py (LimitedStream, connection accounting), livemessage.py (LiveMessageStream:
                     live ffmpeg video showing the text of a MessageSession), refreshprogress.py (the "Refresh" movie)
  media.py           MediaBase, MediaMetadata (dataclass), MediaType / MediaGenre (enums)
  filters.py         FilterName / Category / Genre / Year / Type on a shared base
  orders.py          OrderName / Rate / Year on a shared base
  groups/            MovieGroup, ChannelGroup (alive check)
  providers/         ProviderBase (base.py) + filesystem, m3u, xtreamcode, c411 (tracker JSON API)
  epg/               model.py, parser.py (XMLTV), provider.py (EPG providers)
  metadata/          MetadataResolver (cache + sources, pauses a source that is down), tmdb (through HTTPClient) / imdb sources
  torrent/           TorrentClientBase (client.py: add, optional get_status) + one class per program (qbittorrent.py),
                     downloader.py (TorrentDownloader: a played c411 media -> its torrent in the client, progress shown)
  utils/             httpclient, connectionlimiter, redact, stopwatch, m3u, filenameparser, cache (SqliteCache),
                     threadstoppable, eventloop (the single thread that changes the published state)
tests/               unit tests, fakes.py holds the shared test doubles
xtreamcodeserver/    git submodule: the HTTP server library, own repository and tests
config/example.yaml  the only tracked configuration, config/*.yaml is git-ignored
docs/                configuration.md, administration.md, deployment.md: the reference documentation
assets/              pictures of the README, and refresh.png: players load it from the main branch, do not move it
```

## Threading model (read before touching app.py, group/ or a provider)

- One thread per media / xmltv provider: download, parse, enrich, swap its own list, then post an event.
  A provider never touches a group or the server.
- One thread per ChannelGroup with `verify_alive_seconds`: tests streams, posts an event when a channel changes.
- An xmltv provider gives its channels once (`take_xmltv_channel_list`): only what the server publishes stays in memory.
- `Application.start()` binds the port first: when it cannot, nothing is started and the process exits with 1.
- The event loop thread is the only one that calls `group.refresh()` and publishes the catalog and the EPG
  (`Application._on_events`). `refresh()` must never touch the network.
- HTTP server threads only read what was published.
- The web administration has its own HTTP threads. It reads the state from memory, edits `config.yaml`, applies the
  users live (`Application.apply_users`) and restarts the process (`os.execv` in `__main__.py`) for the rest.
- A player playing a `LiveMessageStream` gets one ffmpeg process and one updater thread, both end with the
  video. The session they show only reads provider state (`get_last_refresh_attempt`, `get_media_list`).
- Shared lists are replaced, never modified in place: a reader holds the old or the new one.

## Rules

- `filters.py` stays at the root: configuration files set the level of the logger `xtreamhub.filters` (one line per
  media left out), as they do for `xtreamhub.providers` and `xtreamhub.utils.httpclient`.
- `RotatingFileHandler` stays in `xtreamhub/__init__.py`: configuration files name it by that path.
- Never commit credentials, API keys or provider URLs. Tests that need them read environment variables and
  carry `@pytest.mark.network`.
- Never log or raise a URL that holds credentials: use `utils/redact.redact_url`. Do not log the text of a
  `requests` exception (it holds the URL), log its type.
- Every outgoing request to a provider goes through `utils/httpclient.HTTPClient` with the provider's
  `ConnectionLimiter`, every provider stream is wrapped with `streams.limit_stream`. Viewers are never refused,
  background work waits.
- A refresh that fails raises `ProviderError` / `XMLTVProviderError`: the previous data stays published.
- Time a step for a log with `utils/stopwatch.Stopwatch` (`f"... in {watch}"`), never with manual
  `time.monotonic()` subtractions.
- Every behaviour change comes with a test in `tests/` that runs without network.
- Do not edit the `xtreamcodeserver/` submodule from here unless asked: it is published separately. It is
  installed as a copy, after a change there run `uv sync --reinstall-package xtreamcodeserver`.
- Every time a task is finished (tests and ruff pass), commit and push it, without asking: never end with finished work
  left uncommitted or unpushed. A change in the submodule is
  committed and pushed there first, then the parent with the new submodule pointer: a parent commit must never
  point to a submodule commit that is not pushed. Never commit `TODO.txt`, credentials or private configs.
- The repository is public (origin: github.com/o0Zz/XtreamHub). Test data is synthetic: no real playlist, provider
  host, private IP or personal domain, even in a fixture. Use `provider.example.org`, `user` / `pass`.
- The library version comes from git (setuptools-scm): its last tag plus the commits since it, `1.1.0.post13`.
  `player_api.php` answers it in `server_info.version`. Release: tag the submodule (`git tag 1.2.0`). Docker
  build: the `XTREAMCODESERVER_VERSION` build argument, else `.git/modules/xtreamcodeserver` (local folder only),
  else `0.0.0` (a build from a git URL has no `.git`).
- README.md is a short presentation for new users. Details go in `docs/`, updated with every change of behaviour or option.
- `config.yaml` is the only source of truth, no database. The administration writes it with `ruamel.yaml` (comments kept),
  everything else reads it with PyYAML. A new option goes in `config.py`, then in `admin/configfile.py` (allowed keys)
  and in `FIELDS` of `admin/static/app.js`.
- The administration never answers a secret (`SECRET` stands for it), and its page sets text only, never HTML.

## Known limits

- xtreamcode provider with `method: api` does not load series (needs one request per serie), use `m3u`.
- TLS and proxy settings of `http_client` apply to the background requests, not to the streams (the library
  opens them itself).
- c411 provider: with `download: true` playing a media sends its torrent to the torrent client (`torrent/`) and shows the progress in a LiveMessageStream; without, the stream redirects to the page of the
  torrent. The client is asked only while a player watches. A torrent sent or seen that is gone from the client counts
  as finished (also when it was removed by hand), remembered in memory only. The .torrent comes from the Torznab link (`api?t=get`, key in
  the URL, redacted by HTTPClient). The listing reads
  `/api/torrents` (the JSON API of the web site) with the API key as a Bearer token: this works but the site
  only documents the key for Torznab and `/api/user/profile`. Torznab is the fallback if it stops working.
