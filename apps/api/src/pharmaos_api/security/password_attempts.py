"""A limit on FAILED password attempts at an endpoint that re-verifies a password.

Why this exists, and why it is not the login limiter. `LoginRateLimitMiddleware` counts REQUESTS
on a few paths, which is right for a sign-in form: every attempt there is a credential guess. A
re-verification endpoint is different - the same person may legitimately confirm several actions in
a row, and rate-limiting a correct password would punish the person who is doing the right thing.
So this counts FAILURES only: a correct password clears the window and is never refused, a wrong
one accumulates, and the endpoint answers "too many failed attempts" after a handful in a short
window.

The failure that makes this necessary: an endpoint that verifies a password against a hash is a
credential-stuffing surface whatever its purpose, and "the purpose is admin work" is not a defence.

PROCESS-LOCAL, and that is a real limit: the window lives in this process's memory, so a
multi-worker deployment would allow the cap per worker rather than per user. This product runs one
process per pharmacy server, and the alternative - a database row written on every failure that
must survive the request's rollback - is a bigger change than the risk warrants tonight. Said here
so the next reader does not assume a guarantee this does not give.
"""

from __future__ import annotations

import time
import uuid
from collections import deque

#: How long a failure counts for, and how many fit in that window.
FAILURE_WINDOW_SECONDS = 300
FAILURE_CAP = 5

_failures: dict[uuid.UUID, deque[float]] = {}


def _prune(bucket: deque[float], now: float) -> None:
    while bucket and now - bucket[0] > FAILURE_WINDOW_SECONDS:
        bucket.popleft()


def too_many_failures(user_id: uuid.UUID, *, now: float | None = None) -> bool:
    moment = time.monotonic() if now is None else now
    bucket = _failures.get(user_id)
    if bucket is None:
        return False
    _prune(bucket, moment)
    return len(bucket) >= FAILURE_CAP


def record_failure(user_id: uuid.UUID, *, now: float | None = None) -> None:
    moment = time.monotonic() if now is None else now
    bucket = _failures.setdefault(user_id, deque())
    _prune(bucket, moment)
    bucket.append(moment)


def clear(user_id: uuid.UUID) -> None:
    """A correct password clears the window: the person proved who they are."""
    _failures.pop(user_id, None)


def reset() -> None:
    """Test hook: drop every window."""
    _failures.clear()
