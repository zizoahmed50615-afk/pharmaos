"""Run a coroutine to completion from synchronous code.

``asyncio.run`` raises when the calling thread already has a running event
loop — which happens whenever sync service functions are exercised from
async contexts (the FastAPI app, the pytest-asyncio session loop). In that
case we execute the coroutine on a worker thread with its own loop; the
calling thread blocks until it finishes, preserving sync semantics.
"""

import asyncio
import concurrent.futures
from collections.abc import Coroutine
from typing import Any


def run_coro_sync[T](coro: Coroutine[Any, Any, T]) -> T:
    # Tested with `else` rather than running inside the except block on purpose:
    # an exception raised inside `except RuntimeError:` is chained to it, so every
    # later failure printed "During handling of the above exception (RuntimeError:
    # no running event loop), another exception occurred" - which read like a
    # second defect when it was only an artefact of where asyncio.run was called.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        loop_running = False
    else:
        loop_running = True
    if not loop_running:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()
