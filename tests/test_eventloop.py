import threading

from xtreamhub.utils.eventloop import EventLoop


def test_process_pending_batches_events_in_order():
    batches = []
    loop = EventLoop(batches.append)

    assert loop.process_pending() == 0
    loop.post("a")
    loop.post("b")
    assert loop.process_pending() == 2

    assert batches == [["a", "b"]]


def test_handler_never_runs_concurrently_and_gets_every_event():
    received = []
    inside = threading.Lock()
    overlaps = []

    def handler(events):
        if not inside.acquire(blocking=False):
            overlaps.append(events)
            return
        try:
            received.extend(events)
        finally:
            inside.release()

    loop = EventLoop(handler)
    loop.start()
    posters = [threading.Thread(target=lambda base=base: [loop.post(base + index) for index in range(200)]) for base in (0, 1000, 2000, 3000)]
    for poster in posters:
        poster.start()
    for poster in posters:
        poster.join()
    loop.stop()

    assert overlaps == []
    assert sorted(received) == sorted(base + index for base in (0, 1000, 2000, 3000) for index in range(200))


def test_loop_survives_a_failing_handler():
    received = []

    def handler(events):
        if "bad" in events:
            raise RuntimeError("boom")
        received.extend(events)

    loop = EventLoop(handler)
    loop.post("bad")
    assert loop.process_pending() == 1
    loop.post("good")
    loop.process_pending()

    assert received == ["good"]


def test_stop_without_start_does_not_block():
    EventLoop(lambda events: None).stop()
