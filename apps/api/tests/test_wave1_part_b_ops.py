"""WAVE 1 part B — upgrade safety and operational health (R-05, R-06, R-07).

* R-05: an upgrade (database already has applied migrations + some pending)
  takes a backup FIRST and applies nothing if the backup fails. A fresh
  install and a no-op run never call the hook.
* R-06: ``disk_space_low`` alert from the backup volume's free space.
* R-07: ``GET /system/health-details`` — permission-gated, branch-scoped,
  honest about what it cannot know (printer, simulated compliance adapters).
"""

import asyncio
import os
import shutil
import uuid
from collections import namedtuple
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api import config as config_module
from pharmaos_api.maintenance import MaintenanceBusyError, maintenance_lock
from pharmaos_api.migrations_runner import MigrationError, run_migrations
from pharmaos_api.models import Branch, Role, User
from pharmaos_api.services import alerts_service, backup_service, health_service


@pytest.fixture
async def branch(db_session: AsyncSession) -> Branch:
    b = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(b)
    await db_session.commit()
    return b


# ------------------------------ R-05 runner hook ------------------------------


def _dsn_with_database(url: str, database: str) -> str:
    """Swap ONLY the database name, keeping credentials, host, port and query
    string — a socket path can live in `?host=/tmp`, and that is not a name."""
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{database}"))


@pytest.fixture
async def scratch_dsn() -> object:
    # OWNER CONNECTION, deliberately (2026-12-21): the fixture creates, migrates
    # and drops a database - CREATE DATABASE and DDL, which is the owner's work
    # and which app_user may not do. PHARMAOS_QA_OWNER_URL is that connection;
    # when it is unset the suite already runs as the owner and DATABASE_URL is
    # the same thing.
    base = os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ["DATABASE_URL"]
    admin_dsn = _dsn_with_database(base, "postgres")
    dbname = f"pharmaos_w1b_{uuid.uuid4().hex[:8]}"
    dsn = _dsn_with_database(base, dbname)
    # The scratch DSN must really name its own database. Splitting the URL on
    # "/" (what this fixture used to do) turned a `?host=/tmp` query string into
    # the database name, so every "scratch" DSN silently pointed at the shared
    # QA database and a destructive test would have run there. Refuse instead.
    scratch_name = urlsplit(dsn).path.lstrip("/")
    if scratch_name != dbname or "pharmaos_w1b_" not in scratch_name:
        raise RuntimeError(
            f"scratch DSN does not name its own database (got {scratch_name!r}, "
            f"expected {dbname!r}); check DATABASE_URL for a query string"
        )
    if urlsplit(admin_dsn).path.lstrip("/") != "postgres":
        raise RuntimeError(f"admin DSN does not point at postgres: {admin_dsn!r}")
    conn = await asyncpg.connect(admin_dsn)
    await conn.execute(f'CREATE DATABASE "{dbname}"')
    await conn.close()
    yield dsn
    conn = await asyncpg.connect(admin_dsn)
    await conn.execute(f'DROP DATABASE "{dbname}" WITH (FORCE)')
    await conn.close()


def test_scratch_dsn_keeps_a_query_string_out_of_the_database_name() -> None:
    """The bug this helper replaces: rsplit("/") put `?host=/tmp` into the
    database name, so a "scratch" DSN pointed at the shared QA database."""
    base = "postgresql://postgres@localhost:55444/pharmaos_qa_trust?host=/tmp"
    scratch = urlsplit(_dsn_with_database(base, "pharmaos_w1b_abc12345"))
    assert scratch.path == "/pharmaos_w1b_abc12345"
    assert scratch.query == "host=/tmp"
    assert urlsplit(_dsn_with_database(base, "postgres")).path == "/postgres"


def _migs(root: Path) -> Path:
    path = root / "migrations"
    path.mkdir(exist_ok=True)
    return path


def _seeds(root: Path) -> Path:
    path = root / "seeds"
    path.mkdir(exist_ok=True)
    return path


