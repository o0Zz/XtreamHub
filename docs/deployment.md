# Deployment

## Docker Compose

    services:
      xtreamhub:
        image: ghcr.io/o0zz/xtreamhub:1
        container_name: xtreamhub
        user: "1000:1000"                  # owner of ./xtreamhub and of every file in it
        cap_drop: [ALL]
        security_opt: ["no-new-privileges:true"]
        volumes:
          - ./xtreamhub:/config            # config.yaml and the cache: must be writable
          - /path/to/movies:/media:ro
        ports:
          - 8081:8081                      # players
          - 8082:8082                      # web administration: keep it private
        restart: unless-stopped

The image runs as root unless `user` says otherwise, `PUID` / `PGID` are not read.

It is built for amd64 and arm64 (Raspberry Pi with a 64-bit OS):

- `1`, `1.2`, `1.2.3`, `latest`: releases
- `main`: last commit

## Play torrents while they are downloaded

With a `c411` source that downloads, mount the download folder of qBittorrent in XtreamHub, read-only and **at the same path as in the
qBittorrent container**. When qBittorrent keeps incomplete torrents in another folder, mount that one too.

    services:
      qbittorrent:
        volumes:
          - /nas/downloads:/downloads
      xtreamhub:
        volumes:
          - /nas/downloads:/downloads:ro

The `user` of XtreamHub must be allowed to read the files qBittorrent creates. Both must run on the same machine: a network share
shows the new parts of a file late. When something is missing, the log tells what and the player gets the progress video instead.

## On the internet

- Use long random passwords, and a TLS reverse proxy (Caddy, nginx, traefik) in front: the Xtream Codes protocol puts the
  password in every URL. Set `external_url` to the `https://` address.
- Set `trusted_proxies` to the address or subnet of the reverse proxy. Without it every client seems to have the address of
  the proxy, and one attacker locks everybody out. Clients cannot forge the header it reads.

Settings of `server`, with their default values:

    max_concurrent_connections: 200     # all clients together, 0: unlimited
    request_timeout_seconds: 30         # to receive a request
    max_auth_failures: 10               # failed logins of an address ...
    auth_lockout_seconds: 300           # ... within this delay lock it out for the same delay
    trusted_proxies: []

## Without Docker

Python 3.11 or newer, [uv](https://docs.astral.sh/uv/), and ffmpeg for the progress videos:

    git clone --recursive https://github.com/o0Zz/XtreamHub.git
    cd XtreamHub
    uv sync
    uv run python -m xtreamhub -config config/myconfig.yaml

## Build the image

From a clone made with `--recursive`:

    docker build . -t xtreamhub:latest

A release is a tag: `git tag v1.2.3 && git push origin v1.2.3` publishes the image.
