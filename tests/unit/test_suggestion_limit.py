"""At most ``PORTORIUM_SUGGEST_PER_MINUTE`` suggestions per officer and minute, per process."""

from __future__ import annotations

import threading

from portorium.inspections.throttle import PerMinute


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_an_officer_may_ask_up_to_the_limit_in_any_minute() -> None:
    clock = _Clock()
    limit = PerMinute(2, clock)

    first, second, third = (limit.take("officer-flo") for _ in range(3))

    assert (first, second) == (None, None)
    assert third == 60.0


def test_the_window_slides_and_says_how_long_to_wait() -> None:
    clock = _Clock()
    limit = PerMinute(2, clock)
    limit.take("officer-flo")
    clock.now += 45
    limit.take("officer-flo")

    clock.now += 10
    refused = limit.take("officer-flo")
    clock.now += 5
    allowed = limit.take("officer-flo")

    assert refused == 5.0
    assert allowed is None


def test_each_officer_has_their_own_limit() -> None:
    limit = PerMinute(1, _Clock())

    assert (limit.take("officer-flo"), limit.take("officer-gus")) == (None, None)
    assert limit.take("officer-flo") is not None


def test_a_refused_request_does_not_count() -> None:
    clock = _Clock()
    limit = PerMinute(1, clock)
    limit.take("officer-flo")
    for _ in range(5):
        limit.take("officer-flo")

    clock.now += 60

    assert limit.take("officer-flo") is None


def test_officers_who_stopped_asking_are_forgotten() -> None:
    clock = _Clock()
    limit = PerMinute(1, clock)
    limit.take("officer-flo")
    clock.now += 61

    limit.take("officer-gus")

    assert limit.tracked() == 1


def test_concurrent_requests_never_exceed_the_limit() -> None:
    limit = PerMinute(10, _Clock())
    granted: list[bool] = []

    def ask() -> None:
        granted.append(limit.take("officer-flo") is None)

    threads = [threading.Thread(target=ask) for _ in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert granted.count(True) == 10
