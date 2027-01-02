# IT NEEDS CLIENT TOOLS THAT MATCH THE SERVER, WHICH A SANDBOX OFTEN DOES NOT HAVE. The product
# refuses `pg_dump` 14 against a 17 server ("the client tools must match the server's major
# version"), so a box carrying only the v14 client runs none of the lifecycle here even with
# initdb 17 present. Green locally therefore cannot mean green for this file: its assertions are
# proved by the API gate's sweep inside the gate image, where it is chunk 39 (`api gate:
# COMPLETE - 238 of 238 chunks pass`), and that verdict is the required check "API gate verdict
# (a completed certificate names this commit)".
"""The device cluster-level restore (decision 11) — full lifecycle.

Scenario: a live cluster with real migrations, a user and an ENCRYPTED
customer field is backed up, then destroyed; the safe restore path builds a
staging cluster with the runtime contract, verifies schema + counts + a real
encrypted-field decryption, and only then promotes (with a rollback point).

Requires PostgreSQL server binaries (initdb/pg_ctl) — CI installs them; dev
machines without PG self-skip. Sync test: restore_to_cluster drives asyncio."""

import asyncio
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
from pathlib import Path

import asyncpg
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from pharmaos_api import pg_bin
from pharmaos_api.migrations_runner import run_migrations
from pharmaos_api.security import crypto, keystore
from pharmaos_api.services import backup_service
from pharmaos_api.timeutil import pharmacy_today
from tests.rbac_seed_support import fetch_permission_codes as _fetch_permission_codes
from tests.rbac_seed_support import seeded_permission_codes as _seeded_permission_codes

