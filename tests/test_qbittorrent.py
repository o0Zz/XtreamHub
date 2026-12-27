import pytest
import requests

from xtreamhub.torrent import TorrentError, TorrentStatus
from xtreamhub.torrent.qbittorrent import QBittorrentClient


class Response:
    def __init__(self, status_code=200, text="Ok."):
        self.status_code = status_code
        self.text = text


def client_answering(answers, username="admin", password="secret"):
    """answers: path -> list of Response (or exception) given in turn, the last one repeated."""
    client = QBittorrentClient("http://nas:8080/", username, password)
    client.calls = []

    def request(method, url, timeout=None, **kwargs):
        path = url.removeprefix("http://nas:8080")
        client.calls.append((method, path, kwargs))
        queue = answers[path]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    client.m_session.request = request
    return client


def test_login_once_then_ask_and_add():
    client = client_answering({
        "/api/v2/auth/login": [Response(200, "Ok.")],
        "/api/v2/torrents/info": [Response(200, "[]")],
        "/api/v2/torrents/add": [Response(200, "Ok.")],
    })

    assert client.get_status("ABCDEF") is None
    assert client.add(b"d8:announce", "abcdef.torrent") is True

    assert [path for _, path, _ in client.calls] == ["/api/v2/auth/login", "/api/v2/torrents/info", "/api/v2/torrents/add"]
    assert client.calls[0][2]["data"] == {"username": "admin", "password": "secret"}
    assert client.calls[1][2]["params"] == {"hashes": "abcdef"}
    add = client.calls[2][2]
    assert "data" not in add  # Its default folder, no category
    assert add["files"]["torrents"] == ("abcdef.torrent", b"d8:announce", "application/x-bittorrent")


def test_login_of_recent_versions_answers_no_text():
    client = client_answering({"/api/v2/auth/login": [Response(204, "")], "/api/v2/torrents/info": [Response(200, "[]")]})

    assert client.get_status("abc") is None


def test_an_expired_session_is_opened_again():
    client = client_answering({
        "/api/v2/auth/login": [Response(200, "Ok.")],
        "/api/v2/torrents/info": [Response(200, "[]"), Response(403, "Forbidden"), Response(200, '[{"hash": "abc", "progress": 0.5}]')],
    })

    assert client.get_status("abc") is None
    assert client.get_status("abc") == TorrentStatus(progress=0.5)

    assert [path for _, path, _ in client.calls].count("/api/v2/auth/login") == 2


def test_no_login_when_qbittorrent_lets_the_host_in():
    client = client_answering({"/api/v2/torrents/info": [Response(200, "[]")]}, username=None, password=None)

    assert client.get_status("abc") is None
    assert [path for _, path, _ in client.calls] == ["/api/v2/torrents/info"]


@pytest.mark.parametrize("answers, message", [
    ({"/api/v2/auth/login": [Response(200, "Fails.")]}, "refused the login"),
    ({"/api/v2/auth/login": [Response(401, "Unauthorized")]}, "refused the login"),
    ({"/api/v2/auth/login": [Response(403, "")]}, "banned"),
    ({"/api/v2/auth/login": [requests.exceptions.ConnectTimeout("http://nas:8080 password=secret")]}, r"unreachable \(ConnectTimeout\)"),
    ({"/api/v2/auth/login": [Response()], "/api/v2/torrents/add": [Response(200, "Fails.")]}, "refused the torrent"),
    ({"/api/v2/auth/login": [Response()], "/api/v2/torrents/add": [Response(200, '{"success_count": 0, "failure_count": 1}')]}, "refused the torrent"),
    ({"/api/v2/auth/login": [Response()], "/api/v2/torrents/add": [Response(415, "")]}, "HTTP 415"),
])
def test_errors_are_short_and_never_hold_the_password(answers, message):
    client = client_answering(answers)

    with pytest.raises(TorrentError, match=message) as error:
        client.add(b"x", "x.torrent")

    assert "secret" not in str(error.value)


def test_a_torrent_already_there_is_not_an_error():
    client = client_answering({"/api/v2/auth/login": [Response()], "/api/v2/torrents/add": [Response(409, "Conflict")]})

    assert client.add(b"x", "x.torrent") is False


@pytest.mark.parametrize("torrent, expected", [
    ('{"progress": 0.42, "dlspeed": 8500000, "eta": 360, "state": "downloading"}', TorrentStatus(0.42, 8500000, 360)),
    ('{"progress": 0, "dlspeed": 0, "eta": 8640000, "state": "stalledDL"}', TorrentStatus(0.0)),
    ('{"progress": 0.1, "dlspeed": 0, "eta": 8640000, "state": "stoppedDL"}', TorrentStatus(0.1, note="paused")),
    ('{"progress": 1, "dlspeed": 0, "eta": 8640000, "state": "uploading"}', TorrentStatus(1.0)),
])
def test_status(torrent, expected):
    client = client_answering({"/api/v2/torrents/info": [Response(200, f"[{torrent}]")]}, username=None)

    assert client.get_status("abc") == expected


@pytest.mark.parametrize("text", ["<html>", '[{"hash": "abc"}]', '{"a": 1}'])
def test_an_unexpected_status_is_an_error(text):
    client = client_answering({"/api/v2/torrents/info": [Response(200, text)]}, username=None)

    with pytest.raises(TorrentError, match="unexpected answer"):
        client.get_status("abc")
