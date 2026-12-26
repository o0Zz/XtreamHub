import pytest
import requests

from xtreamhub.utils.connectionlimiter import ConnectionLimiter
from xtreamhub.utils.httpclient import HTTPClient, HTTPError
from xtreamhub.utils.m3u import M3u

from .fakes import FakeHTTPClient


class FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.content = text.encode("utf-8")
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def client_answering(response, calls=None, **kwargs):
    client = HTTPClient(**kwargs)

    def get(url, **get_kwargs):
        if calls is not None:
            calls.append((url, get_kwargs))
        if isinstance(response, Exception):
            raise response
        return response

    client.m_session.get = get
    return client


def test_settings_of_the_configuration_are_applied():
    client = HTTPClient(verify_https=False, proxies={"https": "socks5://127.0.0.1:1080"})

    assert client.m_session.verify is False
    assert client.m_session.proxies["https"] == "socks5://127.0.0.1:1080"
    client.close()


def test_get_text_and_json():
    calls = []
    client = client_answering(FakeResponse(200, '{"a": 1}'), calls)

    assert client.get_text("http://host/x", timeout_seconds=5) == '{"a": 1}'
    assert client.get_json("http://host/x") == {"a": 1}
    assert calls[0] == ("http://host/x", {"timeout": 5, "stream": True, "headers": None})

    client.get_text("http://host/x", headers={"Cookie": "session=abc"})
    assert calls[2][1]["headers"] == {"Cookie": "session=abc"}


@pytest.mark.parametrize("response, message, status_code", [
    (FakeResponse(404), "HTTP status 404", 404),
    (requests.exceptions.ReadTimeout("http://host/x?password=secret timed out"), "ReadTimeout", None),
])
def test_errors(response, message, status_code):
    with pytest.raises(HTTPError) as error:
        client_answering(response).get_text("http://host/x?password=secret")

    assert message in str(error.value)
    assert error.value.status_code == status_code
    assert "secret" not in str(error.value)


def test_get_bytes_keeps_a_binary_body_intact():
    response = FakeResponse(200)
    response.content = b"d8:announce\xff\xfe"

    assert client_answering(response).get_bytes("http://host/x.torrent") == b"d8:announce\xff\xfe"


def test_not_json():
    with pytest.raises(HTTPError, match="not JSON"):
        client_answering(FakeResponse(200, "<html>")).get_json("http://host/x")


def test_request_holds_a_background_connection_of_the_limiter():
    limiter = ConnectionLimiter(1)
    usage = []
    client = client_answering(FakeResponse(200, "ok"))
    get = client.m_session.get
    client.m_session.get = lambda url, **kwargs: (usage.append(limiter.get_usage()), get(url, **kwargs))[1]

    assert client.get_text("http://host/x", limiter) == "ok"

    assert usage == [(0, 1)]
    assert limiter.get_usage() == (0, 0)


def test_request_waits_for_viewers_and_can_be_aborted():
    limiter = ConnectionLimiter(1)
    limiter.acquire_viewer()
    calls = []

    with pytest.raises(HTTPError, match="aborted"):
        client_answering(FakeResponse(200, "ok"), calls).get_text("http://host/x", limiter, should_abort=lambda: True)

    assert calls == []  # The provider was never contacted


def test_m3u_is_downloaded_through_the_http_client():
    http_client = FakeHTTPClient({("/list.m3u", None): "#EXTM3U\n#EXTINF:-1 tvg-name=\"TF1\",TF1\nhttp://host/1\n"})
    m3u = M3u()

    assert m3u.load("http://host/list.m3u", http_client, "the limiter")
    assert [entry.get_name() for entry in m3u.get_entries()] == ["TF1"]
    assert http_client.requests[0][2] == "the limiter"

    assert not M3u().load("http://host/missing.m3u", http_client)
    assert not M3u().load("/nowhere/missing.m3u")
    with pytest.raises(ValueError):
        M3u().load("http://host/list.m3u")


def test_m3u_entries_are_not_shared_between_instances():
    # Non regression: the default list was a mutable default argument
    first = M3u()
    first.get_entries().append("x")

    assert M3u().get_entries() == []


def test_one_log_line_tells_where_the_time_of_a_request_went(caplog):
    with caplog.at_level("INFO"):
        client_answering(FakeResponse(200, '{"a": 1}')).get_json("http://host/x?username=bob&password=secret")

    assert "8 bytes (not compressed), waited 0.00 s for a connection, received in " in caplog.text
    assert all(step in caplog.text for step in ("server: ", "download: ", "decode: ", "JSON parsed in "))
    assert "secret" not in caplog.text