_DB_PASSWORD = "R3store!Test#42"
# The live cluster each test starts used to sit on a hardcoded 55432, so the four tests in this
# file raced for it: one had not released the port before the next began, and the next failed with
# "could not bind IPv4 address" - which reads as a product failure in the backup path, the worst
# possible false alarm for a file whose subject is a restore. Each test now takes a port the kernel
# actually gave it. Not serialised and not retried: those hide the collision instead of removing it.
_LIVE_PORT = 0


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(autouse=True)
def _fresh_live_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test gets its own free port, bound and released before the test starts."""
    monkeypatch.setattr(sys.modules[__name__], "_LIVE_PORT", _free_port())


def _initdb_path() -> str | None:
    """initdb for THIS platform: PG_BIN_DIR first, then PATH, POSIX or Windows name.

    The old check only looked for ``initdb.exe`` under PG_BIN_DIR, so a Linux box
    with PG_BIN_DIR set (or with the binaries on PATH) skipped this whole file
    silently while claiming it "needs PostgreSQL server binaries".
    """
    env = os.environ.get("PG_BIN_DIR")
    if env:
        for name in ("initdb", "initdb.exe"):
            candidate = Path(env) / name
            if candidate.is_file():
                return str(candidate)
        return None
    return shutil.which("initdb") or shutil.which("initdb.exe")


def _pg_server_available() -> tuple[bool, str]:
    initdb = _initdb_path()
    if initdb is None:
        return False, (
            "needs PostgreSQL server binaries (initdb/pg_ctl): set PG_BIN_DIR or put them on PATH"
        )
    try:
        out = subprocess.run(
            [initdb, "--version"], capture_output=True, text=True, check=False, timeout=20
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"cannot run {initdb}: {exc}"
    match = re.search(r"(\d+)", out.stdout or out.stderr or "")
    major = int(match.group(1)) if match else 0
    if major < 17:
        # Not a silent skip: the restore path calls
        # `initdb --locale-provider=builtin`, which PostgreSQL 17 introduced.
        return False, (
            f"needs PostgreSQL 17+ server binaries (restore calls initdb "
            f"--locale-provider=builtin); {initdb} reports {major or 'unknown'}"
        )
    return True, ""


_PG_AVAILABLE, _PG_SKIP_REASON = _pg_server_available()
pytestmark = pytest.mark.skipif(not _PG_AVAILABLE, reason=_PG_SKIP_REASON)


def _dsn(db: str) -> str:
    return backup_service._dsn("pharmaos", _DB_PASSWORD, _LIVE_PORT, db)


def _run(coro: object) -> object:
    return asyncio.run(coro)  # type: ignore[arg-type]


async def _seed_live(dsn: str) -> None:
    """Real schema + one user + one encrypted customer (the decrypt gate)."""
    conn = await asyncpg.connect(dsn)
    try:
        role_id = await conn.fetchval(
            "INSERT INTO roles (code, name_ar, is_system) "
            "VALUES ('super_admin', 'مالك النظام', TRUE) "
            "ON CONFLICT (code) DO UPDATE SET name_ar = EXCLUDED.name_ar RETURNING id"
        )
        await conn.execute(
            "INSERT INTO users (username, full_name, password_hash, role_id) "
            "VALUES ('restore-admin', 'مدير الاستعادة', 'x', $1)",
            role_id,
        )
        # The identifiers live on the subject since PDPL (20261220000400); the customer is
        # the account that points at it, and the restore proof follows the ciphertext there.
        await conn.execute(
            "WITH s AS ("
            "  INSERT INTO data_subjects (full_name, national_id_encrypted) "
            "  VALUES ('عميل الاستعادة', $1) RETURNING id"
            ") INSERT INTO customers (subject_id, is_active) SELECT id, TRUE FROM s",
            crypto.encrypt_field("29801011234567", context="customers.national_id"),
        )
    finally:
        await conn.close()


async def _fetch_proof(dsn: str) -> tuple[int, str | None]:
    conn = await asyncpg.connect(dsn)
    try:
        users = int(await conn.fetchval("SELECT COUNT(*) FROM users"))
        encrypted = await conn.fetchval(
            "SELECT national_id_encrypted FROM data_subjects "
            "WHERE national_id_encrypted IS NOT NULL LIMIT 1"
        )
        plaintext = (
            crypto.decrypt_field(bytes(encrypted), context="customers.national_id")
            if encrypted is not None
            else None
        )
        return users, plaintext
    finally:
        await conn.close()


def test_full_cluster_restore_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from pharmaos_api.services.backup_service import (
        _init_staging,
        _pg_ctl,
        _pg_ctl_start,
        _wait_ready,
    )

    # The keystore DB password the first-run wizard would have stored —
    # create_backup bundles it (keys.json) and initdb uses it (SCRAM).
    monkeypatch.setattr(keystore, "get_db_password", lambda: _DB_PASSWORD)

    # NOT mkdir'D: initdb makes it. On Windows initdb refuses a directory that already
    # exists, which is the line every restore test died on until 24 Dec 2026.
    live_dir = tmp_path / "pgdata"
    try:
        _init_staging(live_dir, db_user="pharmaos", db_password=_DB_PASSWORD, port=_LIVE_PORT)
        _pg_ctl_start(live_dir, tmp_path / "pg-live.log")
        _wait_ready(_LIVE_PORT)

        async def _create_live_db() -> None:
            conn = await asyncpg.connect(_dsn("postgres"))
            try:
                await conn.execute('CREATE DATABASE "pharmaos"')
            finally:
                await conn.close()

        _run(_create_live_db())
        run_migrations(_dsn("pharmaos"))
        _run(_seed_live(_dsn("pharmaos")))

        backup_file = backup_service.create_backup(tmp_path, database_url=_dsn("pharmaos"))
        exported_key = keystore.get_backup_key()
        assert exported_key is not None

        # Simulate a clean replacement device: only the owner's offline key is
        # available before restore. The encrypted backup must repopulate the
        # database password and application keys during promotion.
        for name in (
            keystore.BACKUP_KEY_NAME,
            keystore.BACKUP_KEY_IMPORTED_FLAG,
            keystore.BACKUP_KEY_EXPORTED_FLAG,
            keystore.DB_PASSWORD_NAME,
            keystore.JWT_PRIVATE_KEY_NAME,
            keystore.JWT_PUBLIC_KEY_NAME,
            keystore.ENCRYPTION_KEY_NAME,
            keystore.CLOCK_HMAC_KEY_NAME,
        ):
            keystore.delete_secret(name)
        backup_service.import_backup_key(exported_key.hex())
        assert keystore.backup_key_imported() is True

        # Disaster: the live cluster is destroyed (crash / dead disk).
        _pg_ctl(live_dir, "stop", "-m", "fast")
        shutil.rmtree(live_dir)
        # AND NOT RECREATED, BECAUSE A DISASTER RESTORE HAS NO DIRECTORY YET. The target guard
        # (_refuse_foreign_pgdata_target) explicitly allows a missing directory "for a disaster
        # restore", and this test used to mkdir it first, so the one case the guard permits was the
        # one case no test drove - and it died with a raw OSError from _init_staging's secret
        # directory. If a mkdir comes back here, this test stops covering the disaster path.
        assert not live_dir.exists()

        report = backup_service.restore_to_cluster(
            backup_file,
            pgdata_dir=live_dir,
            live_port=_LIVE_PORT,
        )

        verification = report["verification"]  # type: ignore[index]
        assert verification["users"] == 1  # type: ignore[index]
        # The expected permission count comes from the seed that was applied, so
        # adding a permission code cannot leave this assertion behind.
        seeded_permissions = _seeded_permission_codes()
        assert verification["permissions"] == len(seeded_permissions)  # type: ignore[index]
        assert verification["encrypted_field_verified"] is True  # type: ignore[index]

        # The promoted cluster serves on the live port with the restored data,
        # and the encrypted field decrypts with the RESTORED key.
        users, national_id = _run(_fetch_proof(_dsn("pharmaos")))
        assert users == 1
        assert national_id == "29801011234567"
        # Not just the count: the restored cluster holds exactly the seeded codes.
        assert _run(_fetch_permission_codes(_dsn("pharmaos"))) == seeded_permissions

        # Rollback point removed after confirmed success.
        assert not (tmp_path / "pgdata.previous").exists()
        # Keystore now carries the restored secrets (same values in this test).
        assert keystore.get_db_password() == _DB_PASSWORD
    finally:
        backup_service._stop_cluster(live_dir, tolerate_not_running=True)


def test_init_staging_creates_a_target_whose_parent_does_not_exist(tmp_path: Path) -> None:
    """A disaster restore has no pgdata directory, and the secret must not die before initdb.

    _refuse_foreign_pgdata_target allows a missing directory "for a disaster restore", and
    _init_staging then created its secret directory inside that missing parent with a bare
    mkdir: the one target the guard permits was the one that raised a raw OSError. This drives
    the exact case without a full restore, which needs a server whose client tools match it.
    """
    from pharmaos_api.services.backup_service import _init_staging

    target = tmp_path / "replacement-device" / "pgdata" / ".restore-staging-planted"
    assert not target.parent.exists(), "the case is a target whose parent is absent"
    try:
        _init_staging(target, db_user="pharmaos", db_password=_DB_PASSWORD, port=_free_port())
        assert (target / "PG_VERSION").is_file()
    finally:
        backup_service._stop_cluster(target, tolerate_not_running=True)


def _write_fake_backup(path: Path, key: bytes, meta: dict[str, object]) -> None:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        meta_bytes = json.dumps(meta).encode()
        info = tarfile.TarInfo("meta.json")
        info.size = len(meta_bytes)
        tar.addfile(info, io.BytesIO(meta_bytes))
    nonce = os.urandom(12)
    path.write_bytes(nonce + AESGCM(key).encrypt(nonce, buf.getvalue(), b"pharmaos.backup.v1"))


def test_wrong_major_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Compatibility gate (decision 9): a backup taken on a different PG major
    is rejected BEFORE anything touches a cluster."""
    key = os.urandom(32)
    monkeypatch.setattr(keystore, "get_backup_key", lambda: key)
    monkeypatch.setattr(keystore, "backup_key_imported", lambda: True)
    monkeypatch.setattr(pg_bin, "version_major", lambda _p: 17)
    monkeypatch.setattr(pg_bin, "resolve", lambda _t: Path("/usr/bin/true"))

    fake = tmp_path / f"old{backup_service.BACKUP_SUFFIX}"
    _write_fake_backup(
        fake,
        key,
        {"format": backup_service.BACKUP_FORMAT, "postgres_major": 16},
    )

    with pytest.raises(backup_service.BackupIncompatibleError, match="PostgreSQL 16"):
        backup_service.restore_to_cluster(fake, pgdata_dir=tmp_path / "pgdata")


