"""The credential-fault backoff: retry, visibly, but never at drain cadence.

A wrong pre-shared key is a human problem. The row must keep retrying so a fixed key heals the
queue by itself, and it must not send bad credentials to ETA's identity service every drain cycle.
These tests pin the schedule that does both.
"""

from __future__ import annotations

from pharmaos_api.services.compliance import eta_adapter as port


def test_the_first_fault_waits_a_minute_not_a_drain_cycle():
    assert port.config_fault_backoff_seconds(1) == 60


def test_the_wait_grows_then_holds_at_an_hour():
    assert port.config_fault_backoff_seconds(2) == 120
    assert port.config_fault_backoff_seconds(3) == 240
    assert port.config_fault_backoff_seconds(6) == 1920
    assert port.config_fault_backoff_seconds(7) == 3600
    assert port.config_fault_backoff_seconds(8) == 3600
    # Never unbounded: a fixed key is picked up within the hour even if nobody runs eta-provision.
    assert port.config_fault_backoff_seconds(500) == 3600


def test_the_schedule_never_goes_backwards_and_never_leaves_the_bounds():
    previous = 0
    for faults in range(0, 40):
        delay = port.config_fault_backoff_seconds(faults)
        assert 60 <= delay <= 3600
        assert delay >= previous
        previous = delay


def test_a_zero_or_negative_count_still_waits_the_minimum():
    """Defensive: a row that somehow has no count yet must not be retried immediately."""
    assert port.config_fault_backoff_seconds(0) == 60
    assert port.config_fault_backoff_seconds(-3) == 60
