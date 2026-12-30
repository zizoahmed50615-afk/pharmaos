"""What the gate image must be able to do, as checks a build can run.

`tests/test_gate_environment.py` turns each of these into a test, and `Dockerfile.gate`
runs this module at build time (`python -m pharmaos_api.services.gate_environment`), so
an image cannot be built unless it can do what the gate tests. That is the difference
between an image that claims a capability and one that has it.

Each check returns a sentence naming what is missing AND the fix, or None when the
capability is present. They run the tool rather than looking for a flag: initdb is asked
to honour the product's locale contract, not searched for in a directory listing.

The three that were missing on 2026-12-16, and what each cost:

* ICU - four restore tests in test_backup_restore_cluster.py went red because initdb
  refused --locale-provider=icu --icu-locale=ar-EG;
* client tools of the server's major - six tests in test_backup.py failed with
  "server version: 17.11; pg_dump version: 14.25";
* celery - the nightly backup task could only be read from source, never executed.
"""

from __future__ import annotations

import importlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pharmaos_api.cli_output import say
from pharmaos_api.pg_bin import exe_name

REQUIRED_PYTHON = (3, 12)
REQUIRED_POSTGRES_MAJOR = 17


def _binary(name: str) -> tuple[Path | None, str | None]:
    """The binary the product would use, and the problem if there is not one."""
    env = os.environ.get("PG_BIN_DIR")
    if env:
        # THE PLATFORM'S NAME, NOT THE POSIX ONE. This asked for `initdb` in a Windows directory
        # that holds `initdb.exe`, and reported the bundled binaries as incomplete on the runner
        # (24 Dec 2026, four checks). The product's resolver already knew the difference; this
        # copy of the rule did not, which is the whole cost of a rule with two implementations.
        candidate = Path(env) / exe_name(name)
        if candidate.is_file():
            return candidate, None
        return None, (
            f"PG_BIN_DIR={env} does not contain {exe_name(name)}: the bundled PostgreSQL "
            "binaries in this image are incomplete (install postgresql-17 and postgresql-client-17)"
        )
    found = shutil.which(name)
    if found is None:
        return None, (
            f"{name} is not on PATH and PG_BIN_DIR is unset: this image needs PostgreSQL 17 "
            "server and client binaries (apt-get install postgresql-17 postgresql-client-17, "
            "or point PG_BIN_DIR at them)"
        )
    return Path(found), None


def _major(binary: Path) -> int:
    result = subprocess.run(  # noqa: S603 - the path comes from PG_BIN_DIR or PATH
        [str(binary), "--version"], capture_output=True, text=True, check=False, timeout=20
    )
    match = re.search(r"(\d+)\.", result.stdout or result.stderr or "")
    return int(match.group(1)) if match else 0


def python_version_problem() -> str | None:
    if sys.version_info[:2] >= REQUIRED_PYTHON:
        return None
    return (
        f"the API requires Python >= {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]} and this runs "
        f"{sys.version.split()[0]}: the suite would test a runtime the product never ships"
    )


def postgres_major_problem() -> str | None:
    initdb, problem = _binary("initdb")
    if problem:
        return problem
    major = _major(initdb)  # type: ignore[arg-type]
    if major >= REQUIRED_POSTGRES_MAJOR:
        return None
    return (
        f"{initdb} reports major {major or 'unknown'}: the product's schema, its generated "
        f"columns and initdb --locale-provider=icu all need PostgreSQL {REQUIRED_POSTGRES_MAJOR}"
    )


