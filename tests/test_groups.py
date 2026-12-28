import threading

from xtreamhub.filters import FilterName, FilterType
from xtreamhub.groups.channels import ChannelGroup
from xtreamhub.groups.movies import MovieGroup
from xtreamhub.media import MediaType
from xtreamhub.orders import OrderName, OrderType
from xtreamhub.streams.limited import LimitedStream
from xtreamhub.utils.connectionlimiter import ConnectionLimiter

from .fakes import FakeProvider, FakeStream, make_media


def test_has_media_provider_only_matches_its_own_providers():
    # Non regression: used to return True for any provider
    mine, other = FakeProvider("mine"), FakeProvider("other")

    movies = MovieGroup([mine], "group", None, None, [])
    channels = ChannelGroup([mine], "group", None, 0)

    assert movies.has_media_provider(mine)
    assert not movies.has_media_provider(other)
    assert channels.has_media_provider(mine)
    assert not channels.has_media_provider(other)


def test_movie_group_filters_and_orders():
    provider = FakeProvider("p", [
        make_media("b.mkv", MediaType.Movie),
        make_media("a.mkv", MediaType.Movie),
        make_media("TF1", MediaType.Live),
        make_media("c.avi", MediaType.Movie),
    ])
    group = MovieGroup([provider], "movies", None, OrderName(OrderType.Asc), [FilterType(["movie"], None), FilterName([r".*\.mkv"], None)])

    group.refresh()

    assert [media.get_metadata().filename for media in group.get_media_list()] == ["a.mkv", "b.mkv"]


def filenames(group):
    return [media.get_metadata().filename for media in group.get_media_list()]


def tf1_provider(fhd_available=False):
    return FakeProvider("p", [
        make_media("FR | TF1 SD", MediaType.Live, FakeStream("http://p/1", available=True)),
        make_media("FR | TF1 FHD", MediaType.Live, FakeStream("http://p/2", available=fhd_available)),
        make_media("FR | TF1 HD", MediaType.Live, FakeStream("http://p/3", available=True)),
        make_media("FR | M6 HD", MediaType.Live, FakeStream("http://p/4", available=True)),
        make_media("TF1 le film.mkv", MediaType.Movie),
    ])


ORDER = OrderName(OrderType.Custom, [".*FHD.*", ".*HD.*", ".*SD.*"])


def test_channel_group_publishes_first_stream_in_order_without_network():
    provider = tf1_provider()
    group = ChannelGroup([provider], "tnt", "TNT", 0)
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)
    group.add_channel("Arte", [FilterName(["ARTE"], None)], ORDER)

    group.refresh()

    assert filenames(group) == ["FR | TF1 FHD"]  # Arte has no stream: not published
    assert all(media.get_stream().is_available_calls == 0 for media in provider.get_media_list())


def test_alive_check_switches_to_first_working_stream_and_notifies():
    changed = []
    group = ChannelGroup([tf1_provider()], "tnt", "TNT", 60, on_changed=changed.append)
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)
    group.add_channel("M6", [FilterName(["M6"], None)], ORDER)
    group.refresh()

    assert group.check_alive() is True
    assert filenames(group) == ["FR | TF1 HD", "FR | M6 HD"]
    assert changed == [group]

    # Nothing new: no notification
    assert group.check_alive() is False
    assert changed == [group]


def test_alive_choice_survives_a_provider_refresh():
    provider = tf1_provider()
    group = ChannelGroup([provider], "tnt", "TNT", 60)
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)
    group.refresh()
    group.check_alive()

    provider.media_list = tf1_provider().media_list  # Same streams, new objects, like a real provider refresh
    group.refresh()

    assert filenames(group) == ["FR | TF1 HD"]
    assert group.get_media_list()[0] in provider.media_list


def test_alive_result_is_dropped_when_group_was_refreshed_meanwhile():
    provider = tf1_provider()
    group = ChannelGroup([provider], "tnt", "TNT", 60)
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)
    group.refresh()

    def refresh_during_check():
        provider.media_list = [make_media("FR | TF1 4K FHD", MediaType.Live, FakeStream("http://p/9"))]
        group.refresh()
        return False

    provider.media_list[1].get_stream().is_available = refresh_during_check

    assert group.check_alive() is False
    assert filenames(group) == ["FR | TF1 4K FHD"]


def test_alive_check_keeps_preferred_stream_when_nothing_works():
    provider = tf1_provider()
    for media in provider.media_list:
        media.get_stream().available = False
    group = ChannelGroup([provider], "tnt", "TNT", 60)
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)
    group.refresh()

    assert group.check_alive() is False
    assert filenames(group) == ["FR | TF1 FHD"]


def test_alive_thread_checks_after_refresh_and_stops():
    done = threading.Event()
    group = ChannelGroup([tf1_provider()], "tnt", "TNT", 3600, on_changed=lambda group: done.set())
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)

    group.start()
    try:
        group.refresh()  # Wakes the thread up: no need to wait for the period
        assert done.wait(10)
        assert filenames(group) == ["FR | TF1 HD"]
    finally:
        group.stop()


def test_alive_check_is_postponed_while_viewers_use_the_provider():
    # Testing a stream takes a connection: with a provider that allows one, it would cut the viewer
    limiter = ConnectionLimiter(1)
    provider = tf1_provider()
    for media in provider.media_list:
        media.m_stream = LimitedStream(media.get_stream(), limiter, alive_check_wait_seconds=0)
    changed = []
    group = ChannelGroup([provider], "tnt", "TNT", 60, on_changed=changed.append)
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)
    group.refresh()

    limiter.acquire_viewer()
    assert group.check_alive() is False
    assert filenames(group) == ["FR | TF1 FHD"]  # Not declared dead: simply not tested
    assert changed == []

    limiter.release_viewer()
    limiter.m_last_viewer_activity = None  # Grace period over
    assert group.check_alive() is True
    assert filenames(group) == ["FR | TF1 HD"]


def test_stream_that_raises_is_dead_and_the_check_goes_on():
    # Non regression: a refused connection raised out of the check and killed the alive thread
    provider = tf1_provider()

    def refused():
        raise ConnectionError("Max retries exceeded with url: http://p/bob/secret/2")

    provider.media_list[1].get_stream().is_available = refused
    group = ChannelGroup([provider], "tnt", "TNT", 60)
    group.add_channel("TF1", [FilterName(["TF1"], None)], ORDER)
    group.add_channel("M6", [FilterName(["M6|TF1 SD"], None)], OrderName(OrderType.Custom, [".*M6.*"]))
    group.refresh()

    assert group.check_alive() is True
    assert filenames(group) == ["FR | TF1 HD", "FR | M6 HD"]
