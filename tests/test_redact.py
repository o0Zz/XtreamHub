import logging

import pytest
import requests

from xtreamhub.utils import httpclient
from xtreamhub.utils.redact import redact_url


@pytest.mark.parametrize("url, expected", [
    ("http://host:8080/player_api.php?username=bob&password=secret&action=get_vod_streams", "http://host:8080/player_api.php?username=***&password=***&action=get_vod_streams"),
    ("http://host:8080/get.php?username=bob&password=secret&type=m3u_plus&output=ts", "http://host:8080/get.php?username=***&password=***&type=m3u_plus&output=ts"),
    ("http://host:8080/live/bob/secret/1234.ts", "http://host:8080/live/***/***/1234.ts"),
    ("http://host:8080/movie/bob/secret/1234.mkv", "http://host:8080/movie/***/***/1234.mkv"),
    ("http://host:8080/bob/secret/1234", "http://host:8080/***/***/1234"),
    ("http://bob:secret@host/playlist.m3u", "http://***@host/playlist.m3u"),
    ("https://image.tmdb.org/t/p/w500/poster.jpg", "https://image.tmdb.org/t/p/w500/poster.jpg"),
    ("/media/movies/film.mkv", "/media/movies/film.mkv"),
    ("", ""),
    (None, None),
])
def test_redact_url(url, expected):
    assert redact_url(url) == expected


def test_http_client_never_reveals_credentials(caplog):
    client = httpclient.HTTPClient()

    def fail(url, **kwargs):
        raise requests.exceptions.ConnectionError(f"Max retries exceeded with url: {url}")

    client.m_session.get = fail

    with caplog.at_level(logging.DEBUG), pytest.raises(httpclient.HTTPError) as error:
        client.get_text("http://host/player_api.php?username=bob&password=secret")

    for text in (caplog.text, str(error.value)):
        assert "secret" not in text
        assert "bob" not in text
    assert "player_api.php" in str(error.value)
