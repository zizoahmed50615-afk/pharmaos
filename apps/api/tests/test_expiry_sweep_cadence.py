"""The expiry sweep's cadence: WHEN it fires, not only that it fires.

The motivating defect is a pharmacy that never presses the button counting expired
stock as sellable indefinitely. The cadence that answers it has to survive the one
thing every device does: restart. A cadence measured from boot does not - a process
restarted more often than its interval never reaches a sweep at all, and the shorter
the pharmacy's uptime the more certainly it sweeps nothing. So the anchor is the
pharmacy's own day boundary, and the first wait is the time left until it.
"""

import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from pharmaos_api import main, timeutil


def _expected_seconds_to_local_midnight() -> float:
    """Computed here, independently of the helper under test."""
    zone = ZoneInfo("Africa/Cairo")
    now_local = dt.datetime.now(dt.UTC).astimezone(zone)
    midnight = (now_local + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight - now_local).total_seconds()


async def test_first_wait_is_to_the_next_local_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first sleep is the time left in the day, not a whole interval from boot.

    A whole interval from boot is what the task did before this test: a device started
    at 09:12 swept at 09:12 the NEXT day, if it was still up - and a device restarted
    every morning never swept at all.
    """
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await main._expiry_sweep_periodic_task()

    assert waits, "the task slept nowhere: it must wait for the boundary"
    assert waits[0] == pytest.approx(_expected_seconds_to_local_midnight(), abs=120), (
        f"the first wait was {waits[0]:.0f}s; it must be the time left until the "
        "pharmacy's next local midnight, not one interval from boot"
    )


@pytest.mark.parametrize(
    ("now_utc", "expected"),
    [
        # 09:12 in Cairo (UTC+2 in December): 14h48m left in the day.
        ("2026-12-20T07:12:00+00:00", 14 * 3600 + 48 * 60),
        # 23:59:30: thirty seconds.
        ("2026-12-20T21:59:30+00:00", 30),
        # Exactly at the boundary: a whole day, never zero (a zero is a busy loop).
        ("2026-12-19T22:00:00+00:00", 86400),
    ],
)
def test_seconds_until_the_next_local_midnight(now_utc: str, expected: float) -> None:
    moment = dt.datetime.fromisoformat(now_utc)
    assert timeutil.seconds_until_next_local_midnight(moment) == pytest.approx(expected, abs=1)


async def test_a_shorter_interval_stays_the_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    """An operator who asks for a tighter cadence gets one; the default is the boundary."""
    from pharmaos_api.config import Settings, get_settings

    real = get_settings()
    monkeypatch.setattr(
        "pharmaos_api.config.get_settings",
        lambda: Settings(**{**real.model_dump(), "expiry_sweep_seconds": 60}),
    )
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await main._expiry_sweep_periodic_task()
    assert waits and waits[0] == pytest.approx(60, abs=1)
