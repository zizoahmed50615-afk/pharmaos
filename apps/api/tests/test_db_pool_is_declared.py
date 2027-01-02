"""The connection pool is a declared number, not SQLAlchemy's default.

A pool that is not configured is still bounded - the default is five plus ten
overflow - but nobody chose it, nobody can review it, and nobody knows what it is
without reading SQLAlchemy's source. On a device that serves one pharmacy that
distinction matters at one place: a request that holds its session across a slow
await pins a connection for as long as the await takes, and `routers/pos.py` does
exactly that around `asyncio.to_thread(send_raw, ...)` with the printer's own
timeout. A printer that has gone quiet therefore holds a connection, and the number
of connections is what decides whether the next till waits.

So the invariant is not a number, it is a shape: `create_async_engine` states
`pool_size` and `max_overflow`, both are integers, the pool has a ceiling, and the
ceiling is small enough for a single-pharmacy device. A future edit may change the
numbers; it may not go back to inheriting them.

Mutation: deleting `max_overflow=10` from db.py fails with "create_async_engine
declares no max_overflow"; raising pool_size to 200 fails the ceiling assertion.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DB = REPO / "apps/api/src/pharmaos_api/db.py"

# One pharmacy: a handful of tills, one dashboard, the mobile app, plus whatever a
# stuck printer pins. Above this the number is not a device decision any more.
CEILING = 40


def _engine_call() -> ast.Call:
    tree = ast.parse(DB.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "create_async_engine"
        ):
            return node
    raise AssertionError("create_async_engine is not called in db.py")


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def test_the_pool_is_declared_with_both_numbers() -> None:
    call = _engine_call()
    missing = [name for name in ("pool_size", "max_overflow") if _keyword(call, name) is None]
    assert not missing, (
        "create_async_engine declares no " + " and no ".join(missing) + " - the pool "
        "is SQLAlchemy's default rather than a stated limit"
    )


def test_the_pool_has_a_small_ceiling() -> None:
    call = _engine_call()
    size = ast.literal_eval(_keyword(call, "pool_size"))  # type: ignore[arg-type]
    overflow = ast.literal_eval(_keyword(call, "max_overflow"))  # type: ignore[arg-type]
    assert isinstance(size, int) and isinstance(overflow, int), "pool numbers must be integers"
    assert size >= 1, f"pool_size {size} leaves no connection for a request"
    assert overflow >= 0, f"max_overflow {overflow} would cap the pool below pool_size"
    assert size + overflow <= CEILING, (
        f"the pool can hold {size + overflow} connections, above the {CEILING} a "
        "single-pharmacy device should ever need"
    )
