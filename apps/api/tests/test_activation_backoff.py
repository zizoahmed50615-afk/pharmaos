"""REPEATED FAILED ACTIVATIONS COST MORE EACH TIME, AND A GOOD FILE IS NEVER LOCKED OUT.

A flat 5-per-minute window is a rate, not a backoff: it lets a machine try the same wrong thing
7,200 times a day and never costs it more than the wait for the next minute. The wait now grows with
consecutive failures and stops growing at five minutes, because the ordinary case is a pharmacist
trying the wrong file - another branch's, another machine's - and the one who finally gets the right
file must not be locked out of their own trading day by our schedule.

The schedule is its own object so these tests measure the schedule and not the rate limiter that
happens to sit in front of it.
"""

from __future__ import annotations

from pharmaos_api.middleware import (
    ACTIVATION_BACKOFF_SECONDS,
    ActivationBackoff,
    activation_backoff_seconds,
)


def test_the_first_failures_cost_nothing() -> None:
    backoff = ActivationBackoff()
    for i in range(3):
        backoff.record_failure("k", now=100.0 + i)
        assert backoff.wait_remaining("k", now=100.0 + i + 1) == 0


def test_the_fourth_failure_makes_the_next_attempt_wait() -> None:
    backoff = ActivationBackoff()
    for i in range(4):
        backoff.record_failure("k", now=100.0 + i)
    assert backoff.wait_remaining("k", now=104.0) == ACTIVATION_BACKOFF_SECONDS[4]
    assert backoff.failures("k") == 4


def test_the_wait_grows_and_then_stops_growing() -> None:
    backoff = ActivationBackoff()
    for i in range(4):
        backoff.record_failure("k", now=100.0 + i)
    assert activation_backoff_seconds(4) < activation_backoff_seconds(5)
    assert activation_backoff_seconds(6) == activation_backoff_seconds(50), (
        "the schedule must cap: a device that keeps failing waits a bounded time, never forever"
    )
    assert ACTIVATION_BACKOFF_SECONDS[-1] <= 300


def test_the_wait_ends_and_the_next_attempt_is_looked_at() -> None:
    """The property that matters: this delays, it never locks."""
    backoff = ActivationBackoff()
    for i in range(6):
        backoff.record_failure("k", now=100.0 + i)
    wait = backoff.wait_remaining("k", now=106.0)
    assert wait > 0
    assert backoff.wait_remaining("k", now=106.0 + wait) == 0


def test_a_success_clears_the_schedule() -> None:
    backoff = ActivationBackoff()
    for i in range(6):
        backoff.record_failure("k", now=100.0 + i)
    backoff.record_success("k")
    assert backoff.failures("k") == 0
    assert backoff.wait_remaining("k", now=107.0) == 0


def test_two_devices_do_not_share_a_penalty() -> None:
    """Behind the till gateway every till arrives from loopback: the bucket is the address."""
    backoff = ActivationBackoff()
    for i in range(6):
        backoff.record_failure("192.168.1.10", now=100.0 + i)
    assert backoff.wait_remaining("192.168.1.10", now=106.0) > 0
    assert backoff.wait_remaining("192.168.1.11", now=106.0) == 0
