"""Scratch: which tables does a real cutover import actually write? Deleted after measuring."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text

from tests.test_cutover_import import _run_import, cutover  # noqa: F401 - fixtures

pytestmark = pytest.mark.asyncio


async def _counts(session: Any) -> dict[str, int]:
    names = (
        await session.execute(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
            )
        )
    ).scalars().all()
    out = {}
    for name in names:
        out[name] = (
            await session.execute(text(f'SELECT count(*) FROM "{name}"'))
        ).scalar_one()
    return out


async def test_which_tables_move(db_session: Any, cutover: dict[str, Any]) -> None:
    before = await _counts(db_session)
    await _run_import(db_session, cutover, dry_run=False)
    after = await _counts(db_session)
    moved = {k: (before[k], after[k]) for k in after if after[k] != before[k]}
    print("\n=== TABLES THE REAL IMPORT WROTE ===")
    for k, (b, a) in sorted(moved.items()):
        print(f"{k}: {b} -> {a}")
    print("=== END ===")
