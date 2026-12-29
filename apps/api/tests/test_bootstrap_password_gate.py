"""The first owner the installer creates is not exempt from the password gate.

The installer runs `bootstrap-admin` to make the owner (installer/launch-rehearsal.ps1, step 3).
Until 28 Dec 2026 that row was created without `password_change_required`, so the one account that
matters on a new device could keep the installer's password for the life of the device with nothing
asking them to change it - while every other path that hands somebody a password (an admin reset)
sets the flag and the API enforces it (E-AUTH-007).

THE DEVICE IS EMPTY OR THE TEST IS NOT TESTING THIS. `bootstrap-admin` refuses to create a second
user
("a user already exists on this device - the first-run step is already done"), so a test that runs
against a database somebody else has bootstrapped into measures the refusal instead of the flag. On
28 Dec 2026 the API gate went red on exactly that: chunk 39 ran this file against a database that
already carried a `boot_owner`. The same file passes on a new database - which is why "it passes
on a new database" was not an answer, it was a description of the dependency.

So this test OWNS the database it measures: it creates one, migrates it through the repository's own
path, runs the bootstrap in its own process against it, reads the flag, and drops the database in a
`finally` so a red leaves nothing behind for the next run to trip over. It fails loudly when it
cannot create the database - a skip that reads as green is the defect this suite keeps removing,
and a row that says "not measured" while the register counts it is the same thing wearing a new
word.

The enforcement half - that the flag makes the API refuse everything but the change - is covered by
test_temporary_password.py against a seeded user, which needs no empty device. It used to live here,
in one test, and that is why this file needed a database nobody had touched.
"""

import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import asyncpg
import pytest

_INSTALLER = "Installer1!Pass"  # noqa: S105

_API_DIR = Path(__file__).resolve().parents[1]
_REPO = _API_DIR.parents[1]


def _server_dsn() -> str:
    """The QA cluster's `postgres` database, for CREATE and DROP.

    Derived from TEST_DATABASE_URL rather than configured again: the suite already refuses to run
    against a database on the wrong port, and a second setting is a second thing that can point
    somewhere else.
    """
    base = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not base:
        pytest.fail(
            "TEST_DATABASE_URL is not set, so this test cannot create the database it measures"
        )
    head, _, _ = base.rpartition("/")
    return f"{head}/postgres"


def _owned_dsn(name: str) -> str:
    base = os.environ["TEST_DATABASE_URL"].strip()
    head, _, _ = base.rpartition("/")
    return f"{head}/{name}"


async def _create_database(name: str) -> None:
    try:
        conn = await asyncpg.connect(_server_dsn())
    except Exception as error:  # noqa: BLE001 - the message is the point
        pytest.fail(
            f"this test could not reach the QA cluster to create its own database ({error}). "
            "It fails rather than skipping: a skipped row reads as green in the register."
        )
    try:
        await conn.execute(f'CREATE DATABASE "{name}"')
    finally:
        await conn.close()


async def _drop_database(name: str) -> None:
    conn = await asyncpg.connect(_server_dsn())
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await conn.close()


def _data_dir() -> str:
    """The data directory the CLI writes its device state into.

    Created fresh per run rather than shared: two tests bootstrapping at once must not see each
    other's device state, which is the same reason each of them owns its database.
    """
    return os.environ.get("PHARMAOS_DATA_DIR") or tempfile.mkdtemp(prefix="qa-data-")


def _migrate(dsn: str) -> None:
    env = {
        **os.environ,
        "PYTHONPATH": str(_API_DIR / "src"),
        "PHARMAOS_ENV": "test",
        "PHARMAOS_DATA_DIR": _data_dir(),
    }
    done = subprocess.run(  # noqa: S603 - the repository's own migration path, by absolute path
        [sys.executable, str(_API_DIR / "scripts" / "gate-api-migrate.py"), dsn, str(_REPO)],
        cwd=_API_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, (
        "the owned database could not be migrated, so nothing about the bootstrap was measured: "
        f"{(done.stdout or '')[-400:]}{(done.stderr or '')[-400:]}"
    )


def _bootstrap(dsn: str, username: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PYTHONPATH": str(_API_DIR / "src"),
        "PHARMAOS_ENV": "test",
        "PHARMAOS_DATA_DIR": _data_dir(),
        "DATABASE_URL": dsn,
        "PHARMAOS_ADMIN_PASSWORD": _INSTALLER,
    }
    return subprocess.run(  # noqa: S603 - the product's own CLI, in its own process
        [
            sys.executable,
            "-m",
            "pharmaos_api.cli",
            "bootstrap-admin",
            "--username",
            username,
            "--full-name",
            "Boot Owner",
        ],
        cwd=_API_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )


async def test_a_bootstrapped_owner_must_change_the_password() -> None:
    name = f"pharmaos_qa_boot_{uuid.uuid4().hex[:8]}"
    dsn = _owned_dsn(name)
    await _create_database(name)
    try:
        _migrate(dsn)
        booted = _bootstrap(dsn, "boot_owner")
        assert booted.returncode == 0, (
            "bootstrap-admin did not create the owner on an empty device, so the flag was never "
            f"written: {(booted.stdout or '')[-300:]}{(booted.stderr or '')[-300:]}"
        )
        conn = await asyncpg.connect(dsn)
        try:
            flag = await conn.fetchval(
                "SELECT password_change_required FROM users WHERE username = $1", "boot_owner"
            )
        finally:
            await conn.close()
        assert (
            flag is True
        ), "bootstrap-admin created an owner that is not asked to change the installer's password"
    finally:
        # THE DATABASE IS DROPPED WHATEVER HAPPENED ABOVE, including a failed assertion: a red that
        # leaves a bootstrapped database behind makes the next run fail for a different reason, and
        # that is how a suite acquires a red nobody can reproduce.
        await _drop_database(name)
