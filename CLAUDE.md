# XtreamHub

IPTV aggregator: reads media from providers (Xtream Codes, m3u, local folders, c411), filters / orders / enriches them, and
serves the result through an Xtream Codes compatible API (the `xtreamcodeserver` library).

**Read [docs/architecture.md](docs/architecture.md) before touching `app.py`, a group, a provider or a stream**: source tree,
threads, refresh, cache, connections.

## Strong requirement: fast and light

It runs on a Raspberry Pi (ARM, little RAM, SD card / USB disk, often shared with other services). Every change
must keep it fast and light, check this before anything else:
- No new request per media when the listing already holds the value. When one is unavoidable, it is done once and
  cached (metadata cache), never repeated at each refresh. Ask the smallest answer (no `append_to_response` extras, but the age ratings when `age_countries` asks for them).
- Never open, probe or parse the media files themselves (no ffprobe on a refresh).
- No heavy dependency, no background work that runs when nobody watches. ffmpeg only while a player plays.
- Memory: lists are built once per refresh and replaced, no copy per viewer. Stream, do not load whole bodies.
- A first start with an empty cache must stay usable: requests go through the limiter, viewers first.

## Commands

```
uv sync                                   # install (dev group included)
uv run pytest                             # unit tests, no network
uv run pytest -m network                  # live tests, need TMDB_API_KEY / XTREAM_URI / XTREAM_USERNAME / XTREAM_PASSWORD
uv run ruff check xtreamhub tests         # lint, must stay clean
uv run python -m xtreamhub -config config/<your>.yaml [-dump]
docker build . -t xtreamhub:latest
```

Library: `cd xtreamcodeserver && uv run --extra dev pytest xtreamcodeserver/tests`.

## Rules

Threads and data
- Only the event loop thread calls `group.refresh()` and publishes (`Application._on_events`). `refresh()` never uses the network.
- Shared lists are replaced, never modified in place.
- A refresh that fails raises `ProviderError` / `XMLTVProviderError`: the previous data stays published.
- Never change how entry names or ids are built without asking: players keep their favourites by id.

Network
- Every outgoing request to a provider goes through `utils/httpclient.HTTPClient` with the provider's `ConnectionLimiter`,
  every provider stream is wrapped with `streams.limit_stream`. Viewers are never refused, background work waits.
- Never log or raise a URL that holds credentials: use `utils/redact.redact_url`. Do not log the text of a `requests`
  exception (it holds the URL), log its type.

Code
- Every behaviour change comes with a test in `tests/` that runs without network. Tests that need credentials read
  environment variables and carry `@pytest.mark.network`.
- Time a step for a log with `utils/stopwatch.Stopwatch` (`f"... in {watch}"`), never with manual `time.monotonic()` subtractions.
- A new option goes in `config.py`, then `admin/configfile.py` (allowed keys) and `FIELDS` or `SETTINGS` of `admin/static/app.js`. A renamed
  one is refused with an error that tells the new name (`_Section.refuse_former_name`), no compatibility code.
- The administration never answers a secret (`SECRET` stands for it), and its page sets text only, never HTML.
- Do not move: `filters.py` and `RotatingFileHandler` (configuration files name them), `assets/refresh.png` (players load it
  from the main branch).

Repository
- It is public (github.com/o0Zz/XtreamHub). Never commit credentials, provider URLs, private configs or `TODO.txt`. Test data is
  synthetic: no real playlist, provider host, private IP or personal domain. Use `provider.example.org`, `user` / `pass`.
- Every time a task is finished (tests and ruff pass), commit and push it, without asking.
- `xtreamcodeserver/` is a submodule published separately: do not edit it unless asked. It is installed as a copy, after a
  change run `uv sync --reinstall-package xtreamcodeserver`. Commit and push it first, then the parent with the new pointer.
- Docs follow every change of behaviour or option, each fact in one place: README.md presents the project to new users,
  `docs/configuration.md`, `administration.md` and `deployment.md` are for users, `docs/architecture.md` for developers.

## Releases

- Application: tag `v1.2.3`, publishes the Docker image. Library: tag `1.2.3` in the submodule, before the application.
- The library version comes from git (setuptools-scm) and is answered in `server_info.version`. The Docker build takes the
  `XTREAMCODESERVER_VERSION` argument, else `.git/modules/xtreamcodeserver`, else `0.0.0`.

## c411

- The listing reads `/api/torrents` (the JSON API of the web site) with the API key as a Bearer token. This works, but the site
  only documents the key for Torznab and `/api/user/profile`: Torznab is the fallback if it stops working.
- The .torrent comes from the Torznab link (`api?t=get`, key in the URL, redacted by `HTTPClient`).
