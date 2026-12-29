"""The pre-upgrade backup must run as the owner, not as the serving role.

Run 49334440546, step 1: "migrate blocked before applying anything: pre-upgrade
backup failed: pg_dump ... permission denied for schema ref". The dump ran as the
serving role, which by design cannot read every schema, and the migration that
grants it could not be applied because the gate refuses to migrate without the
backup first. An existing device could never upgrade past that point.

Migrations already run as the owner for exactly this reason. The dump is the same
kind of operation, so it takes the same connection.
"""

import pathlib
from typing import Any

import pytest

from pharmaos_api.services import upgrade_gate


def test_the_pre_upgrade_backup_runs_as_the_given_role(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    seen: dict[str, Any] = {}

    def _fake_create_backup_job(
        backup_dir: pathlib.Path, *, cloud: bool, database_url: str | None = None
    ) -> dict[str, object]:
        seen["database_url"] = database_url
        return {"file_name": "backup.dump", "sha256": "0" * 64}

    monkeypatch.setattr(
        "pharmaos_api.services.backup_service.create_backup_job", _fake_create_backup_job
    )
    monkeypatch.setattr(upgrade_gate, "_set_block", lambda *a, **k: None)

    report = {"backup_required": True, "blockers": [], "current_schema": 1, "pending": ["x"]}
    owner_dsn = "postgresql://owner:secret@127.0.0.1:55433/pharmaos"
    state = upgrade_gate.ensure_pre_migration_backup(
        backup_dir=tmp_path,
        report=report,
        lock_held=True,
        database_url=owner_dsn,
    )
    assert seen["database_url"] == owner_dsn, (
        "the pre-upgrade dump did not receive the owner connection: a dump as the "
        "serving role cannot read every schema and blocks the migration that would fix it"
    )
    assert state is not None and state["backup_file"] == "backup.dump"
