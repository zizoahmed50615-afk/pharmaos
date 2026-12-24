"""THE QA SHIM MAY ONLY EXIST IN THE HARNESS, AND THE PROOF HAS TO READ THE FILES.

The branch-membership shim is switched by a session setting, `pharmaos.qa.strict_branches`, and a
setting can be written by anything that can run SQL. That is acceptable only while the thing that
reads it exists nowhere except the QA harness: if a production migration ever installed a trigger
that consults it, every customer's database would carry a switch that turns the branch rule off,
and the migration would run on every install rather than only on the `_qa_` database.

The tests below read the migration files themselves. A rule that scanned nothing must not pass, so
they fail when the directory is missing or empty, they name a production migration they must have
seen, and they run the same scanner over the harness file, where the setting MUST appear. That last
one is the positive control: without it a typo in the scanner would make every other assertion pass
by finding nothing, which is the failure mode this file exists to prevent.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO_ROOT / "supabase" / "migrations"
API_SRC = REPO_ROOT / "apps" / "api" / "src"
HARNESS_CONFTEST = Path(__file__).resolve().parent / "conftest.py"

SETTING = "pharmaos.qa.strict_branches"
SHIM_FUNCTION = "qa_grant_user_branches"


def _files(directory: Path, pattern: str) -> list[Path]:
    """Every file the scan must read, or a failure that says what was missing.

    A missing or empty directory is a FAILURE, not an empty result: `rglob` over a path that does
    not exist returns nothing, and a scan over nothing reports no offenders.
    """
    assert directory.is_dir(), f"{directory} does not exist, so nothing was scanned"
    found = sorted(directory.rglob(pattern))
    assert found, f"no {pattern} files under {directory}, so nothing was scanned"
    return found


def _offenders(files: list[Path], needle: str) -> list[str]:
    """Files whose text contains the needle. Reading is not optional: a file that cannot be read
    raises here instead of being skipped, so an unreadable file cannot pass as a clean one."""
    return [str(path) for path in files if needle in path.read_text(encoding="utf-8")]


def test_the_migration_set_is_the_real_one() -> None:
    files = _files(MIGRATIONS, "*.sql")
    # The production set is large and its first file is known. Both are here so a path that
    # silently starts pointing at an empty directory fails loudly instead of scanning nothing.
    assert len(files) >= 50, f"only {len(files)} migration files under {MIGRATIONS}"
    assert (MIGRATIONS / "20260711000200_core_schema.sql") in files


def test_no_production_migration_reads_or_installs_the_qa_setting() -> None:
    offenders = _offenders(_files(MIGRATIONS, "*.sql"), SETTING)
    assert offenders == [], (
        "a production migration references the QA-only setting "
        f"{SETTING!r}: {offenders}. It is a session setting any writer can set, so a production "
        "object that reads it is a switch that turns the branch rule off on a customer's database."
    )


def test_no_production_migration_installs_the_qa_shim() -> None:
    offenders = _offenders(_files(MIGRATIONS, "*.sql"), SHIM_FUNCTION)
    assert (
        offenders == []
    ), f"a production migration installs the QA shim function {SHIM_FUNCTION!r}: {offenders}"


def test_the_product_does_not_read_the_qa_setting() -> None:
    offenders = _offenders(_files(API_SRC, "*.py"), SETTING)
    assert offenders == [], f"product code reads the QA-only setting {SETTING!r}: {offenders}"


def test_the_scanner_sees_the_setting_where_it_lives() -> None:
    """The positive control. The scanner must find the setting in the harness.

    Without this, a scanner that looks for the wrong string passes every test above by finding
    nothing anywhere - the "a rule that scanned nothing must not pass" case.
    """
    text = HARNESS_CONFTEST.read_text(encoding="utf-8")
    assert SETTING in text, (
        f"{HARNESS_CONFTEST} no longer mentions {SETTING!r}: either the shim moved (and this scan "
        "is now looking at nothing) or the setting was renamed without the migrations scan"
    )
    assert f"current_setting('{SETTING}', true)" in text, (
        "the shim's trigger body no longer reads the setting, so the world it measures is not the "
        "world the header claims"
    )
