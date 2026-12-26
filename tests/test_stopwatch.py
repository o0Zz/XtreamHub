import pytest

from xtreamhub.utils.stopwatch import Stopwatch


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_elapsed_and_text_without_laps():
    clock = FakeClock()
    watch = Stopwatch(clock)

    clock.now += 1.234
    assert watch.elapsed() == pytest.approx(1.234)
    assert str(watch) == "1.23 s"


def test_laps_split_the_duration():
    clock = FakeClock()
    watch = Stopwatch(clock)

    clock.now += 7.0
    assert watch.lap("source") == pytest.approx(7.0)
    clock.now += 0.05
    assert watch.lap("filters") == pytest.approx(0.05)
    clock.now += 0.25  # Time after the last lap counts in the total only

    assert str(watch) == "7.30 s (source: 7.00 s, filters: 0.05 s)"


def test_same_lap_name_sums_up():
    clock = FakeClock()
    watch = Stopwatch(clock)

    for _ in range(3):
        clock.now += 1.0
        watch.lap("download")
        clock.now += 0.5
        watch.lap("parsing")

    assert str(watch) == "4.50 s (download: 3.00 s, parsing: 1.50 s)"
