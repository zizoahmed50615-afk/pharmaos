"""The correction window: how a device whose clock came back may sell again, and how rarely.

THE DEFECT THIS ANSWERS, measured 2026-12-27. The licence ladder reads `effective = max(now, mark)`
and every boot folds its own clock into the mark, so one wrong clock - a dead CMOS battery, a failed
time sync, a year typed once - puts the mark past the licence term. After that the device is
`clock_ahead` on every boot and the only cure is a licence file issued at or after the last
activation, which can be a day. A pharmacy is dark for a day because a battery died.

WHY THERE IS NO FREE CURE. Any rule that lets a corrected clock sell again also lets a pharmacy sell
past the term: set the clock forward (a boot that gains nothing), set it back, sell on the old date,
repeat. The fold is exactly what makes the second step detectable, so the cure has to be paid for
somewhere other than the fold. The price is this budget: 72 hours of selling, granted at most once
per rolling 365 days, so a device that farms the past gets under 1% of the year and a device that
had a fault gets its week back.

THE BUDGET IS COUNTED FROM THE CHAIN, NOT FROM A STATE ROW. A row is the thing a restore rewrites -
the device-mismatch window taught that on the same day - and the chain is the record that fails to
verify when a row is removed. Each grant appends one `clock_correction` event, and this module reads
those instants back.

WHAT THIS MODULE DECIDES, and nothing else: whether a grant is allowed now, and whether a window is
open now. Wiring it to the status surface, the warning strip and the boot path is a separate step,
deliberately, so the rule can be tested without a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

#: How long the till sells after a correction. 72 hours because the fault is ordinary - a battery, a
#: failed sync, a wrong date typed once - and a pharmacy dark for a day in its first paid week costs
#: a refund and a year of support.
WINDOW = timedelta(hours=72)

#: How rarely a device may do this. One window per rolling year: a copier gets under 1% of the year
#: rather than a window it can farm.
BUDGET = timedelta(days=365)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Correction:
    """One granted window, as the chain recorded it."""

    granted_at: datetime
    ends_at: datetime


def _grants(corrections: list[datetime]) -> list[datetime]:
    return sorted(_utc(c) for c in corrections)


def open_window(corrections: list[datetime], now: datetime) -> Correction | None:
    """The window that is open at `now`, or None.

    Only the most recent grant can be open, because a grant inside the budget is refused while any
    window it made is still running, and a window is 72 hours against a 365-day budget.
    """
    moment = _utc(now)
    grants = _grants(corrections)
    if not grants:
        return None
    granted = grants[-1]
    ends = granted + WINDOW
    if granted <= moment < ends:
        return Correction(granted_at=granted, ends_at=ends)
    return None


def budget_spent(corrections: list[datetime], now: datetime) -> bool:
    """Has a correction been granted inside the rolling budget that ends at `now`?"""
    moment = _utc(now)
    cutoff = moment - BUDGET
    return any(g >= cutoff for g in _grants(corrections))


def may_grant(corrections: list[datetime], now: datetime) -> tuple[bool, str]:
    """(allowed, why not). The sentence is the one a caller can log or show."""
    running = open_window(corrections, now)
    if running is not None:
        return False, (
            "A correction window is already open until "
            f"{running.ends_at.isoformat()}; there is nothing to grant."
        )
    if budget_spent(corrections, now):
        return False, (
            "This device has already used its correction window inside the last "
            f"{BUDGET.days} days. A new licence file is the way back to selling."
        )
    return True, ""
