"""Pharmacy business date (F-012).

Expiry checks, FEFO, document-number day prefixes and day reports all mean the
pharmacy's LOCAL calendar day, never the process clock's UTC date and never a naive
`date.today()` of whatever zone the host happens to be in. `pharmacy_today()` resolves
the day in `Settings.device_timezone` (Africa/Cairo by default, DST included).

If the IANA database is not available (a frozen Windows build without `tzdata`) it
falls back to the OS local clock, which for a device is the pharmacy's local time by
design (the DB session timezone is documented to match the device clock).
"""

import datetime as dt
import logging
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pharmaos_api.config import get_settings

logger = logging.getLogger(__name__)


def pharmacy_today(now: dt.datetime | None = None) -> dt.date:
    """The current pharmacy-local calendar date. `now` is injectable for tests
    (an aware datetime; naive values are taken as UTC)."""
    moment = now if now is not None else dt.datetime.now(dt.UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.UTC)
    try:
        return moment.astimezone(ZoneInfo(get_settings().device_timezone)).date()
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("device timezone unavailable; using the OS local date")
        return moment.astimezone().date()


def pharmacy_zone() -> dt.tzinfo:
    """The pharmacy's zone, resolved once, with the same fallback `pharmacy_today` uses."""
    try:
        return ZoneInfo(get_settings().device_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("device timezone unavailable; using the OS local zone")
        return dt.datetime.now().astimezone().tzinfo or dt.UTC


def pharmacy_day_start(day: dt.date) -> dt.datetime:
    """The INSTANT the pharmacy's calendar day begins, as an aware timestamp.

    A date is not a bound. Comparing a timestamp column with a bare `date` makes the database
    decide where midnight was, and it decides in the SESSION's zone - so the same query means
    a different window on a server running UTC than on one running the pharmacy's own zone.
    Between 22:00 and 24:00 UTC those two disagree by a whole day, which is exactly the two
    hours in which the audit trail dropped the row it had just written. Callers that filter a
    timestamp column by a pharmacy day ask this for the boundary instead.
    """
    return dt.datetime.combine(day, dt.time.min, tzinfo=pharmacy_zone())


def pharmacy_local(moment: dt.datetime) -> dt.datetime:
    """The same INSTANT, in the pharmacy's own zone, resolved from the tz database.

    Anything a person reads off the screen or the paper goes through here. Stored
    timestamps are UTC (the invoice, the QR payload, the e-receipt all keep UTC),
    and the printed receipt showed 21:14 for a sale rung up at 23:07 in Cairo
    because it formatted the stored value directly. A server running in UTC makes
    that look correct in development and two hours wrong at the counter.

    The zone comes from `Settings.device_timezone` (Africa/Cairo by default) and is
    read AT RENDER TIME, never stored as an offset: Egypt has moved in and out of
    DST inside the last decade and will again, so `+02:00` written into code is a
    clock that is wrong for half the year. Naive input is taken as UTC, which is
    what the database hands back; treating it as already-local would be the same
    bug with one more step.
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.UTC)
    try:
        return moment.astimezone(ZoneInfo(get_settings().device_timezone))
    except (ZoneInfoNotFoundError, ValueError):
        # A frozen Windows build without tzdata: the device's own clock IS the
        # pharmacy's local time by design (same fallback as pharmacy_today).
        logger.warning("device timezone unavailable; using the OS local time")
        return moment.astimezone()


#: The receipt's own date-and-time shape, in one place so the paper and the JSON
#: receipt cannot disagree. Local time, no zone suffix, and DAY FIRST: an Egyptian
#: receipt reads 16/12/2026, and an ISO date on paper is a document that looks like a
#: printout of a database rather than a receipt a customer keeps. This was wrong twice
#: over - UTC and ISO - and the second half survived because the product's own render
#: fixture carried a hand-written string in the right format while the server composed
#: the wrong one.
RECEIPT_DATETIME_FORMAT = "%d/%m/%Y %H:%M"


def timezone_mismatch() -> tuple[str, str] | None:
    """(device zone, pharmacy's market zone) when they differ, else None.

    Printing in the DEVICE's zone is the right default: the business date, the daily
    invoice sequence and the Z report all resolve through the same setting, so a
    receipt that disagreed with the day's takings would be the worse defect. But a
    till whose Windows clock is set to UTC is a realistic pharmacy, and in that state
    every receipt carries a legally wrong time and the business date is wrong with it.

    So this reports the difference and nothing else. The product never corrects it:
    a pharmacy that genuinely moved markets should be able to run on its own zone.
    """
    settings = get_settings()
    device = (settings.device_timezone or "").strip()
    market = (getattr(settings, "market_timezone", "") or "").strip()
    if not device or not market or device == market:
        return None
    return device, market


def receipt_datetime_display(moment: dt.datetime) -> str:
    """The sale time as the printed receipt shows it: pharmacy local, from the zone.

    ONE function and THREE call sites - the paper the POS prints
    (services/receipt_service), the JSON receipt the web print path renders
    (routers/pos), and the CLI's own receipt (cli.py) - because before this each of
    them formatted the stored UTC value itself. They could disagree about when the
    same sale happened by construction, and the paper said 21:14 for a sale rung up
    at 23:07 in Cairo.

    Warns on every render when the device zone is not the market zone, because a
    receipt is the document that matters and a wrong time on it is not something the
    operator can notice from the screen they are looking at.
    """
    mismatch = timezone_mismatch()
    if mismatch is not None:
        logger.warning(
            "receipt printed in the device timezone %s, not the pharmacy's %s: the "
            "time and the invoice date on this document follow the device clock",
            mismatch[0],
            mismatch[1],
        )
    return pharmacy_local(moment).strftime(RECEIPT_DATETIME_FORMAT)


def seconds_until_next_local_midnight(now: dt.datetime | None = None) -> float:
    """How long until the pharmacy's next local midnight, in seconds.

    THE BOUNDARY IS THE BUSINESS DAY, so it is the same boundary every other date in
    the product turns on: `pharmacy_today()` rolls over at this instant, a batch whose
    expiry date is yesterday stops being sellable at this instant, and FEFO's
    `expiry_date >= today` flips here. A daily job that fires anywhere else is a job
    that disagrees with the rule it enforces - it quarantines at 09:12 what the sale
    path has refused since 00:00, and the stock number drops under somebody who is
    mid-sale. Midnight is when the pharmacy is shut.

    ALWAYS POSITIVE, NEVER A WHOLE DAY AT THE BOUNDARY: the caller is a `while True`
    loop, and a function that can return 0 turns a daily sweep into a busy loop. Exactly
    at midnight it returns one full day, which is the next boundary and not this one.

    The arithmetic is wall-clock in the device zone, so a DST change inside the coming
    day makes the answer up to an hour out; the loop re-derives it after every fire, so
    the error cannot accumulate. An hour of drift once a year is a cheaper mistake than
    a cadence anchored to whenever the process last started.
    """
    moment = now if now is not None else dt.datetime.now(dt.UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.UTC)
    try:
        zone: ZoneInfo | None = ZoneInfo(get_settings().device_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        zone = None  # same fallback as pharmacy_today: the device clock is local time
    local = moment.astimezone(zone) if zone is not None else moment.astimezone()
    midnight = (local + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1.0, (midnight - local).total_seconds())


def pharmacy_day_bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """[start, end) as UTC instants for one pharmacy-local calendar day.

    A "daily" report that slices on the process clock's UTC date is off by the timezone offset - in
    Cairo that puts the first two hours of the pharmacy's morning into the previous day's file.
    Callers that group by day pass the bounds this returns, so the day they mean is the day the
    pharmacist lived.
    """
    try:
        tz: dt.tzinfo = ZoneInfo(get_settings().device_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("device timezone unavailable; using the OS local day")
        tz = dt.datetime.now().astimezone().tzinfo or dt.UTC
    start = dt.datetime.combine(day, dt.time.min, tzinfo=tz)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time.min, tzinfo=tz)
    return start.astimezone(dt.UTC), end.astimezone(dt.UTC)