def _write(dir_: Path, name: str, sql: str) -> None:
    target = _migs(dir_) if name[:2] == "20" else dir_
    (target / name).write_text(sql, encoding="utf-8")


async def _table_exists(dsn: str, table: str) -> bool:
    conn = await asyncpg.connect(dsn)
    try:
        return bool(await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table))
    finally:
        await conn.close()


def test_fresh_install_never_calls_the_hook(scratch_dsn: object, tmp_path: Path) -> None:
    _write(tmp_path, "20260101000100_alpha.sql", "CREATE TABLE alpha (id int);")
    calls: list[list[str]] = []

    async def hook(pending: list[str]) -> None:
        calls.append(pending)

    report = run_migrations(
        str(scratch_dsn),
        migrations_dir=_migs(tmp_path),
        seeds_dir=_seeds(tmp_path),
        before_pending=hook,
    )
    assert report["applied"] == ["20260101000100_alpha"]
    assert calls == []


def test_upgrade_runs_hook_once_before_any_pending_migration(
    scratch_dsn: object, tmp_path: Path
) -> None:
    dsn = str(scratch_dsn)
    _write(tmp_path, "20260101000100_alpha.sql", "CREATE TABLE alpha (id int);")
    run_migrations(dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path))

    _write(tmp_path, "20260101000200_beta.sql", "CREATE TABLE beta (id int);")
    _write(tmp_path, "20260101000300_gamma.sql", "CREATE TABLE gamma (id int);")
    seen: list[tuple[list[str], bool]] = []

    async def hook(pending: list[str]) -> None:
        # At hook time NOTHING pending has been applied yet.
        seen.append((pending, await _table_exists(dsn, "beta")))

    report = run_migrations(
        dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path), before_pending=hook
    )
    assert seen == [(["20260101000200_beta", "20260101000300_gamma"], False)]
    assert report["applied"] == ["20260101000200_beta", "20260101000300_gamma"]


def test_no_pending_migrations_means_no_hook(scratch_dsn: object, tmp_path: Path) -> None:
    dsn = str(scratch_dsn)
    _write(tmp_path, "20260101000100_alpha.sql", "CREATE TABLE alpha (id int);")
    run_migrations(dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path))
    calls: list[list[str]] = []

    async def hook(pending: list[str]) -> None:
        calls.append(pending)

    run_migrations(
        dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path), before_pending=hook
    )
    assert calls == []


def test_failed_safeguard_aborts_everything_fail_safe(scratch_dsn: object, tmp_path: Path) -> None:
    """Backup failure => no migration, no version row, no seed applied."""
    dsn = str(scratch_dsn)
    _write(tmp_path, "20260101000100_alpha.sql", "CREATE TABLE alpha (id int);")
    run_migrations(dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path))

    _write(tmp_path, "20260101000200_beta.sql", "CREATE TABLE beta (id int);")
    seeds = _seeds(tmp_path)
    _write(seeds, "marker.sql", "CREATE TABLE seed_marker (id int);")

    async def failing_hook(pending: list[str]) -> None:
        raise RuntimeError("disk full")

    with pytest.raises(MigrationError, match=r"NOT applied.*disk full"):
        run_migrations(
            dsn, migrations_dir=_migs(tmp_path), seeds_dir=seeds, before_pending=failing_hook
        )

    async def _state() -> tuple[list[str], bool, bool]:
        conn = await asyncpg.connect(dsn)
        try:
            rows = await conn.fetch("SELECT version FROM _pharmaos_migrations")
            return (
                [r["version"] for r in rows],
                await _table_exists(dsn, "beta"),
                await _table_exists(dsn, "seed_marker"),
            )
        finally:
            await conn.close()

    versions, beta_exists, seed_exists = asyncio.run(_state())
    assert versions == ["20260101000100_alpha"]
    assert not beta_exists and not seed_exists

    # A later run with a working safeguard resumes normally.
    ok = run_migrations(dsn, migrations_dir=_migs(tmp_path), seeds_dir=seeds)
    assert ok["applied"] == ["20260101000200_beta"]