def test_restore_never_generates_backup_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 10: with NO backup key in the keystore, restore fails loudly
    (pointing at import-key) instead of generating one that could never work."""
    monkeypatch.setattr(keystore, "get_backup_key", lambda: None)
    monkeypatch.setattr(pg_bin, "resolve", lambda _t: Path("/usr/bin/true"))
    fake = tmp_path / f"x{backup_service.BACKUP_SUFFIX}"
    fake.write_bytes(b"\x00" * 32)

    with pytest.raises(backup_service.BackupKeyMissingError, match="import-key"):
        backup_service.restore_to_cluster(fake, pgdata_dir=tmp_path / "pgdata")


def test_import_backup_key_validation() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        backup_service.import_backup_key("not-a-key")
    with pytest.raises(ValueError, match="32 bytes"):
        backup_service.import_backup_key("abc123")  # too short

    good = os.urandom(32).hex()
    backup_service.import_backup_key(good)
    assert keystore.backup_key_imported() is True
    assert keystore.get_backup_key() is not None

    # Leave the session keystore as we found it (no imported flag leaking
    # into other tests' error-message branches).
    keystore.delete_secret(keystore.BACKUP_KEY_IMPORTED_FLAG)
    keystore.delete_secret(keystore.BACKUP_KEY_EXPORTED_FLAG)


# ---------------------------------------------------------------------------
# Release-prep phase 2 — the MANDATORY restore drill with count comparison:
# back up a cluster holding a real sale, restore into a CLEAN cluster, and
# assert the restored record counts EXACTLY match the pre-disaster counts
# (items / invoices / users / audit log / movements / batches / customers).
# ---------------------------------------------------------------------------

_COUNT_TABLES = (
    "users",
    "branches",
    "medications",
    "medication_batches",
    "invoices",
    "invoice_items",
    "stock_movements",
    "audit_logs",
    "customers",
)


async def _count_all(dsn: str) -> dict[str, int]:
    conn = await asyncpg.connect(dsn)
    try:
        return {
            table: int(await conn.fetchval(f"SELECT COUNT(*) FROM {table}"))  # noqa: S608
            for table in _COUNT_TABLES
        }
    finally:
        await conn.close()


def test_restore_preserves_all_record_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pharmaos_api.config import get_settings
    from pharmaos_api.services.backup_service import (
        _init_staging,
        _pg_ctl,
        _pg_ctl_start,
        _wait_ready,
    )

    monkeypatch.setattr(keystore, "get_db_password", lambda: _DB_PASSWORD)
    # NOT mkdir'D: initdb makes it. On Windows initdb refuses a directory that already
    # exists, which is the line every restore test died on until 24 Dec 2026.
    live_dir = tmp_path / "pgdata"
    try:
        _init_staging(live_dir, db_user="pharmaos", db_password=_DB_PASSWORD, port=_LIVE_PORT)
        _pg_ctl_start(live_dir, tmp_path / "pg-live.log")
        _wait_ready(_LIVE_PORT)

        async def _create_live_db() -> None:
            conn = await asyncpg.connect(_dsn("postgres"))
            try:
                await conn.execute('CREATE DATABASE "pharmaos"')
            finally:
                await conn.close()

        _run(_create_live_db())
        run_migrations(_dsn("pharmaos"))

        # Seed REAL business data through the REAL service paths: a branch,
        # a fictional medication with stock, a cashier, and one completed
        # 10-tablet sale (invoice + items + movements + audit rows).
        _run(_seed_live(_dsn("pharmaos")))
        # The service-layer seeding + sale run through the app's SQLAlchemy
        # engine — point the cached engine/settings at THIS throwaway cluster
        # for the duration (monkeypatch restores everything at teardown).
        import pharmaos_api.db as db_mod

        monkeypatch.setenv("DATABASE_URL", _dsn("pharmaos"))
        monkeypatch.setattr(db_mod, "_engine", None)
        monkeypatch.setattr(db_mod, "_session_factory", None)
        get_settings.cache_clear()
        try:
            _run(_seed_sale(_dsn("pharmaos")))
        finally:
            # The cache refilled from the overridden env mid-test — empty it so
            # later tests rebuild from the restored environment, not from the
            # throwaway cluster (monkeypatch restores env + engine attrs).
            get_settings.cache_clear()

        before = _run(_count_all(_dsn("pharmaos")))
        assert before["invoices"] == 1 and before["invoice_items"] >= 1
        assert before["audit_logs"] >= 1

        backup_file = backup_service.create_backup(tmp_path, database_url=_dsn("pharmaos"))
        exported_key = keystore.get_backup_key()
        assert exported_key is not None

        # Clean replacement device: only the owner's offline key survives.
        for name in (
            keystore.BACKUP_KEY_NAME,
            keystore.BACKUP_KEY_IMPORTED_FLAG,
            keystore.BACKUP_KEY_EXPORTED_FLAG,
            keystore.DB_PASSWORD_NAME,
            keystore.JWT_PRIVATE_KEY_NAME,
            keystore.JWT_PUBLIC_KEY_NAME,
            keystore.ENCRYPTION_KEY_NAME,
            keystore.CLOCK_HMAC_KEY_NAME,
        ):
            keystore.delete_secret(name)
        backup_service.import_backup_key(exported_key.hex())

        # Disaster: live cluster destroyed, restore into the empty path.
        _pg_ctl(live_dir, "stop", "-m", "fast")
        shutil.rmtree(live_dir)
        live_dir.mkdir()
        backup_service.restore_to_cluster(backup_file, pgdata_dir=live_dir, live_port=_LIVE_PORT)

        after = _run(_count_all(_dsn("pharmaos")))
        assert after == before, f"restored counts differ: {before} -> {after}"
    finally:
        backup_service._stop_cluster(live_dir, tolerate_not_running=True)
        # restore_to_cluster itself calls get_settings() while the env is
        # still overridden — clear the cache once more so later tests rebuild
        # from the restored environment.
        get_settings.cache_clear()


async def _seed_sale(dsn: str) -> None:
    """One real sale through sales_service.create_sale (atomic path)."""
    import datetime as dt
    import uuid as uuid_mod
    from decimal import Decimal

    from sqlalchemy import text

    from pharmaos_api.db import get_session_factory
    from pharmaos_api.models import (
        Branch,
        Medication,
        MedicationBarcode,
        MedicationPackaging,
        User,
    )
    from pharmaos_api.security.passwords import hash_password
    from pharmaos_api.services.inventory_service import receive_batch
    from pharmaos_api.services.sales_service import SaleLine, create_sale

    factory = get_session_factory()
    async with factory() as session:
        role_id = (
            await session.execute(
                text(
                    "INSERT INTO roles (code, name_ar, is_system) "
                    "VALUES ('cashier', 'كاشير', TRUE) "
                    "ON CONFLICT (code) DO UPDATE SET name_ar = EXCLUDED.name_ar RETURNING id"
                )
            )
        ).scalar_one()
        cashier = User(
            username=f"cashier-{uuid_mod.uuid4().hex[:8]}",
            full_name="كاشير الاستعادة",
            password_hash=hash_password("R3store!Test#42"),
            role_id=role_id,
        )
        session.add(cashier)
        branch = Branch(
            name=f"فرع مقارنة {uuid_mod.uuid4().hex[:6]}", country_code="EG", currency_code="EGP"
        )
        session.add(branch)
        await session.flush()
        # THE CASHIER BELONGS TO THE BRANCH THIS SEED CREATES. Under the strict branch world a user
        # holds exactly what a test grants, and this helper makes both the user and the branch, so
        # the membership is its own to write - otherwise the sale below is refused by the branch
        # guard before it reaches the restore path the test is about.
        await session.execute(
            text(
                "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
                "ON CONFLICT (user_id, branch_id) DO NOTHING"
            ),
            {"u": cashier.id, "b": branch.id},
        )

        unit_id = (
            await session.execute(
                text(
                    "INSERT INTO units (name_ar) VALUES ('شريط') "
                    "ON CONFLICT (name_ar) DO UPDATE SET name_ar=EXCLUDED.name_ar RETURNING id"
                )
            )
        ).scalar_one()
        med = Medication(
            trade_name="GEN-TEST-RESTORE", trade_name_ar="دواء مقارنة الاستعادة (وهمي)"
        )
        session.add(med)
        await session.flush()
        strip = MedicationPackaging(
            medication_id=med.id,
            level=1,
            unit_id=unit_id,
            name_ar="شريط",
            qty_in_parent=Decimal(10),
            selling_price=Decimal("12.00"),
            is_default_sale=True,
        )
        session.add(strip)
        await session.flush()
        session.add(
            MedicationBarcode(
                medication_id=med.id,
                packaging_id=strip.id,
                barcode="6229900000999",
                is_primary=True,
            )
        )
        await session.commit()

        await receive_batch(
            session,
            actor=cashier,
            branch_id=branch.id,
            medication_id=med.id,
            batch_number=f"RESTORE-{uuid_mod.uuid4().hex[:6]}",
            expiry_date=pharmacy_today() + dt.timedelta(days=720),
            quantity=Decimal(1_000),
            purchase_price=Decimal("5.00"),
        )
        await session.commit()

        # A sale belongs to an open drawer (17 Dec). These cases only run where a
        # PostgreSQL server binary is available, so they were skipped on the lane
        # that converted the rest of the suite - which is exactly why this one was
        # missed: it is not a fixture problem, it is a sale with no drawer.
        from pharmaos_api.services import cashier_service

        if (
            await cashier_service.get_open_session(
                session, branch_id=branch.id, cashier_id=cashier.id
            )
            is None
        ):
            await cashier_service.open_session(
                session, actor=cashier, branch_id=branch.id, opening_float=Decimal("0.00")
            )

        await create_sale(
            session,
            branch_id=branch.id,
            lines=[SaleLine(barcode="6229900000999", quantity=Decimal(1))],
            cashier=cashier,
        )
        # This session is the boundary here, the way `unit_of_work()` is for the CLI:
        # since 626d922 a service flushes and the boundary commits, so a caller that
        # does not commit loses the sale when the session closes - which is how this
        # seeding silently became zero invoices and the restore proved nothing.
        await session.commit()


def test_restore_running_cluster_without_writing_pgdata_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Device layout keeps ProgramData\\PharmaOS read-only (Users:RX) while
    pgdata/, backups/, and logs/ are writable. Live-cluster restore must succeed
    without creating, renaming, or writing anything directly under parent."""
    from pharmaos_api.services.backup_service import (
        _init_staging,
        _pg_ctl_start,
        _wait_ready,
    )

    monkeypatch.setattr(keystore, "get_db_password", lambda: _DB_PASSWORD)

    data_root = tmp_path / "data_root"
    live_dir = data_root / "pgdata"
    logs_dir = data_root / "logs"
    backups_dir = data_root / "backups"
    # live_dir IS NOT CREATED HERE: initdb makes it, and on Windows it refuses a directory that
    # already exists. logs_dir and backups_dir are the product's to find, so they stay.
    data_root.mkdir(parents=True)
    logs_dir.mkdir()
    backups_dir.mkdir()

    # Simulate read-only data_root for log resolution and prevent direct writes.
    original_writable = backup_service._is_dir_writable
    monkeypatch.setattr(
        backup_service,
        "_is_dir_writable",
        lambda path: False if path == data_root else original_writable(path),
    )

    try:
        _init_staging(live_dir, db_user="pharmaos", db_password=_DB_PASSWORD, port=_LIVE_PORT)
        _pg_ctl_start(live_dir, logs_dir / "pg.log")
        _wait_ready(_LIVE_PORT)

        async def _create_live_db() -> None:
            conn = await asyncpg.connect(_dsn("postgres"))
            try:
                await conn.execute('CREATE DATABASE "pharmaos"')
            finally:
                await conn.close()

        _run(_create_live_db())
        run_migrations(_dsn("pharmaos"))
        _run(_seed_live(_dsn("pharmaos")))

        backup_file = backup_service.create_backup(backups_dir, database_url=_dsn("pharmaos"))

        # Add a second user AFTER the backup so we prove restore actually replaced
        # the running cluster in-place back to the 1-user backup snapshot.
        async def _add_post_backup_user() -> None:
            conn = await asyncpg.connect(_dsn("pharmaos"))
            try:
                role_id = await conn.fetchval("SELECT id FROM roles WHERE code = 'super_admin'")
                await conn.execute(
                    "INSERT INTO users (username, full_name, password_hash, role_id) "
                    "VALUES ('extra-user', 'مستخدم إضافي', 'x', $1)",
                    role_id,
                )
            finally:
                await conn.close()

        _run(_add_post_backup_user())
        users_before, _ = _run(_fetch_proof(_dsn("pharmaos")))
        assert users_before == 2

        report = backup_service.restore_to_cluster(
            backup_file,
            pgdata_dir=live_dir,
            live_port=_LIVE_PORT,
        )

        verification = report["verification"]  # type: ignore[index]
        assert verification["users"] == 1  # type: ignore[index]
        users_after, national_id = _run(_fetch_proof(_dsn("pharmaos")))
        assert users_after == 1
        assert national_id == "29801011234567"

        # No temporary dirs or logs created directly under data_root.
        assert {p.name for p in data_root.iterdir()} == {"backups", "logs", "pgdata"}
        assert (logs_dir / "pharmaos-pg-staging.log").is_file()
        assert (logs_dir / "pharmaos-pg.log").is_file()
        assert not (live_dir / backup_service._INPLACE_PREVIOUS_NAME).exists()
        assert not list(live_dir.glob(f"{backup_service._STAGING_PREFIX}*"))
        assert not list(live_dir.glob(f"{backup_service._OBSOLETE_PREFIX}*"))
    finally:
        backup_service._stop_cluster(live_dir, tolerate_not_running=True)


