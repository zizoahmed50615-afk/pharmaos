"""The correction window's rule, tested without a database.

THE FIRST ARM IS THE ATTACK, because a window that can be farmed is worse than no window: it hands
back the anti-rollback guarantee the licence exists to provide. Clock forward, correct it, sell
inside the window, then correct again on day 366 - and the budget must be zero.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing import clock_correction as cc

NOW = datetime(2026, 12, 27, 21, 0, tzinfo=UTC)


def test_the_attack_is_refused_for_a_whole_year_and_the_budget_then_rolls() -> None:
    """A PER-JUMP ALLOWANCE WOULD PASS EVERY ONE OF THESE. The rolling budget refuses them.

    The attack is the ordinary one: correct the clock, sell for the window, correct again as soon as
    it closes, and repeat - which with a per-jump allowance is a pharmacy that sells past its term
    for ever. The budget makes the second attempt inside the year a refusal, so the most a device
    gets is one 72-hour window per rolling year: under 1% of it.
    """
    granted_at = NOW
    for days in (2, 30, 100, 364):
        allowed, why = cc.may_grant([granted_at], granted_at + timedelta(days=days))
        assert allowed is False, f"day {days} was granted a second window"
        assert "365 days" in why or "already open" in why, why

    # AND THE BUDGET IS A ROLLING ONE, which is the whole reason it is 365 and not a lifetime cap:
    # on day 366 the earlier grant is outside the window and one new correction is allowed.
    allowed, why = cc.may_grant([granted_at], granted_at + timedelta(days=366))
    assert allowed is True, why


def test_ten_corrections_in_ten_days_buy_exactly_one_window() -> None:
    """The farming loop written out: only the first of them may be granted."""
    granted: list = []
    granted_at = NOW
    for days in range(0, 10):
        now = granted_at + timedelta(days=days)
        if cc.may_grant(granted, now)[0]:
            granted.append(now)
    assert granted == [granted_at], f"a per-jump allowance bought {len(granted)} windows"


def test_the_budget_rolls_forward_a_year_after_the_last_grant() -> None:
    """The other direction: the refusal above is about the budget, not about never granting."""
    granted_at = NOW
    allowed, why = cc.may_grant([granted_at], granted_at + timedelta(days=365, hours=1))
    assert allowed is True, why


def test_a_fresh_device_may_grant_one() -> None:
    allowed, why = cc.may_grant([], NOW)
    assert allowed is True, why


def test_the_window_is_seventy_two_hours_and_then_closed() -> None:
    granted_at = NOW
    inside = cc.open_window([granted_at], granted_at + timedelta(hours=71))
    assert inside is not None
    assert inside.ends_at == granted_at + timedelta(hours=72)

    at_the_end = cc.open_window([granted_at], granted_at + timedelta(hours=72))
    assert at_the_end is None, "the window did not close at its end"


def test_a_window_cannot_be_granted_on_top_of_itself() -> None:
    granted_at = NOW
    allowed, why = cc.may_grant([granted_at], granted_at + timedelta(hours=1))
    assert allowed is False
    assert "already open" in why, why


def test_the_numbers_are_the_decided_ones() -> None:
    assert timedelta(hours=72) == cc.WINDOW
    assert timedelta(days=365) == cc.BUDGET


def test_the_window_is_a_status_of_its_own_and_outranks_clock_ahead() -> None:
    """THE WORD, NOT JUST THE RULE. `clock_ahead` says "this device may not sell"; while a window is
    open it may, and a screen, a support call and the middleware all have to be able to say which of
    the three states the device is in. An accusation about the HISTORY still outranks the window.
    """
    from pharmaos_api.licensing.payload import LicensePayloadV1
    from pharmaos_api.licensing.state import decide_status
    from pharmaos_api.licensing.status_words import (
        STATUS_ACTIVE,
        STATUS_CLOCK_AHEAD,
        STATUS_CLOCK_CORRECTION,
        STATUS_VOCABULARY,
    )

    def payload(valid_until):  # noqa: ANN001, ANN202 - a local builder for three literals
        return LicensePayloadV1(
            schema_version=1,
            license_id="LIC-2026-000001",
            customer="صيدلية الاختبار",
            hwid="PHAR-AAAA-BBBB-CCCC-DDDD",
            issued_at=min(NOW - timedelta(days=1), valid_until - timedelta(days=1)),
            valid_until=valid_until,
            kind="subscription",
        )

    live = payload(NOW + timedelta(days=30))
    common = {
        "payload": live,
        "now_utc": NOW,
        "high_water_utc": NOW + timedelta(days=400),
        "tamper": False,
        "key_lost": False,
        "structure_error": False,
    }
    assert decide_status(**common, clock_ahead=True) == STATUS_CLOCK_AHEAD
    assert (
        decide_status(**common, clock_ahead=True, clock_correction=True) == STATUS_CLOCK_CORRECTION
    )
    # The licence's own term is still the ladder's business: a window on an expired licence
    # sells nothing.
    expired = payload(NOW - timedelta(days=400))
    assert (
        decide_status(**{**common, "payload": expired}, clock_ahead=True, clock_correction=True)
        == "read_only"
    )
    # AND AN ACCUSATION OUTRANKS THE WINDOW: with a tamper or a revocation the window does not open
    # at all and the device keeps the clock verdict it already had. (`clock_ahead` outranks `tamper`
    # and `revoked` by the existing rule - a device whose clock disagrees with its own chain is not
    # trusted to say what happened - so the answer is clock_ahead, not the accusation.)
    assert (
        decide_status(**{**common, "tamper": True}, clock_ahead=True, clock_correction=True)
        == STATUS_CLOCK_AHEAD
    )
    assert (
        decide_status(**{**common, "revoked": True}, clock_ahead=True, clock_correction=True)
        == STATUS_CLOCK_AHEAD
    )
    assert STATUS_CLOCK_CORRECTION in STATUS_VOCABULARY
    assert STATUS_ACTIVE in STATUS_VOCABULARY
