# Web administration

Runs on its own port when the configuration has an `admin` section:

    admin:
        bind_port: 8082
        # trusted_proxies: ["172.22.0.0/16"]   # subnet of the reverse proxy
        users:
          - username: "admin"
            password_hash: "scrypt$..."

The hash is printed by:

    docker run -it --rm ghcr.io/o0zz/xtreamhub:1 python -m xtreamhub -hash-password

`config/example.yaml` comes with the password `admin`: change it in "My account" before anything else.

**Keep this port private**: local network, VPN, or a reverse proxy that filters the addresses. It uses plain HTTP by itself.

## What it does

- Status: who is watching what, with a button to disconnect. The same user on the same address is then refused for one minute,
  else the player reconnects at once. To keep someone out, disable the user.
- Users, providers, groups, covers, torrent client and timezone.
- Changes on users are applied at once. The others wait for "Restart now", which cuts the streams for a few seconds.
- Thumbnails, "Clear the cache": forgets the posters, synopses and ages that were found and searches them all again, which can take
  several minutes. The media stay available meanwhile. A refresh alone uses what is in the cache.
- Passwords and API keys are never shown, only replaced.
- Ports, logger and cache path are only edited by hand. Lost password: replace `password_hash` by hand.

`config.yaml` stays the only place where the configuration is, and you can still edit it. Your comments are kept and the
previous version goes to `config.yaml.bak`. Nothing is saved when the result is not valid or when the file changed meanwhile.

## Rights of a user

Also available by hand in `server.credentials`:

    - username: "kid"
      password: "a-long-random-password"
      max_connections: 1              # streams at the same time, 5 when not set, 0: unlimited
      enable: true                    # false: refused
      expiration_date: 2027-06-30     # last day, in global.timezone_seconds
      groups: [ "local_movies" ]      # only these groups, not set: all of them
