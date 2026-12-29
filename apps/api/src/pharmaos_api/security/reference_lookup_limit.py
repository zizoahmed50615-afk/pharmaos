"""A limit on prescription-reference lookups, per user, per window.

WHY A REFERENCE LOOKUP NEEDS A LIMIT AT ALL. The reference is what a cashier types from the paper,
so it has to be short enough to read out and type. A short, structured number is exactly what an
enumeration attack eats: call the lookup with RX-20261230-0001, -0002, ... and every answer tells
you whether that paper exists, and a 200 answers with the patient's name. The reference itself now
carries a random check group (prescription_service), which makes a guess cost about a million
tries per number - and this is what makes a million tries impossible in a shift.

EVERY ATTEMPT COUNTS, not only the failures: the thing being limited is the SEARCH, not a wrong
password. A correct lookup is cheap for the pharmacy and a thousand of them in a minute from one
user is a machine reading the register.

PROCESS-LOCAL, and that is a real limit - the same one `password_attempts` states: the window lives
in this process's memory, so a multi-worker deployment would allow the cap per worker. This product
runs one process per pharmacy device, and a database row written on every attempt is a bigger
change than the risk warrants. Said here so the next reader does not assume a guarantee this does
not give.
"""

from __future__ import annotations

import time
import uuid
from collections import deque

#: How long an attempt counts for, and how many fit in that window.
LOOKUP_WINDOW_SECONDS = 60
LOOKUP_CAP = 20

_attempts: dict[uuid.UUID, deque[float]] = {}


def _prune(bucket: deque[float], now: float) -> None:
    while bucket and now - bucket[0] > LOOKUP_WINDOW_SECONDS:
        bucket.popleft()


def too_many(user_id: uuid.UUID, *, now: float | None = None) -> bool:
    moment = time.monotonic() if now is None else now
    bucket = _attempts.get(user_id)
    if bucket is None:
        return False
    _prune(bucket, moment)
    return len(bucket) >= LOOKUP_CAP


def record(user_id: uuid.UUID, *, now: float | None = None) -> None:
    moment = time.monotonic() if now is None else now
    bucket = _attempts.setdefault(user_id, deque())
    _prune(bucket, moment)
    bucket.append(moment)


def reset() -> None:
    """Test hook: drop every window."""
    _attempts.clear()