def test_restore_rollback_on_post_promotion_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If post-promotion migration fails, the live cluster must roll back intact."""
    from pharmaos_api import migrations_runner
    from pharmaos_api.services.backup_service import (
        _init_staging,
        _pg_ctl_start,
        _wait_ready,
    )

    monkeypatch.setattr(keystore, "get_db_password", lambda: _DB_PASSWORD)

    data_root = tmp_path / "data_root"
    live_dir = data_root / "pgdata"
    logs_dir = data_root / "logs"
    live_dir.mkdir(parents=True)
    logs_dir.mkdir()

    try:
        _init_staging(live_dir, db_user="pharmaos", db_password=_DB_PASSWORD, port=_LIVE_PORT)
        _pg_ctl_start(live_dir, logs_dir / "pg.log")
        _wait_ready(_LIVE_PORT)

        async def _create_live_db() -> None:
            conn = await asyncpg.connect(_dsn("postgres"))
            try:
                await conn.execute('CREATE DATABASE "pharmaos"')
            finally:
                await conn.close()

        _run(_create_live_db())
        run_migrations(_dsn("pharmaos"))
        _run(_seed_live(_dsn("pharmaos")))

        backup_file = backup_service.create_backup(tmp_path, database_url=_dsn("pharmaos"))

        async def _add_live_user() -> None:
            conn = await asyncpg.connect(_dsn("pharmaos"))
            try:
                role_id = await conn.fetchval("SELECT id FROM roles WHERE code = 'super_admin'")
                await conn.execute(
                    "INSERT INTO users (username, full_name, password_hash, role_id) "
                    "VALUES ('live-only-user', 'مستخدم حالي', 'x', $1)",
                    role_id,
                )
            finally:
                await conn.close()

        _run(_add_live_user())

        def _fail_migrations(*_args: object, **_kwargs: object) -> dict[str, object]:
            raise RuntimeError("simulated migration failure")

        monkeypatch.setattr(migrations_runner, "run_migrations", _fail_migrations)

        with pytest.raises(RuntimeError, match="simulated migration failure"):
            backup_service.restore_to_cluster(
                backup_file,
                pgdata_dir=live_dir,
                live_port=_LIVE_PORT,
            )

        users_after, _ = _run(_fetch_proof(_dsn("pharmaos")))
        assert users_after == 2
        assert not (live_dir / backup_service._INPLACE_PREVIOUS_NAME).exists()
    finally:
        backup_service._stop_cluster(live_dir, tolerate_not_running=True)


async def _schema_facts(dsn: str) -> dict[str, list[str]]:
    """The schema's SHAPE: functions, triggers and foreign keys, by name."""
    conn = await asyncpg.connect(dsn)
    try:
        functions = await conn.fetch(
            "SELECT n.nspname || '.' || p.proname AS name FROM pg_proc p"
            " JOIN pg_namespace n ON n.oid = p.pronamespace"
            " WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1"
        )
        triggers = await conn.fetch(
            "SELECT tgname AS name FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1"
        )
        foreign_keys = await conn.fetch(
            "SELECT conname AS name FROM pg_constraint WHERE contype = 'f' ORDER BY 1"
        )
        return {
            "functions": [r["name"] for r in functions],
            "triggers": [r["name"] for r in triggers],
            "foreign_keys": [r["name"] for r in foreign_keys],
        }
    finally:
        await conn.close()


