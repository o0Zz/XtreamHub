import datetime
import os

import pytest

from xtreamhub.epg.parser import parse_datetime, parse_xmltv
from xtreamhub.epg.provider import XMLTVProviderError, XMLTVProviderXTreamCode
from xtreamhub.utils.httpclient import HTTPClient, HTTPError

from .fakes import FakeHTTPClient

XMLTV = """<?xml version="1.0" encoding="utf-8" ?>
<tv generator-info-name="test">
  <channel id="tf1.fr"><display-name>TF1</display-name><icon src="http://logo/tf1.png" /></channel>
  <channel id=""><display-name>No id</display-name></channel>
  <programme start="20260101200000 +0100" stop="20260101210000 +0100" channel="tf1.fr"><title>Journal</title><desc>Les infos</desc></programme>
  <programme start="20260101210000 +0100" stop="20260101223000 +0100" channel="tf1.fr"><title>Film</title></programme>
  <programme start="not a date" stop="20260101223000 +0100" channel="tf1.fr"><title>Broken</title></programme>
  <programme start="20260101200000 +0100" stop="20260101210000 +0100" channel="unknown.fr"><title>Nowhere</title></programme>
</tv>
"""


@pytest.mark.parametrize("text, expected", [
    ("20260101200000 +0100", datetime.datetime(2026, 1, 1, 20, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))),
    ("20260101200000 +0000", datetime.datetime(2026, 1, 1, 20, 0, tzinfo=datetime.UTC)),
    # Non regression: the sign was read at the wrong position, negative offsets were taken as positive
    ("20260101200000 -0530", datetime.datetime(2026, 1, 1, 20, 0, tzinfo=datetime.timezone(-datetime.timedelta(hours=5, minutes=30)))),
    ("20260101200000", datetime.datetime(2026, 1, 1, 20, 0, tzinfo=datetime.UTC)),
])
def test_parse_datetime(text, expected):
    parsed = parse_datetime(text)

    assert parsed == expected
    assert parsed.utcoffset() == expected.utcoffset()


def test_parse_xmltv():
    channels = parse_xmltv(XMLTV)

    assert list(channels) == ["tf1.fr"]
    channel = channels["tf1.fr"]
    assert channel.display_name == "TF1"
    assert channel.icon == "http://logo/tf1.png"
    assert [programme.title for programme in channel.programmes] == ["Journal", "Film"]
    assert channel.programmes[0].desc == "Les infos"
    assert channel.programmes[0].datetime_start.utcoffset() == datetime.timedelta(hours=1)


def test_override_timezone_keeps_the_hours():
    paris_summer = datetime.timezone(datetime.timedelta(hours=2))

    start = parse_xmltv(XMLTV, paris_summer)["tf1.fr"].programmes[0].datetime_start

    assert (start.hour, start.utcoffset()) == (20, datetime.timedelta(hours=2))


def test_provider_downloads_with_credentials_and_notifies():
    done = []
    http_client = FakeHTTPClient({("/xmltv.php", None): XMLTV})
    provider = XMLTVProviderXTreamCode("epg", "http://provider:8080/", "bob", "p&ss", None, done.append, http_client, limiter="the limiter")

    provider.refresh()

    assert provider.get_channel_count() == 1
    assert list(provider.take_xmltv_channel_list()) == ["tf1.fr"]
    assert provider.take_xmltv_channel_list() is None  # Not kept twice in memory
    assert provider.get_channel_count() == 1
    assert done == [provider]
    assert http_client.requests == [("/xmltv.php", {"username": "bob", "password": "p&ss"}, "the limiter")]


@pytest.mark.parametrize("answer", [HTTPError("HTTP status 500", 500), "<tv><channel"])
def test_failed_refresh_keeps_previous_epg(answer):
    http_client = FakeHTTPClient({("/xmltv.php", None): XMLTV})
    provider = XMLTVProviderXTreamCode("epg", "http://provider:8080", "bob", "secret", None, None, http_client)
    provider.refresh()

    http_client.routes[("/xmltv.php", None)] = answer
    with pytest.raises(XMLTVProviderError):
        provider.refresh()

    assert list(provider.take_xmltv_channel_list()) == ["tf1.fr"]


# Needs a real provider: XTREAM_URI=... XTREAM_USERNAME=... XTREAM_PASSWORD=... pytest -m network
@pytest.mark.network
def test_xmltv_load_from_a_real_server():
    provider = XMLTVProviderXTreamCode("xmltv", os.environ["XTREAM_URI"], os.environ["XTREAM_USERNAME"], os.environ["XTREAM_PASSWORD"],
                                       refresh_period_seconds=60, onrefresh_done_cb=None, http_client=HTTPClient(verify_https=False))

    assert len(provider._reload()) > 0
