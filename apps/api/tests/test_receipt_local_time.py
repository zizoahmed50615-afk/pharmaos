"""The receipt's clock is the pharmacy's, not the server's.

The defect this pins: a sale rung up at 23:07 in Cairo printed 21:14 on the paper,
because `created_at_display` formatted the stored UTC instant directly. On a
receipt a customer keeps and the Tax Authority can ask for, a time that is two
hours wrong is not cosmetic. It was invisible to every frame the render harness
produced, because the harness supplies that string as a fixture.

The rule, which is the same one the VAT answer settled: ONE instant stored (UTC, and
UTC in the QR payload), Cairo local printed, and the zone read from the IANA database
at render time - never a fixed +02:00/+03:00, because Egypt has moved in and out of
DST inside the last decade and will again.

The printed shape is day-first (DD/MM/YYYY HH:MM), which is what an Egyptian receipt
reads; the tests below assert that shape as well as the zone, because a locally correct
time printed as 2026-12-16 is still a wrong document on paper.

So these tests are chosen to make a fixed-offset implementation FAIL: a winter
instant and a summer instant must print different offsets, and both sides of both
2026 transitions are pinned. A hardcoded offset passes at most half of them.

Expected values below were read from the tz database (`ZoneInfo("Africa/Cairo")`),
not from memory: +02:00 in January, +03:00 in July, spring forward at
2026-04-23T22:00Z (local 23:59 -> 01:00) and fall back at 2026-10-29T21:00Z
(local 23:59 -> 23:00). If Egypt's rules change again, these two lines change and
that is the test doing its job.
"""

import datetime as dt

from pharmaos_api.timeutil import pharmacy_local, receipt_datetime_display


def test_the_printed_time_is_cairo_local_not_utc() -> None:
    """The reported case: 23:07 in Cairo, stored as 21:07Z, printed as 21:14."""
    assert receipt_datetime_display(dt.datetime(2026, 12, 16, 21, 7, tzinfo=dt.UTC)) == (
        "16/12/2026 23:07"
    )


def test_a_fixed_offset_goes_red_in_one_of_the_two_seasons() -> None:
    """Same UTC hour, two seasons: the printed hour must differ by one.

    An implementation using +02:00 prints 22:00 for both and fails the summer line;
    one using +03:00 prints 23:00 for both and fails the winter line.
    """
    winter = dt.datetime(2026, 1, 15, 20, 0, tzinfo=dt.UTC)
    summer = dt.datetime(2026, 7, 15, 20, 0, tzinfo=dt.UTC)
    assert receipt_datetime_display(winter) == "15/01/2026 22:00"
    assert receipt_datetime_display(summer) == "15/07/2026 23:00"


def test_both_dst_transitions_are_read_at_render_time() -> None:
    """The zone is consulted per instant, not once per process."""
    # Spring forward: 23:59 local, then 01:00 local an instant later.
    assert receipt_datetime_display(dt.datetime(2026, 4, 23, 21, 59, tzinfo=dt.UTC)) == (
        "23/04/2026 23:59"
    )
    assert receipt_datetime_display(dt.datetime(2026, 4, 23, 22, 0, tzinfo=dt.UTC)) == (
        "24/04/2026 01:00"
    )
    # Fall back: 23:59 local, then 23:00 local an instant later.
    assert receipt_datetime_display(dt.datetime(2026, 10, 29, 20, 59, tzinfo=dt.UTC)) == (
        "29/10/2026 23:59"
    )
    assert receipt_datetime_display(dt.datetime(2026, 10, 29, 21, 0, tzinfo=dt.UTC)) == (
        "29/10/2026 23:00"
    )


def test_a_naive_timestamp_is_read_as_utc_rather_than_as_local() -> None:
    """Treating a naive value as already-local is the same bug with an extra step."""
    assert receipt_datetime_display(dt.datetime(2026, 12, 16, 21, 7)) == "16/12/2026 23:07"


def test_the_instant_itself_is_unchanged() -> None:
    """Localising is for display only: the stored value keeps its own zone and value."""
    stored = dt.datetime(2026, 12, 16, 21, 7, tzinfo=dt.UTC)
    local = pharmacy_local(stored)
    assert local.utcoffset() == dt.timedelta(hours=2)
    assert local.astimezone(dt.UTC) == stored
    # And the QR payload keeps UTC, which is why it is built from the stored value.
    assert stored.isoformat() == "2026-12-16T21:07:00+00:00"


# --- the device zone disagreeing with the market zone ----------------------------
#
# Printing in the device's zone is right (the business date uses the same setting),
# but a till whose clock was set to UTC would print a legally wrong time and nothing
# would say so. The product reports the difference and never corrects it.


class _Settings:
    def __init__(self, device: str, market: str) -> None:
        self.device_timezone = device
        self.market_timezone = market


def test_no_mismatch_when_the_device_runs_in_the_pharmacy_zone(monkeypatch) -> None:
    import pharmaos_api.timeutil as tu

    monkeypatch.setattr(tu, "get_settings", lambda: _Settings("Africa/Cairo", "Africa/Cairo"))
    assert tu.timezone_mismatch() is None


def test_a_device_zone_that_is_not_the_market_zone_is_reported(monkeypatch) -> None:
    import pharmaos_api.timeutil as tu

    monkeypatch.setattr(tu, "get_settings", lambda: _Settings("UTC", "Africa/Cairo"))
    assert tu.timezone_mismatch() == ("UTC", "Africa/Cairo")


def test_every_receipt_render_warns_when_the_zone_is_wrong(monkeypatch, caplog) -> None:
    """A warning on the render, not on a startup check: the render is what goes on paper."""
    import logging

    import pharmaos_api.timeutil as tu

    monkeypatch.setattr(tu, "get_settings", lambda: _Settings("UTC", "Africa/Cairo"))
    with caplog.at_level(logging.WARNING, logger="pharmaos_api.timeutil"):
        printed = tu.receipt_datetime_display(dt.datetime(2026, 12, 16, 21, 7, tzinfo=dt.UTC))
    # The time follows the DEVICE, which is what the warning is about.
    assert printed == "16/12/2026 21:07"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "UTC" in warnings[0].getMessage()
    assert "Africa/Cairo" in warnings[0].getMessage()


def test_no_warning_when_the_zones_agree(monkeypatch, caplog) -> None:
    import logging

    import pharmaos_api.timeutil as tu

    monkeypatch.setattr(tu, "get_settings", lambda: _Settings("Africa/Cairo", "Africa/Cairo"))
    with caplog.at_level(logging.WARNING, logger="pharmaos_api.timeutil"):
        tu.receipt_datetime_display(dt.datetime(2026, 12, 16, 21, 7, tzinfo=dt.UTC))
    assert [r for r in caplog.records if r.levelno == logging.WARNING] == []
