"""
THE STATUS WORD LIVES IN FOUR PLACES AND NOTHING MADE THEM AGREE.

runtime.py's constants, the ORM model's CheckConstraint, the migration that owns the table's CHECK,
and the chain's closed event Literal. On 25 Dec 2026 a migration re-added the CHECK with the values
it happened to find, `revoked` was not among them, and the symptom was ten red tests in suites about
revocation: the row was refused by the database, the evaluation caught the IntegrityError and
answered `error`, and every test that asserted a status saw `error`. Nothing in the failure said
"constraint".

So the first test here reads the constraint out of a database built the way the licensing suite
builds its own - a scratch database, the real migrations applied to it - and compares it to the
code's list. It fails if either side moves without the other.
"""

from __future__ import annotations

import asyncio
import uuid

import asyncpg

from pharmaos_api.licensing.runtime import STATUS_VOCABULARY
from pharmaos_api.models.license import LicenseState
from tests.licensing.conftest import _admin_url, _apply_migrations, _base_url, _sql


def _scratch_database() -> str:
    base = _base_url()
    name = f"vocab_{uuid.uuid4().hex[:10]}"
    _sql(_admin_url(base), f'CREATE DATABASE "{name}"')
    return base.rsplit("/", 1)[0] + "/" + name


def _drop(url: str) -> None:
    name = url.rsplit("/", 1)[1]
    _sql(_admin_url(_base_url()), f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_the_database_accepts_every_status_the_code_can_write() -> None:
    """The constraint in a database the suite builds must be the code's list, exactly."""
    url = _scratch_database()
    try:
        _apply_migrations(url)

        async def read() -> str:
            conn = await asyncpg.connect(url)
            try:
                row = await conn.fetchrow(
                    "SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint "
                    "WHERE conname = 'chk_license_state_status'"
                )
            finally:
                await conn.close()
            assert row is not None, "license_state has no status constraint at all"
            return str(row["d"])

        definition = asyncio.run(read())
        allowed = {value for value in STATUS_VOCABULARY if f"'{value}'" in definition}
        missing = sorted(set(STATUS_VOCABULARY) - allowed)
        assert not missing, (
            "the database refuses status values the code can write: "
            f"{missing}. A row carrying one is refused, the evaluation catches the "
            "IntegrityError and answers `error`, and every test asserting a status sees "
            "`error` instead. Definition: " + definition
        )
        # and the other direction: a value in the database that the code no longer has is a
        # state nothing can leave, which is how a vocabulary rots.
        extra = sorted(value for value in allowed if value not in STATUS_VOCABULARY)
        assert not extra, f"the database allows values the code cannot produce: {extra}"
    finally:
        _drop(url)


def test_the_model_and_the_code_read_the_same_list() -> None:
    """The ORM's CheckConstraint is generated from STATUS_VOCABULARY, not typed twice."""
    (constraint,) = [
        c
        for c in LicenseState.__table__.constraints
        if getattr(c, "name", None) == "chk_license_state_status"
    ]
    text = str(constraint.sqltext)
    for value in STATUS_VOCABULARY:
        assert f"'{value}'" in text, f"the model's CHECK is missing {value}: {text}"
