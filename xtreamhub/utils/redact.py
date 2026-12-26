import re
import urllib.parse

_SECRET_QUERY_KEYS = frozenset(["username", "password", "token", "api_key", "apikey"])

# Xtream Codes stream URLs: /<user>/<pass>/<id>[.ext] optionally prefixed by /live, /movie or /series
_XTREAM_PATH = re.compile(r"^(?P<prefix>/(?:live|movie|series))?/(?P<user>[^/]+)/(?P<password>[^/]+)/(?P<id>\d+(?:\.\w+)?)$")

REDACTED = "***"


def redact_url(url) -> str:
    """Return `url` without the credentials it carries, safe to write in a log file."""
    if not isinstance(url, str) or not url:
        return url

    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return REDACTED

    netloc = parts.netloc
    if "@" in netloc:
        netloc = REDACTED + "@" + netloc.rsplit("@", 1)[1]

    path = parts.path
    match = _XTREAM_PATH.match(path)
    if match:
        path = f"{match.group('prefix') or ''}/{REDACTED}/{REDACTED}/{match.group('id')}"

    query = "&".join(
        f"{key}={REDACTED}" if key.lower() in _SECRET_QUERY_KEYS else (f"{key}={value}" if value else key)
        for key, _, value in (param.partition("=") for param in parts.query.split("&") if param)
    )

    return urllib.parse.urlunsplit((parts.scheme, netloc, path, query, parts.fragment))
