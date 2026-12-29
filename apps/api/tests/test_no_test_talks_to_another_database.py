"""No test may open a connection to a database other than the one under test.

WHAT HAPPENED. On 25 Dec 2026 the land's database bucket failed with twenty errors in
tests/test_financial_immutability.py, every one of them a refusal to connect to
127.0.0.1:5433 - the PRODUCTION default - because those tests reach the product's own
engine, which settings build from DATABASE_URL. Nothing set it, so the engine went to the
production default while the suite measured a cluster on 55432.

On this machine that is lucky: it errored. On a machine where something listens on 5433 those tests
would have PASSED, against a different database, and nothing would have said so.

READING a settings URL is not the offence - tests/test_config_runtime.py and
tests/test_runtime_role.py exist to assert what settings resolve to, and their subject is the
URL itself. OPENING a connection with one is: that is a test measuring a database nobody asked
it to measure. This scan names the file, the line and the call.
"""

import ast
from pathlib import Path
from urllib.parse import urlsplit

TESTS = Path(__file__).resolve().parent
CONNECTORS = {"create_async_engine", "create_engine", "connect", "create_pool"}
URL_MARKERS = (".async_database_url", ".resolved_database_url", ".database_url")


def _settings_built_connections(path: Path) -> list[tuple[int, str]]:
    """Every call in this file that OPENS a connection from a settings-built URL, with its line."""
    source = path.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(source, filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = ""
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            name = node.func.attr
        if name not in CONNECTORS:
            continue
        segment = ast.get_source_segment(source, node) or ""
        if any(marker in segment for marker in URL_MARKERS):
            found.append((node.lineno, segment.split("\n")[0][:120]))
    return found


def test_the_scan_finds_a_settings_built_connection() -> None:
    """The population has to contain the thing, or a clean result means nothing."""
    planted = TESTS / "_plant_settings_url.py"
    planted.write_text(
        "from sqlalchemy.ext.asyncio import create_async_engine\n"
        "from pharmaos_api.config import get_settings\n"
        "engine = create_async_engine(get_settings().async_database_url)\n",
        encoding="utf-8",
    )
    try:
        found = _settings_built_connections(planted)
    finally:
        planted.unlink()
    assert found, "the scan found nothing in a file that opens a settings-built connection"
    assert found[0][0] == 3, f"the scan named the wrong line: {found}"


def test_no_test_module_opens_a_settings_built_connection() -> None:
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("*.py")):
        for line, text in _settings_built_connections(path):
            offenders.append(f"{path.relative_to(TESTS.parent)}:{line}  {text}")
    assert not offenders, (
        "a test opens a connection built from settings instead of the database under test: "
        + "; ".join(offenders)
        + ". Use the session fixtures - they point at the QA database."
    )


def test_the_product_engine_points_at_the_database_under_test() -> None:
    """The runtime arm: what the suite reaches through get_engine() is the QA database.

    THE EXPECTED PORT IS THE DATABASE UNDER TEST'S OWN PORT, not the PHARMAOS_QA_PORT variable.
    That variable is OPTIONAL by design - conftest says so in as many words ("the port the guard
    demands: PHARMAOS_QA_PORT when set, else 55444") and gate-api.sh runs its cluster on 55444
    with the variable unset - so reading it with os.environ[...] made this test a KeyError in the
    gate image and nothing else. Measured on API gate run 51894197372, chunk 114:
    KeyError: 'PHARMAOS_QA_PORT', 206 of 208 chunks green.

    The property the test is reaching for is "the engine points at the database this suite
    measures", and TEST_DATABASE_URL IS that database - conftest refuses to run without it and
    pins DATABASE_URL to it. Comparing against it measures the property directly, needs no
    duplicated default, and cannot drift from the guard's own idea of the port.
    """
    import os

    from pharmaos_api.config import get_settings

    test_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    assert test_url, (
        "TEST_DATABASE_URL is unset, so there is no database under test to compare the product's "
        "engine against; conftest refuses a run without it, so this is a broken invocation rather "
        "than a passing test"
    )
    expected = urlsplit(test_url).port or 5432
    url = get_settings().resolved_database_url
    port = urlsplit(url).port or 5432
    assert port == expected, (
        f"the product's engine resolves to {url} (port {port}) and this suite measures "
        f"port {expected}: a test reaching get_engine() would measure another database"
    )
