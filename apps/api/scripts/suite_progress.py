"""Record every test result as it happens, so a chunk can be walked in pieces.

The shell ceiling in this environment is two minutes and a chunk can take longer than that, so a
chunk used to be all-or-nothing: a run cut short by the ceiling left no row, and the row it did leave
once was a stale junit counted as a measurement. A per-test record makes a resumed chunk a
first-class thing: the next step deselects what is already here and carries on, and the chunk is
complete when every test it collects has a result.

Loaded with `-p suite_progress` and PYTHONPATH pointing at this directory. Silent unless
SUITE_PROGRESS names a file.
"""

import json
import os


def pytest_runtest_logreport(report):
    path = os.environ.get("SUITE_PROGRESS")
    if not path:
        return
    # The call phase carries a test's verdict. A setup or teardown failure belongs to the test too,
    # and a skip is a result: a test that skipped has been measured, and re-running it would not
    # change that.
    record = report.when == "call" or report.outcome in ("failed", "error")
    if not record:
        return
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"nodeid": report.nodeid, "when": report.when, "outcome": report.outcome}) + "\n")