def initdb_locale_problem() -> str | None:
    """ICU ar-EG for real: run initdb with the flags the restore path uses."""
    initdb, problem = _binary("initdb")
    if problem:
        return problem
    with tempfile.TemporaryDirectory() as tmp:
        # THE PROBE'S OWN DIRECTORY, MADE HERE AND CHECKED HERE. initdb was handed a path inside
        # the temp directory and expected to create it; where that directory is not writable the
        # probe failed with "Permission denied" naming a path nobody had checked, and the sentence
        # around it read as an ICU defect. Two different facts: an image without ICU ar-EG, and a
        # process with nowhere to write.
        probe_dir = Path(tmp) / "icu-probe"
        try:
            probe_dir.mkdir(mode=0o700)
        except OSError as error:
            return (
                f"the ICU probe could not create {probe_dir}: {error}. "
                "This is the environment, not the database: the check needs a temp directory this "
                "process can write to, and it must not be reported as a locale failure."
            )
        result = subprocess.run(  # noqa: S603 - the path comes from PG_BIN_DIR or PATH
            [
                str(initdb),
                "-D",
                str(probe_dir),
                "-U",
                "probe",
                "-A",
                "trust",
                "-E",
                "UTF8",
                "--locale-provider=icu",
                "--icu-locale=ar-EG",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    if result.returncode == 0:
        return None
    said = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "no output"
    return (
        f"initdb refused the product's locale contract (ICU, ar-EG): {said}. This image needs "
        "a PostgreSQL 17 built --with-icu and the ICU library carrying ar-EG. Without it every "
        "restore test measures a different database than the one the pharmacy gets."
    )


def client_major_problem() -> str | None:
    initdb, problem = _binary("initdb")
    if problem:
        return problem
    server_major = _major(initdb)  # type: ignore[arg-type]
    for tool in ("pg_dump", "pg_restore"):
        binary, problem = _binary(tool)
        if problem:
            return problem
        major = _major(binary)  # type: ignore[arg-type]
        if major != server_major:
            return (
                f"{tool} is major {major or 'unknown'} and the server binaries are major "
                f"{server_major}: pg_dump refuses a newer server, so every backup test fails "
                f"for a reason that is not about backups. Put {binary.parent} first on PATH "
                "or set PG_BIN_DIR to one complete build"
            )
    return None


def client_tools_behind_the_server() -> str | None:
    """The client tools' major, when it is BELOW the server's, and why that is not a failure.

    A portable PostgreSQL build ships the server binaries and nothing else: this sandbox's
    extracted build has exactly initdb, pg_ctl and postgres, so pg_dump and pg_restore come from
    the host. When the host's client is older than the server, the backup tests cannot run -
    pg_dump refuses a newer server - and that is a fact about the machine, not the product.

    It is a SEPARATE question from client_major_problem, which stays a failure: a client NEWER than
    the server is a configuration somebody can fix, and a missing binary is a broken image. Only
    "older than the server, on a machine that cannot have a matching client" is the case a caller
    must be able to tell apart from a defect, and this is the function that tells it.
    """
    initdb, problem = _binary("initdb")
    if problem:
        return None
    server_major = _major(initdb)  # type: ignore[arg-type]
    for tool in ("pg_dump", "pg_restore"):
        binary, problem = _binary(tool)
        if problem:
            return None
        major = _major(binary)  # type: ignore[arg-type]
        if major is not None and server_major is not None and major < server_major:
            return (
                f"NOT MEASURED: {tool} is major {major} and the server binaries are major "
                f"{server_major}. This machine has a server it cannot back up, so the backup "
                "tests measure nothing here. They run on the runner, where both are one build."
            )
    return None


def celery_problem() -> str | None:
    """The cloud extra: without it the nightly task can only be read, never run."""
    for module_name, pin in (("celery", "celery==5.6.3"), ("redis", "redis==8.0.1")):
        try:
            importlib.import_module(module_name)
        except ImportError as exc:
            return (
                f"{module_name} is not installed ({exc}): this image needs the `cloud` extra "
                f"(pip install -e 'apps/api[cloud]', which pins {pin}), or the nightly backup "
                "task is asserted from its source instead of executed"
            )
    from pharmaos_api import celery_app as worker

    if "pharmaos.backup.daily" not in worker.celery.tasks:
        return (
            "the daily backup task is not registered on the Celery application: the nightly "
            "path would run nothing"
        )
    return None


# OUT OF SCOPE for this gate, by decision rather than by accident. A missing dependency is normally
# exactly what this module exists to catch, which is why it is loud. This one is the named
# exception: the gate image installs the `cloud` extra and this box does not, so the nightly task is
# exercised by the image build and not here. The test skips with this reason rather than erroring,
# and DECISIONS.md carries the entry. The dictionary is the only place the exception can grow.
OUT_OF_SCOPE = {
    "celery and the nightly task": (
        "the gate image installs the cloud extra; this box does not, so the nightly task is "
        "exercised by the image build. DECISIONS.md, 17 December 2026."
    ),
}

CHECKS = (
    ("python version", python_version_problem),
    ("postgres major", postgres_major_problem),
    ("initdb locale contract", initdb_locale_problem),
    ("client tool major", client_major_problem),
    ("celery and the nightly task", celery_problem),
)


def problems() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for name, check in CHECKS:
        problem = check()
        if problem:
            found.append((name, problem))
    return found


def main() -> int:
    found = problems()
    if not found:
        say("gate environment: every capability the gate needs is present")
        return 0
    say(f"gate environment: {len(found)} capability(ies) missing\n")
    for name, problem in found:
        say(f"  [{name}] {problem}\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