# --------------------------- R-05 backup hook (service) ---------------------------


async def test_hook_takes_a_real_verified_backup(
    tmp_path: Path, seeded_user: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    hook = backup_service.pre_migration_backup_hook(hold_maintenance_lock=True)
    await hook(["20990101000000_future"])

    files = await asyncio.to_thread(lambda: list(tmp_path.glob("*" + backup_service.BACKUP_SUFFIX)))
    assert len(files) == 1
    assert backup_service.verify_checksum(files[0])
    status = (tmp_path / backup_service.STATUS_FILENAME).read_text(encoding="utf-8")
    assert '"status": "success"' in status


async def test_hook_failure_propagates_and_records_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)

    def boom(_dir: Path, *, database_url: str | None = None) -> Path:
        raise backup_service.BackupError("pg_dump exploded")

    monkeypatch.setattr(backup_service, "create_backup", boom)
    hook = backup_service.pre_migration_backup_hook(hold_maintenance_lock=False)
    with pytest.raises(backup_service.BackupError, match="pg_dump exploded"):
        await hook(["x"])
    assert '"status": "failure"' in (tmp_path / backup_service.STATUS_FILENAME).read_text(
        encoding="utf-8"
    )


async def test_hook_respects_the_explicit_opt_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    off = config_module.get_settings().model_copy(update={"pre_migration_backup": False})
    monkeypatch.setattr(config_module, "get_settings", lambda: off)
    called: list[int] = []
    monkeypatch.setattr(backup_service, "create_backup_job", lambda *a, **k: called.append(1) or {})
    await backup_service.pre_migration_backup_hook(hold_maintenance_lock=True)(["x"])
    assert called == []