async def _invoice_counter(dsn: str) -> int | None:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval(
            "SELECT last_value FROM document_number_counters WHERE doc_type = 'invoice'"
        )
    finally:
        await conn.close()


async def _free_the_generated_name(dsn: str) -> None:
    """`_seed_sale` creates a medication with a fixed name; free it for the second sale."""
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "UPDATE medications SET trade_name = trade_name || '-restored',"
            " name_key = name_key || '-restored' WHERE name_key = 'gen-test-restore'"
        )
        # The barcode is fixed too, and it is unique across the whole install.
        await conn.execute("DELETE FROM medication_barcodes WHERE barcode = '6229900000999'")
    finally:
        await conn.close()


def test_a_restored_cluster_is_usable_not_only_countable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What comes back OUT: the schema's shape, the counters, and a sale on the result.

    The row counts are already pinned by test_restore_preserves_all_record_counts. Counts
    cannot see the failures this product has actually had: a restore that left 22 of 59
    functions behind, and a restore whose role provisioning needed a human. So this asserts
    the shape (every function, trigger and foreign key by name), the invoice counter (so the
    next sale does not reissue a number the pharmacy already gave a customer), and finally
    that a NEW sale completes on the restored database - which is the only assertion that
    proves the restored cluster is a working product rather than a readable dump.

    The sale runs through the app's own session factory but connects as the cluster's owning
    user, so a GRANT dropped by --no-acl is invisible to this test: adding --no-acl to the
    pg_restore call left it green, which means the wrong mutation (ACL fidelity) was checked
    first and the counter mutation is what actually proves the assertion. ACL fidelity rests
    elsewhere - the restore fails outright when the roles are absent, which removing the role
    provisioning turns red.
    """
    from pharmaos_api.config import get_settings
    from pharmaos_api.services.backup_service import (
        _init_staging,
        _pg_ctl,
        _pg_ctl_start,
        _wait_ready,
    )

    monkeypatch.setattr(keystore, "get_db_password", lambda: _DB_PASSWORD)
    # NOT mkdir'D: initdb makes it. On Windows initdb refuses a directory that already
    # exists, which is the line every restore test died on until 24 Dec 2026.
    live_dir = tmp_path / "pgdata"
    try:
        _init_staging(live_dir, db_user="pharmaos", db_password=_DB_PASSWORD, port=_LIVE_PORT)
        _pg_ctl_start(live_dir, tmp_path / "pg-live.log")
        _wait_ready(_LIVE_PORT)

        async def _create_live_db() -> None:
            conn = await asyncpg.connect(_dsn("postgres"))
            try:
                await conn.execute('CREATE DATABASE "pharmaos"')
            finally:
                await conn.close()

        _run(_create_live_db())
        run_migrations(_dsn("pharmaos"))
        _run(_seed_live(_dsn("pharmaos")))

        import pharmaos_api.db as db_mod

        monkeypatch.setenv("DATABASE_URL", _dsn("pharmaos"))
        monkeypatch.setattr(db_mod, "_engine", None)
        monkeypatch.setattr(db_mod, "_session_factory", None)
        get_settings.cache_clear()
        try:
            _run(_seed_sale(_dsn("pharmaos")))
        finally:
            get_settings.cache_clear()

        shape_before = _run(_schema_facts(_dsn("pharmaos")))
        counter_before = _run(_invoice_counter(_dsn("pharmaos")))
        counts_before = _run(_count_all(_dsn("pharmaos")))
        assert shape_before["functions"], "no functions were created by the migrations"
        assert counter_before is not None, "the invoice counter was never created"

        backup_file = backup_service.create_backup(tmp_path, database_url=_dsn("pharmaos"))
        exported_key = keystore.get_backup_key()
        assert exported_key is not None
        for name in (
            keystore.BACKUP_KEY_NAME,
            keystore.BACKUP_KEY_IMPORTED_FLAG,
            keystore.BACKUP_KEY_EXPORTED_FLAG,
            keystore.DB_PASSWORD_NAME,
            keystore.JWT_PRIVATE_KEY_NAME,
            keystore.JWT_PUBLIC_KEY_NAME,
            keystore.ENCRYPTION_KEY_NAME,
            keystore.CLOCK_HMAC_KEY_NAME,
        ):
            keystore.delete_secret(name)
        backup_service.import_backup_key(exported_key.hex())

        _pg_ctl(live_dir, "stop", "-m", "fast")
        shutil.rmtree(live_dir)
        live_dir.mkdir()
        backup_service.restore_to_cluster(backup_file, pgdata_dir=live_dir, live_port=_LIVE_PORT)

        # 1. The shape came back whole - this is the 22-of-59-functions failure.
        shape_after = _run(_schema_facts(_dsn("pharmaos")))
        assert shape_after["functions"] == shape_before["functions"], (
            "functions missing after restore:"
            f" {sorted(set(shape_before['functions']) - set(shape_after['functions']))}"
        )
        assert shape_after["triggers"] == shape_before["triggers"], (
            "triggers missing after restore:"
            f" {sorted(set(shape_before['triggers']) - set(shape_after['triggers']))}"
        )
        assert shape_after["foreign_keys"] == shape_before["foreign_keys"], (
            "foreign keys missing after restore:"
            f" {sorted(set(shape_before['foreign_keys']) - set(shape_after['foreign_keys']))}"
        )

        # 2. The counter came back at its value: the next sale continues the sequence.
        assert _run(_invoice_counter(_dsn("pharmaos"))) == counter_before

        # 3. The restored cluster can SELL. A dump you can read is not a pharmacy.
        monkeypatch.setattr(db_mod, "_engine", None)
        monkeypatch.setattr(db_mod, "_session_factory", None)
        get_settings.cache_clear()
        try:
            _run(_free_the_generated_name(_dsn("pharmaos")))
            _run(_seed_sale(_dsn("pharmaos")))
        finally:
            get_settings.cache_clear()
        counts_after = _run(_count_all(_dsn("pharmaos")))
        assert counts_after["invoices"] == counts_before["invoices"] + 1, (
            f"a sale on the restored cluster did not book: {counts_before['invoices']} ->"
            f" {counts_after['invoices']}"
        )
    finally:
        backup_service._stop_cluster(live_dir, tolerate_not_running=True)
        get_settings.cache_clear()
