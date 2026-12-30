"""In-process maintenance state used by the HTTP gate.

The named/file maintenance lock protects the device across processes. This
companion state closes the gap inside the API process itself: once a long
restore starts, new HTTP requests are rejected instead of racing the cluster
swap.

DECISION (owner, 30 Dec 2026): the gate refuses new requests and does NOT drain
the ones already inside. A drain was considered and refused, and the reason is
worth keeping because a drain looks like kindness: waiting for in-flight work
before the swap turns a truthful 500 into a 200 whose work the restore then
discards anyway. The cashier would be told the sale was recorded and the sale
would be gone. So a request already inside ends with an error, its connection
pointing at the cluster being moved aside, and the operator re-enters that work
after the restore. That is also why a restore belongs outside trading hours: it
ends in-flight work with an error, and those operations must be re-entered once
it has finished.

What the gate does buy is the invariant that no request can straddle the swap:
every connection a request holds points at the old cluster, and the process
rebuilds its pool against the new one afterwards. Do not add a drain here.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

_lock = threading.Lock()
_active = False
_operation = ""


def is_active() -> bool:
    with _lock:
        return _active


def operation_name() -> str:
    with _lock:
        return _operation


@contextmanager
def maintenance_operation(name: str) -> Iterator[None]:
    """Mark the API as unavailable to concurrent requests for one operation."""

    global _active, _operation
    with _lock:
        if _active:
            raise RuntimeError("another API maintenance operation is already running")
        _active = True
        _operation = name
    try:
        yield
    finally:
        with _lock:
            _active = False
            _operation = ""
