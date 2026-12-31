# Architecture

XtreamHub is one Python process: threads, no database server, no transcoding of the streams. It is made for a Raspberry Pi,
so every choice below favours little memory, few requests and no work when nobody watches.

## From the sources to the player

```mermaid
flowchart LR
    S["Sources<br>Xtream Codes, m3u, folders, c411"] --> P["Providers<br>download, parse"]
    P <--> M["Metadata<br>cache, TMDb / IMDb"]
    P --> G["Groups<br>filter, order, pick a stream"]
    G --> C["Catalog<br>categories, entries"]
    X["Xtream Codes server<br>xmltv.php"] --> E["EPG providers"]
    E --> L
    C --> L["xtreamcodeserver<br>Xtream Codes API"]
    L <--> V["Players"]
    A["Web administration"] -.->|"config.yaml"| P
```

1. A **provider** (`providers/`) reads its source and returns a list of `MediaBase`: a stream, a type and a `MediaMetadata`.
2. The **metadata resolver** (`metadata/`) completes each movie or serie: cache first, then the provider, then the online source.
   The online source is spared when the provider gave both a cover and an age.
3. A **group** (`groups/`) keeps the media it wants (`filters.py`) and orders them (`orders.py`).
4. The **catalog** (`server/catalog.py`) turns the groups into the categories and entries of the library.
5. The **library** [xtreamcodeserver](https://github.com/o0Zz/xtreamcodeserver), a git submodule, answers the players.

`config.py` turns the YAML into dataclasses, `factory.py` turns these into objects, and `app.py` owns them all.

## Source tree

```
xtreamhub/
  __main__.py     arguments, signals, restart
  config.py       YAML -> validated dataclasses
  factory.py      configuration -> objects
  app.py          Application: life cycle of every object, publication of the catalog and the guide
  media.py        MediaBase, MediaMetadata, MediaType, MediaGenre
  filters.py      by name, category, genre, year, type
  orders.py       by name, rate, year
  providers/      base.py, then one file per source: xtreamcode, m3u, filesystem, c411
  metadata/       resolver.py (cache and sources), tmdb.py, imdb_.py
  epg/            TV guide: provider.py, parser.py (XMLTV), model.py
  groups/         movies.py, channels.py (fixed list of channels, alive check)
  server/         what the players see: catalog.py, entryprovider.py (one catalog per set of allowed groups), credentials.py
  streams/        limited.py (counts the connections), livemessage.py (video showing a text), refreshprogress.py
  torrent/        client.py (base), qbittorrent.py, downloader.py, metainfo.py (.torrent), playback.py
  admin/          web administration: server.py (JSON API), configfile.py (edits the YAML), sessions.py, static/
  utils/          HTTP client, connection limiter, event loop, cache, URL redaction, m3u and file name parsers...
tests/            without network, fakes.py holds the shared test doubles
xtreamcodeserver/ submodule: the HTTP server library, with its own tests and releases
```

## Threads

| Thread | Does | Never does |
|---|---|---|
| One per media or EPG provider | Downloads, parses, completes, swaps its own list, posts an event | Touch a group or the server |
| One per channel group with `verify_alive_seconds` | Tests the streams, posts an event when a channel changes | Publish |
| Event loop (one) | Refreshes the groups, publishes the catalog and the guide | Use the network |
| HTTP server, one per connection | Reads what is published, relays the streams | Change it |
| Web administration, one per connection | Reads the state in memory, edits `config.yaml` | Publish |
| One per `LiveMessageStream` being played, plus an ffmpeg process | Updates the text of the video | Outlive the video |
| One per torrent sent | Follows the download while a player shows it | Continue when nobody watches |

Only the event loop changes what is published, so publications need no lock between them. Lists are replaced, never modified:
a reader holds the old one or the new one. Several events waiting together give one publication.

The server binds its port before anything else starts. If it cannot, the process exits with code 1.

## Refresh

- A failed refresh raises `ProviderError` or `XMLTVProviderError`: what was published stays, and the source is tried again
  after 5 minutes, or after its own period when shorter.
- A folder is watched, and also listed at each period because network shares do not report their changes. Nothing is rebuilt when the
  listing is the same.
- An EPG provider hands its channels over once: only the published guide stays in memory.

## Metadata

The cache is a small SQLite file holding JSON. The key is the type, the title and the year, so a file that moves or comes
from two sources is searched once.

| Result | Kept |
|---|---|
| With a cover | `cache_expiration_seconds` |
| Nothing found, or no cover | `cache_miss_expiration_seconds` |
| A source failed | 1 hour at most |

After 5 failures in a row a source is left alone for 5 minutes. The media skipped meanwhile are searched at the next refresh.

## Connections to a provider

Most IPTV providers accept one connection at a time. `ConnectionLimiter` shares them, one per host with a `max_connection_count`:

- A viewer is never refused, and waits 3 seconds at most for background work to end.
- Background work waits until the viewers leave a connection free. The last one stays reserved for 30 seconds: an HLS player opens a
  new connection every few seconds.

Background requests go through `HTTPClient`, streams through `limit_stream()`: both count.

## Playing a stream

- The server clones the stream of the entry for each request, so two viewers share nothing.
- Files answer byte ranges. HTTP streams are relayed as they come, and a live one that drops is opened again.
- An HLS playlist is rewritten: its links become `/proxy/<user>/<password>/<token>/<file>`. The token stands for the upstream address, which
  holds the credentials of the provider. An address chosen by a client is never fetched.
- The servers behind the load balancer of a provider are not at the same time of a channel. A channel stays on the server it was sent to,
  for HLS and for .ts, until this server fails or nobody asked the channel for one minute.
- `max_connections` counts the media a user plays, not the connections the player opens for one of them.
- The "Refresh" movie and the c411 downloads are `LiveMessageStream`: ffmpeg draws a text that is updated while it plays.
- A c411 media is a `TorrentStream`. When it is opened, it plays the first of these: the finished file of the torrent client, the file of a
  folder provider, the file being downloaded (`GrowingFileStream`), the video that tells the progress. The torrent package knows no provider: `app.py` gives it a function that finds a file by its name.
- `GrowingFileStream` only reads the pieces the torrent client says are downloaded, one poll (1 second) after it said so because a piece can be
  announced before it is on the disk. It asks only while a player waits, once for all the players of a torrent. While waiting it sends a
  few bytes it kept back, so the player does not give up, and ends after 2 minutes without anything new.

## Identifiers

Players keep favourites by identifier. The library derives them from the name (CRC32), so they survive a refresh or a
restart without being stored. Changing how names or identifiers are built loses the favourites of everybody.

## Configuration and administration

`config.yaml` is the only source of truth. The application reads it with PyYAML. The administration writes it with ruamel.yaml, which
keeps the comments, and checks the result by loading it before it replaces the file. Users are applied live, the rest restarts the process
(`os.execv`). Secrets are never sent to the browser.

## Extending

- **A source of media:** a subclass of `ProviderBase` with `_reload()`, its type in `config.py` and `factory.py`.
- **A source of metadata:** a subclass of `MetadataBase` with `search()`, its name in `METADATA_SOURCES` and `factory.py`.
- **A torrent client:** a subclass of `TorrentClientBase`, its name in `TORRENT_TYPES` and `factory.py`. `HAS_STATUS` and `HAS_FILES`
  say what it can do: progress, playing during the download.
- **An option:** `config.py`, then the allowed keys of `admin/configfile.py` and the fields of `admin/static/app.js`.