async def test_boot_hook_refuses_while_another_maintenance_op_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Boot (lock not held) must not run a backup concurrently with a restore."""
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    hook = backup_service.pre_migration_backup_hook(hold_maintenance_lock=True)
    with maintenance_lock(), pytest.raises(MaintenanceBusyError):
        await hook(["x"])


# ------------------------------ R-06 disk alert ------------------------------

_Usage = namedtuple("_Usage", "total used free")  # noqa: PYI024 - mirrors shutil's result


def _fake_usage(total_gib: float, free_gib: float):  # type: ignore[no-untyped-def]
    gib = 1024**3
    return lambda _path: _Usage(
        int(total_gib * gib), int((total_gib - free_gib) * gib), int(free_gib * gib)
    )


def test_disk_state_thresholds(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 50))
    ok = health_service.disk_state(tmp_path)
    assert ok is not None and not ok.is_low and ok.free_percent == 50.0

    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 1.5))  # < 2 GiB
    assert health_service.disk_state(tmp_path).is_low  # type: ignore[union-attr]

    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(1000, 40))  # 4% < 5%
    assert health_service.disk_state(tmp_path).is_low  # type: ignore[union-attr]

    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(1000, 60))  # 6% and 60 GiB
    assert not health_service.disk_state(tmp_path).is_low  # type: ignore[union-attr]


def test_disk_state_measures_nearest_existing_parent(tmp_path: Path) -> None:
    state = health_service.disk_state(tmp_path / "not" / "created" / "yet")
    assert state is not None and state.total_bytes > 0


def test_disk_state_unreadable_is_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def deny(_path: object) -> object:
        raise PermissionError("nope")

    monkeypatch.setattr(shutil, "disk_usage", deny)
    assert health_service.disk_state(tmp_path) is None


def _count(report: dict[str, object], rule_key: str) -> int:
    findings = report["findings"]
    assert isinstance(findings, dict)
    return int(findings[rule_key])


async def test_disk_space_low_alert_lifecycle(
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Inert without BACKUP_PATH (same contract as backup_overdue).
    monkeypatch.delenv("BACKUP_PATH", raising=False)
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 0.5))
    assert (
        _count(await alerts_service.evaluate_branch(db_session, branch.id), "disk_space_low") == 0
    )

    monkeypatch.setenv("BACKUP_PATH", str(tmp_path))
    fired = await alerts_service.evaluate_branch(db_session, branch.id)
    assert _count(fired, "disk_space_low") == 1
    listed = (await alerts_service.list_alerts(db_session, branch_id=branch.id, status="active"))[
        "alerts"
    ]
    assert isinstance(listed, list)
    alert = next(a for a in listed if a["rule_key"] == "disk_space_low")
    assert alert["severity"] == "critical"
    assert alert["params"]["volume"] == "primary" and alert["params"]["free_gb"] == "0.5"

    # Re-evaluation dedups; space freed => resolved.
    again = await alerts_service.evaluate_branch(db_session, branch.id)
    assert _count(again, "disk_space_low") == 1
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 60))
    cleared = await alerts_service.evaluate_branch(db_session, branch.id)
    assert _count(cleared, "disk_space_low") == 0
    remaining = (
        await alerts_service.list_alerts(db_session, branch_id=branch.id, status="active")
    )["alerts"]
    assert all(a["rule_key"] != "disk_space_low" for a in remaining)  # type: ignore[union-attr]


# ------------------------------ R-07 health endpoint ------------------------------


async def _seed_role_user(
    db_session: AsyncSession, role_code: str, branch_id: uuid.UUID
) -> str:
    from pharmaos_api.models import UserBranch
    from pharmaos_api.security.passwords import hash_password

    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"{role_code}_{uuid.uuid4().hex[:8]}"
    user = User(
        username=username,
        full_name=f"م {role_code}",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.flush()
    # THE MEMBERSHIP IS THE POINT: the strict branch world grants exactly what a test grants, so a
    # seed that creates the user and no membership measures E-AUTH-006, not what the test is about.
    db_session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await db_session.commit()
    return username


async def _login(client: httpx.AsyncClient, username: str) -> None:
    r = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "T3st@user!"}
    )
    assert r.status_code == 200, r.text


async def test_health_details_requires_settings_view(
    client: httpx.AsyncClient, db_session: AsyncSession, seeded_user: dict, branch: Branch
) -> None:
    params = {"branch_id": str(branch.id)}
    assert (await client.get("/api/v1/system/health-details", params=params)).status_code == 401

    await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    assert (await client.get("/api/v1/system/health-details", params=params)).status_code == 403

    await _login(client, await _seed_role_user(db_session, "pharmacist", branch.id))
    assert (await client.get("/api/v1/system/health-details", params=params)).status_code == 403

    await _login(client, await _seed_role_user(db_session, "super_admin", branch.id))
    ok = await client.get("/api/v1/system/health-details", params=params)
    assert ok.status_code == 200, ok.text


async def test_health_details_report_shape_and_honesty(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # The default installation: no ETA credentials and no simulator flag. That is exactly the
    # state a pharmacy is in between installing and finishing its ETA setup, so it is pinned
    # here instead of inherited: a runner that happens to carry credentials still tests it.
    settings = config_module.get_settings()
    monkeypatch.setattr(settings, "eta_client_id", None)
    monkeypatch.setattr(settings, "compliance_simulator_enabled", False)
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 0.5))
    await _login(client, await _seed_role_user(db_session, "super_admin", branch.id))
    r = await client.get("/api/v1/system/health-details", params={"branch_id": str(branch.id)})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    sections = data["sections"]

    assert set(sections) == {"database", "backup", "disk", "compliance", "alerts", "printer"}
    assert sections["database"]["status"] == "ok"
    assert sections["database"]["schema_version"].startswith(
        backup_service.SUPPORTED_SCHEMA_VERSION
    )
    assert sections["database"]["schema_matches_app"] is True

    # Empty backup dir: never backed up is critical, and low disk is critical.
    assert sections["backup"]["status"] == "critical"
    assert sections["backup"]["newest_verified_file"] is None
    assert sections["disk"]["status"] == "critical"
    assert data["overall"] == "critical"

    # Honesty: an adapter that cannot submit must not read as "real and fine". This used to be
    # a single boolean, and "not simulated" was true both of a provisioned adapter and of no
    # adapter at all, so this exact branch reported simulated=False and the section said ok.
    assert set(sections["compliance"]["ereceipt"]) == {
        "pending",
        "failed",
        "simulated",
        "mode",
        "can_submit",
        "reason",
    }
    assert sections["compliance"]["ereceipt"]["mode"] == "unconfigured"
    assert sections["compliance"]["ereceipt"]["simulated"] is False
    assert sections["compliance"]["ereceipt"]["can_submit"] is False
    assert sections["compliance"]["ereceipt"]["reason"]
    assert sections["compliance"]["status"] == "warning"
    # EDA still runs its local simulator, and says so; printer never claims to be verified.
    assert sections["compliance"]["tt"]["simulated"] is True
    assert sections["printer"]["verified"] is False


async def test_health_details_report_the_simulator_as_the_simulator(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The development flag: a stand-in that accepts everything, and cannot submit."""
    settings = config_module.get_settings()
    monkeypatch.setattr(settings, "eta_client_id", None)
    monkeypatch.setattr(settings, "compliance_simulator_enabled", True)
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 60))
    await _login(client, await _seed_role_user(db_session, "super_admin", branch.id))
    r = await client.get("/api/v1/system/health-details", params={"branch_id": str(branch.id)})
    assert r.status_code == 200, r.text
    sections = r.json()["data"]["sections"]

    ereceipt = sections["compliance"]["ereceipt"]
    assert ereceipt["mode"] == "simulator"
    assert ereceipt["simulated"] is True
    assert ereceipt["can_submit"] is False
    assert "simulator" in ereceipt["reason"]
    assert sections["compliance"]["status"] == "warning"


