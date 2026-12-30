"""The one place a command line writes its own result.

WHY THIS EXISTS. ``scripts/check-api-logs.mjs`` refuses a raw ``print()`` in
``apps/api/src`` because a service that prints its diagnostics instead of logging
them is invisible to whoever reads the log. A command line is the exception the
same guard names: its output IS the result, a JSON document a person or a pipe
reads, and a logger would send it to stderr and break the pipe it exists for.

So the exception is written down once, here, with its reason, instead of being
excused line by line at every call site.
"""

from __future__ import annotations

import sys
from typing import TextIO


def say(*parts: object, file: TextIO | None = None) -> None:
    """Write a command's result to its own stdout, or to the stream it was given."""
    out = file if file is not None else sys.stdout
    print(*parts, file=out)  # allow-print: this is the command's result, not a log line
