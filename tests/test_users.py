import copy
import datetime

import pytest

from tests.test_app import application, names  # noqa: F401 (fixture)
from tests.test_config import MINIMAL
from xtreamcodeserver import XTreamCodeType
from xtreamhub.config import ConfigError, CredentialConfig, parse_config
from xtreamhub.server.credentials import ExpiringCredentialsProvider
from xtreamhub.utils.passwordhash import hash_password, is_password_hash, verify_password

UTC = datetime.UTC


def with_user(**rights):
    data = copy.deepcopy(MINIMAL)
    data["http_proxy_server"]["credentials"][0].update(rights)
    return data


def test_user_rights_defaults():
    [user] = parse_config(MINIMAL).server.credentials
    assert (user.enable, user.expiration_date, user.groups) == (True, None, None)


@pytest.mark.parametrize("value", [datetime.date(2027, 6, 30), "2027-06-30"])
def test_expiration_date(value):
    [user] = parse_config(with_user(expiration_date=value)).server.credentials
    assert user.expiration_date == datetime.date(2027, 6, 30)


@pytest.mark.parametrize(("rights", "message"), [
    ({"expiration_date": "tomorrow"}, "credentials[0].expiration_date"),
    ({"groups": ["nope"]}, "credentials[0].groups[0]: unknown group 'nope'"),
    ({"enable": "yes"}, "credentials[0].enable"),
])
def test_invalid_rights(rights, message):
    with pytest.raises(ConfigError) as error:
        parse_config(with_user(**rights))
    assert message in str(error.value)


def test_duplicated_username():
    data = with_user()
    data["http_proxy_server"]["credentials"] *= 2
    with pytest.raises(ConfigError, match="duplicated username 'alice'"):
        parse_config(data)


def test_admin_section():
    assert parse_config(MINIMAL).admin is None
    data = {**MINIMAL, "admin": {"users": [{"username": "root", "password_hash": hash_password("long password")}]}}
    assert parse_config(data).admin.bind_port == 8082
    data["admin"]["users"][0]["password_hash"] = "long password"
    with pytest.raises(ConfigError, match="password_hash") as error:
        parse_config(data)
    assert "long password" not in str(error.value)


def test_password_hash():
    password_hash = hash_password("s3cret")
    assert is_password_hash(password_hash) and "s3cret" not in password_hash
    assert hash_password("s3cret") != password_hash
    assert verify_password("s3cret", password_hash)
    assert not verify_password("S3cret", password_hash)
    assert not verify_password("s3cret", "s3cret")


class Clock:
    def __init__(self, *args):
        self.value = datetime.datetime(*args, tzinfo=UTC)

    def __call__(self):
        return self.value


def test_expiration_day_is_included_in_the_timezone_of_the_configuration():
    clock = Clock(2027, 6, 30, 21, 59)
    provider = ExpiringCredentialsProvider(datetime.timezone(datetime.timedelta(hours=2)), clock)
    provider.set_users([CredentialConfig("alice", "p", expiration_date=datetime.date(2027, 6, 30))])
    assert provider.get_credentials("alice", "p").is_active(clock())
    clock.value += datetime.timedelta(minutes=2)
    assert not provider.get_credentials("alice", "p").is_active(clock())


def test_reported_date_is_the_earliest_and_the_subscription_refuses_nobody():
    clock = Clock(2027, 1, 1)
    provider = ExpiringCredentialsProvider(now=clock)
    provider.set_users([CredentialConfig("alice", "p", expiration_date=datetime.date(2027, 6, 30)), CredentialConfig("bob", "p")])
    assert provider.get_credentials("bob", "p").get_expiration_date() is None

    subscription = datetime.datetime(2026, 12, 1, tzinfo=UTC)
    provider.set_expiration_date(subscription)
    for username in ("alice", "bob"):
        credentials = provider.get_credentials(username, "p")
        assert credentials.get_expiration_date() == subscription
        assert credentials.is_active(clock())


def test_users_are_replaced():
    provider = ExpiringCredentialsProvider()
    provider.set_users([CredentialConfig("alice", "p"), CredentialConfig("bob", "p")])
    provider.set_users([CredentialConfig("bob", "new", enable=False)])
    assert provider.get_credentials("alice", "p") is None
    assert provider.get_credentials("bob", "p") is None
    assert not provider.get_credentials("bob", "new").is_active(datetime.datetime.now(UTC))


def names_for(application, username, category_type):  # noqa: F811
    return sorted(entry.get_name() for entry in application.m_entry_provider.for_user(username).get_entries(category_type))


def test_restricted_user_only_sees_its_groups(application):  # noqa: F811
    for provider in application.m_media_providers.values():
        provider.refresh()
    application.m_event_loop.process_pending()

    application.apply_users((CredentialConfig("alice", "secret"), CredentialConfig("kid", "p", groups=("films",)), CredentialConfig("none", "p", groups=())))
    # Until the catalog is published such a user sees nothing, never everything
    assert names_for(application, "kid", XTreamCodeType.VOD) == []
    application.m_event_loop.process_pending()

    assert names_for(application, "alice", XTreamCodeType.VOD) == ["Big Film 2020", "Local Film 2019.mkv"]
    assert names_for(application, "kid", XTreamCodeType.VOD) == ["Big Film 2020"]
    assert names_for(application, "kid", XTreamCodeType.LIVE) == []
    assert names_for(application, "none", XTreamCodeType.VOD) == []

    # The same media and categories have the same id for everybody
    [film] = application.m_entry_provider.for_user("kid").get_entries(XTreamCodeType.VOD)
    assert application.m_entry_provider.get_entry(film.get_entry_id()).get_name() == film.get_name()
    [category] = application.m_entry_provider.for_user("kid").get_categories(XTreamCodeType.VOD)
    assert category in application.m_entry_provider.get_categories(XTreamCodeType.VOD)


def test_streams_are_cut_only_when_the_rights_shrink(application, monkeypatch):  # noqa: F811
    cut = []
    monkeypatch.setattr(application.m_server, "disconnect_user", cut.append)
    base = [CredentialConfig(name, "p") for name in ("same", "limit", "off", "expired", "password", "groups", "gone")]
    application.apply_users(tuple(base))
    cut.clear()
    application.apply_users((
        CredentialConfig("same", "p"), CredentialConfig("limit", "p", max_connections=1), CredentialConfig("off", "p", enable=False),
        CredentialConfig("expired", "p", expiration_date=datetime.date(2020, 1, 1)), CredentialConfig("password", "new"),
        CredentialConfig("groups", "p", groups=("films",)),
    ))
    assert sorted(cut) == ["expired", "gone", "groups", "off", "password"]


def test_status(application):  # noqa: F811
    application.m_media_providers["playlist"].refresh()
    application.m_event_loop.process_pending()
    status = application.get_status()
    assert status["streams"] == []
    assert {"name": "playlist", "type": "m3u", "count": 3, "ok": None, "refreshed_seconds_ago": None} in status["media_providers"]
    assert {"name": "films", "count": 1} in status["groups"]
    assert not application.refresh_provider("nope")