async def test_health_details_report_a_provisioned_eta_adapter(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A branch with every ETA setting and both keystore secrets: the one state that can submit."""
    from pharmaos_api.security import keystore

    settings = config_module.get_settings()
    for name, value in {
        "eta_identity_url": "https://id.preprod.eta.gov.eg",
        "eta_api_url": "https://api.preprod.invoicing.eta.gov.eg",
        "eta_portal_url": "https://preprod.invoicing.eta.gov.eg",
        "eta_client_id": "client-id",
        "eta_pos_serial": "POS-1",
        "eta_pos_os_version": "Windows 11",
        "eta_pos_model_framework": "1",
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(settings, "compliance_simulator_enabled", False)
    secrets = {"ETA_CLIENT_SECRET": "client-secret", "ETA_PRESHARED_KEY": "pre-shared-key"}
    real_get_secret = keystore.get_secret

    def eta_secrets(entry: str) -> str | None:
        # Everything else still comes from the real keystore: the JWT keys live there too, and a
        # blanket None logs every request out instead of provisioning ETA.
        if entry in secrets:
            return secrets[entry]
        return real_get_secret(entry)

    monkeypatch.setattr(keystore, "get_secret", eta_secrets)
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 60))
    await _login(client, await _seed_role_user(db_session, "super_admin", branch.id))
    r = await client.get("/api/v1/system/health-details", params={"branch_id": str(branch.id)})
    assert r.status_code == 200, r.text
    sections = r.json()["data"]["sections"]

    ereceipt = sections["compliance"]["ereceipt"]
    assert ereceipt["mode"] == "credentials_configured"
    assert ereceipt["simulated"] is False
    assert ereceipt["can_submit"] is True
    assert ereceipt["reason"] is None
    assert sections["compliance"]["status"] == "ok"


def test_adapter_state_distinguishes_no_adapter_from_a_real_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The classifier behind the section, at the one place the old boolean could not reach."""
    from pharmaos_api.security import keystore
    from pharmaos_api.services.compliance import eta_adapter

    settings = config_module.get_settings()
    monkeypatch.setattr(settings, "eta_client_id", None)
    monkeypatch.setattr(settings, "compliance_simulator_enabled", False)
    unconfigured = eta_adapter.adapter_state()
    assert (unconfigured.mode, unconfigured.can_submit) == ("unconfigured", False)
    assert unconfigured.reason

    monkeypatch.setattr(settings, "compliance_simulator_enabled", True)
    simulated = eta_adapter.adapter_state()
    assert (simulated.mode, simulated.can_submit) == ("simulator", False)

    # Half a credential: a client id with no secrets is a configuration fault, not a working
    # adapter, and the reason has to name the missing entries or the engineer is back to guessing.
    monkeypatch.setattr(settings, "eta_client_id", "client-id")
    monkeypatch.setattr(settings, "compliance_simulator_enabled", False)
    monkeypatch.setattr(keystore, "get_secret", lambda entry: None)
    half = eta_adapter.adapter_state()
    assert (half.mode, half.can_submit) == ("unconfigured", False)
    assert "ETA_CLIENT_SECRET" in (half.reason or "")


async def test_an_eda_endpoint_without_a_transport_is_not_a_configured_channel(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The EDA HTTP adapter raises on every report, so selecting it is not "configured".

    Same rule as ETA: "not the simulator" is not "configured". The adapter is injected rather than
    reached through a setting, because `eda_tt_api_base` is not a Settings field: no configuration
    selects the HTTP adapter today, and this pins the classifier for the day one does.
    """
    from pharmaos_api.services.compliance import eda_tt_adapter

    monkeypatch.setattr(eda_tt_adapter, "get_adapter", eda_tt_adapter.HttpEdaTtAdapter)
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 60))
    await _login(client, await _seed_role_user(db_session, "super_admin", branch.id))

    sections = (
        await client.get("/api/v1/system/health-details", params={"branch_id": str(branch.id)})
    ).json()["data"]["sections"]
    # The simulator is not what would run, so the section must not call it one.
    assert sections["compliance"]["tt"]["simulated"] is False

    health = (await client.get("/api/v1/system/operational-health")).json()["data"]
    eda = health["services"]["eda"]
    assert eda["mode"] == "unconfigured"
    assert eda["state"] != "ready"
    assert eda["detail"]


async def test_health_details_green_with_fresh_backup_and_space(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    seeded_user: dict,
    branch: Branch,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(backup_service, "default_backup_dir", lambda: tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", _fake_usage(100, 60))
    fresh = tmp_path / "pharmaos_20260101T000000Z.pharmaos-backup"
    fresh.write_bytes(b"x")
    backup_service.write_checksum(fresh)
    backup_service.record_backup_success(tmp_path, fresh)

    await _login(client, await _seed_role_user(db_session, "super_admin", branch.id))
    r = await client.get("/api/v1/system/health-details", params={"branch_id": str(branch.id)})
    assert r.status_code == 200, r.text
    sections = r.json()["data"]["sections"]
    assert sections["backup"]["status"] == "ok"
    assert sections["backup"]["last_job"]["status"] == "success"
    assert sections["disk"]["status"] == "ok"
    assert sections["disk"]["volumes"][0]["free_percent"] == 60.0


# ------------------------- R-05 boot path (main.py wiring) -------------------------


async def test_boot_migrations_are_gated_by_the_backup(
    scratch_dsn: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real boot function: backup fails => pending migration NOT applied and
    boot survives; backup ok => hook sees the pending version, then it applies."""
    from pharmaos_api import main as main_module
    from pharmaos_api import migrations_runner

    dsn = str(scratch_dsn)
    _write(tmp_path, "20260101000100_alpha.sql", "CREATE TABLE alpha (id int);")
    await asyncio.to_thread(
        run_migrations, dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path)
    )
    _write(tmp_path, "20260101000200_beta.sql", "CREATE TABLE beta (id int);")

    # A real Settings object, not a hand-built namespace: the boot path reads
    # pharmaos_env, resolved_database_url, disk_free_min_bytes and whatever it
    # grows next, and a stand-in silently breaks the moment one is added. An
    # explicit DATABASE_URL is honoured only off a production device, and the
    # only environment the boot path skips is "test", so "development" exercises
    # exactly the same code.
    settings = config_module.Settings(pharmaos_env="development", database_url=dsn)
    assert settings.resolved_database_url == dsn
    monkeypatch.setattr(config_module, "get_settings", lambda: settings)
    monkeypatch.setattr(migrations_runner, "default_migrations_dir", lambda: _migs(tmp_path))
    monkeypatch.setattr(migrations_runner, "default_seeds_dir", lambda: _seeds(tmp_path))

    seen: list[tuple[list[str], bool]] = []
    mode = {"fail": True}

    def fake_factory(*, hold_maintenance_lock: bool):  # type: ignore[no-untyped-def]
        assert hold_maintenance_lock is True  # boot does not own the lock

        async def hook(pending: list[str]) -> None:
            seen.append((pending, mode["fail"]))
            if mode["fail"]:
                raise backup_service.BackupError("no space left on device")

        return hook

    monkeypatch.setattr(backup_service, "pre_migration_backup_hook", fake_factory)

    await main_module._run_boot_migrations()  # must not raise (non-fatal)
    assert not await _table_exists(dsn, "beta")

    mode["fail"] = False
    await main_module._run_boot_migrations()
    assert await _table_exists(dsn, "beta")
    assert [p for p, _ in seen] == [["20260101000200_beta"], ["20260101000200_beta"]]


async def test_boot_migrations_surface_a_programming_error(
    client: httpx.AsyncClient,
    scratch_dsn: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A defect in this build must not be swallowed as "non-fatal".

    The launch-audit defect: the boot path read a settings field that did not
    exist, the AttributeError vanished into the old catch-all, migrations never
    ran and the API booted on a stale schema with one log line. Now the device
    is reported not ready, naming the error, instead of serving quietly.
    """
    from pharmaos_api import main as main_module
    from pharmaos_api import migrations_runner
    from pharmaos_api.services import readiness, upgrade_gate

    dsn = str(scratch_dsn)
    _write(tmp_path, "20260101000100_alpha.sql", "CREATE TABLE alpha (id int);")
    await asyncio.to_thread(
        run_migrations, dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path)
    )
    _write(tmp_path, "20260101000200_beta.sql", "CREATE TABLE beta (id int);")

    settings = config_module.Settings(pharmaos_env="development", database_url=dsn)
    monkeypatch.setattr(config_module, "get_settings", lambda: settings)
    monkeypatch.setattr(migrations_runner, "default_migrations_dir", lambda: _migs(tmp_path))
    monkeypatch.setattr(migrations_runner, "default_seeds_dir", lambda: _seeds(tmp_path))
    # The defect itself: the boot path reads a settings field that does not exist.
    del settings.__dict__["disk_free_min_bytes"]

    upgrade_gate.clear_block()
    try:
        await main_module._run_boot_migrations()  # must not raise: the process stays up
        assert not await _table_exists(dsn, "beta")  # nothing was half-applied

        # Flagged, not silent: readiness names the defect.
        report = await readiness.check_readiness()
        assert report["status"] == "unavailable"
        assert report["reason"] == upgrade_gate.BOOT_MIGRATION_ERROR
        assert "AttributeError" in str(report["detail"])
        assert "disk_free_min_bytes" in str(report["detail"])

        # The endpoint the launcher reads is the 503 that stops boot, so the
        # pharmacy sees the reason instead of a window onto a stale schema.
        monkeypatch.undo()
        response = await client.get("/api/v1/health/ready")
        assert response.status_code == 503
        assert response.json()["data"]["reason"] == upgrade_gate.BOOT_MIGRATION_ERROR
    finally:
        upgrade_gate.clear_block()


async def test_failed_backup_still_boots_on_the_old_schema(
    scratch_dsn: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deliberate fail-open, kept: no backup means no migration and a
    serving API on the old schema — an old schema that still sells beats a
    half-upgraded pharmacy. Readiness names the backup as the reason, and never
    as a defect in this build."""
    from pharmaos_api import main as main_module
    from pharmaos_api import migrations_runner
    from pharmaos_api.services import readiness, upgrade_gate

    dsn = str(scratch_dsn)
    _write(tmp_path, "20260101000100_alpha.sql", "CREATE TABLE alpha (id int);")
    await asyncio.to_thread(
        run_migrations, dsn, migrations_dir=_migs(tmp_path), seeds_dir=_seeds(tmp_path)
    )
    _write(tmp_path, "20260101000200_beta.sql", "CREATE TABLE beta (id int);")

    settings = config_module.Settings(
        pharmaos_env="development", database_url=dsn, disk_free_min_bytes=1
    )
    monkeypatch.setattr(config_module, "get_settings", lambda: settings)
    monkeypatch.setattr(migrations_runner, "default_migrations_dir", lambda: _migs(tmp_path))
    monkeypatch.setattr(migrations_runner, "default_seeds_dir", lambda: _seeds(tmp_path))

    def failing_backup(*_args: object, **_kwargs: object) -> object:
        raise backup_service.BackupError("no space left on device")

    # The real hook the runner calls, with only the dump itself failing: it
    # refuses to migrate instead of upgrading without a safety backup.
    monkeypatch.setattr(backup_service, "create_backup_job", failing_backup)

    upgrade_gate.clear_block()
    try:
        await main_module._run_boot_migrations()  # must not raise: the API keeps serving
        assert not await _table_exists(dsn, "beta")  # the pending migration did not run

        conn = await asyncpg.connect(dsn)
        try:
            versions = {
                row["version"]
                for row in await conn.fetch("SELECT version FROM _pharmaos_migrations")
            }
        finally:
            await conn.close()
        assert versions == {"20260101000100_alpha"}  # still exactly the schema it was on

        # The reason is the backup: not a bare schema mismatch (the installer
        # would have no idea why the upgrade never ran) and not a build defect.
        block = upgrade_gate.last_block()
        assert block is not None
        assert block["reason"] == upgrade_gate.BACKUP_FAILED
        assert "no space left on device" in str(block["detail"])

        report = await readiness.check_readiness()
        assert report["status"] == "unavailable"
        assert report["reason"] == "upgrade_backup_failed"
        assert "no space left on device" in str(report["detail"])
    finally:
        upgrade_gate.clear_block()


async def test_unreachable_database_is_not_a_build_defect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A database that is down is an environment failure, not a programming
    error: boot survives, nothing is flagged as a defect in this build, and
    readiness keeps reporting db_unreachable for it."""
    from pharmaos_api import main as main_module
    from pharmaos_api import migrations_runner
    from pharmaos_api.services import upgrade_gate

    settings = config_module.Settings(
        pharmaos_env="development",
        # Nothing listens on port 1: the connect is refused, not slow.
        database_url="postgresql://postgres@127.0.0.1:1/pharmaos_qa_down",
        disk_free_min_bytes=1,
    )
    monkeypatch.setattr(config_module, "get_settings", lambda: settings)
    monkeypatch.setattr(migrations_runner, "default_migrations_dir", lambda: _migs(tmp_path))
    monkeypatch.setattr(migrations_runner, "default_seeds_dir", lambda: _seeds(tmp_path))

    upgrade_gate.clear_block()
    try:
        await main_module._run_boot_migrations()  # must not raise
        assert upgrade_gate.last_block() is None  # not reported as a build defect
    finally:
        upgrade_gate.clear_block()
