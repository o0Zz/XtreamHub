"""Test doubles shared by the unit tests (no network, no filesystem)."""
import json
import urllib.parse

from xtreamhub.media import MediaBase, MediaMetadata, MediaType
from xtreamhub.utils.httpclient import HTTPError


class FakeHTTPClient:
    """Answers from `routes`: (path, action or None) -> body (str, or anything JSON serializable) or an HTTPError to raise."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.requests = []
        self.headers = []  # headers of each request, same order as `requests`

    def get_text(self, url, limiter=None, should_abort=None, timeout_seconds=30, headers=None, log_level=None):
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        self.requests.append((parts.path, query, limiter))
        self.headers.append(headers)

        answer = self.routes.get((parts.path, query.get("action")), HTTPError(f"GET {parts.path}: HTTP status 404", 404))
        if callable(answer):
            answer = answer(query)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    def get_bytes(self, url, limiter=None, should_abort=None, timeout_seconds=30, headers=None, log_level=None):
        return self.get_text(url, limiter, should_abort, timeout_seconds, headers).encode("utf-8")

    def get_json(self, url, limiter=None, should_abort=None, timeout_seconds=30, headers=None, log_level=None):
        try:
            return json.loads(self.get_text(url, limiter, should_abort, timeout_seconds, headers))
        except ValueError:
            raise HTTPError("not JSON") from None

    def close(self):
        pass


class FakeStream:
    def __init__(self, uri="http://provider.example.org/stream", available=True):
        self.uri = uri
        self.available = available
        self.is_available_calls = 0

    def clone(self):
        return self

    def get_uri(self):
        return self.uri

    def is_available(self):
        self.is_available_calls += 1
        return self.available


class FakeProvider:
    def __init__(self, name="provider", media_list=None, expiration_date=None):
        self.name = name
        self.media_list = media_list or []
        self.expiration_date = expiration_date
        self.force_refresh_calls = 0

    def get_name(self):
        return self.name

    def get_media_list(self):
        return self.media_list

    def get_expiration_date(self):
        return self.expiration_date

    def force_refresh(self):
        self.force_refresh_calls += 1


def make_media(filename, media_type=MediaType.Movie, stream=None, **metadata_kwargs):
    return MediaBase(stream or FakeStream(), media_type, MediaMetadata(filename=filename, **metadata_kwargs))
