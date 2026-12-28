# XtreamHub

**All your channels, movies and series. One clean catalog. Every screen.**

Your IPTV provider sends thousands of channels: duplicates, dead streams, categories nobody watches. Your own movies sit
on a disk, in another app. XtreamHub merges it all, keeps what you want, and serves it to the IPTV player you already use.

![Web administration](assets/admin.png)

## Why XtreamHub

- **Everything in one place.** Xtream Codes providers, m3u playlists, local folders and torrents become a single provider.
- **Only what you watch.** Filter by name, category, genre or year. Order by name, rating or year.
- **The best stream, automatically.** FHD before HD before SD, and a dead stream is replaced by one that works.
- **A library that looks good.** Covers, synopsis, ratings and cast, from TMDb or IMDb.
- **Made to share.** One account per person: allowed groups, expiration date, simultaneous streams.
- **Simple to run.** See who is watching, manage users and sources from a web page. One readable YAML file behind it.
- **Light.** About 140 MB of memory for 9,000 media on a Raspberry Pi 5. No database server, no transcoding of your streams.

Works with players that speak Xtream Codes, such as TiviMate or IPTV Smarters, on TV, phone or computer.

## Start in two minutes

```
mkdir xtreamhub
curl -o xtreamhub/config.yaml https://raw.githubusercontent.com/o0Zz/XtreamHub/main/config/example.yaml
```

Put your sources and a password for your player in `xtreamhub/config.yaml`, then:

```
docker run -d --name xtreamhub --restart unless-stopped --user "$(id -u):$(id -g)" \
  -v "$PWD/xtreamhub:/config" -v /path/to/movies:/media:ro \
  -p 8081:8081 -p 8082:8082 ghcr.io/o0zz/xtreamhub:1
```

- **Your player:** Xtream Codes login, server `http://<address>:8081`, with the username and password of the file.
- **Web administration:** `http://<address>:8082`, `admin` / `admin`. Change this password first, and keep this port off the internet.

## Go further

- [Configuration](docs/configuration.md): sources, filters, channels, covers, torrents
- [Web administration](docs/administration.md): users and their rights
- [Deployment](docs/deployment.md): Docker Compose, HTTPS, security, running without Docker
- [Architecture](docs/architecture.md): how it works inside, for developers

XtreamHub comes without any channel or movie: bring your own sources, and only those you have the right to use.

[MIT License](LICENSE)
