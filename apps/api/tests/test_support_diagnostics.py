"""Assert the bytes intended for support, not just individual hash helpers."""

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import asyncpg
import httpx
import pytest

from pharmaos_api.cli import build_parser
from pharmaos_api.migrations_runner import MigrationError, run_migrations
from pharmaos_api.services import support_diagnostics as diagnostics

NAME = "اختبار الخصوصية زينب DIAG-804371"
PHONE = "+1 202-555-0117"
NORMALIZED_PHONE = "12025550117"
INVOICE = "INV-TEST-PRIVACY-804371"
AMOUNT = "934721.83"
SECRET = "SYNTHETIC-DIAG-SECRET-804371"
JOB_ERROR = f"failed moving {NAME}\ncallback {PHONE}; reference {INVOICE}; {AMOUNT}; {SECRET}"
STAMP = "2026-12-16T14:05:00.000Z"
COMMIT = "dae5168961e518c3712e7c74353c2ad018bb66e7"
RECEIPT = {
    "invoice_number": INVOICE,
    "status": "pending",
    "document_type": "receipt",
    "submission_attempts": 0,
    "last_error": JOB_ERROR,
    "payload": JOB_ERROR,
}
TOP_KEYS = {
    "format_version",
    "context",
    "file_access",
    "app",
    "schema",
    "logs",
    "integrity",
    "failed_jobs",
    "printer",
    "windows",
    "disk",
    "e_receipts",
    "blind_spots",
}


@pytest.fixture
async def on_disk_install() -> AsyncIterator[str]:
    # OWNER CONNECTION, deliberately (2026-12-21): the fixture creates and drops a
    # database for the diagnostics to report on - CREATE DATABASE is the owner's
    # work and app_user may not do it. PHARMAOS_QA_OWNER_URL is that connection;
    # when it is unset the suite already runs as the owner.
    base = (
        os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ["TEST_DATABASE_URL"]
    ).rsplit("/", 1)[0]
    name = f"pharmaos_qa_support_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(base + "/postgres")
    await admin.execute(f'CREATE DATABASE "{name}"')
    dsn = base + "/" + name
    try:
        await asyncio.to_thread(run_migrations, dsn)
        yield dsn
    finally:
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


def _config(monkeypatch: pytest.MonkeyPatch, dsn: str, host: str | None = None) -> None:
    monkeypatch.setattr(
        diagnostics,
        "get_settings",
        lambda: SimpleNamespace(
            resolved_database_url=dsn,
            printer_host=host,
            printer_model="XP-N160II",
            access_cookie_name="pharmaos_access",
        ),
    )


def _stamp(tmp_path: Path) -> Path:
    stamp = tmp_path / "build-info.json"
    stamp.write_text(json.dumps({"commit": COMMIT, "do_not_copy": SECRET}), encoding="utf-8")
    return stamp


def _read(tmp_path: Path, report: dict[str, Any]) -> tuple[Path, str, dict[str, Any]]:
    file = diagnostics.write_report(tmp_path / "PharmaOS Diagnostics", report)
    raw = file.read_text(encoding="utf-8")
    return file, raw, json.loads(raw)


@pytest.mark.asyncio
async def test_fresh_migrated_install_writes_one_complete_readable_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    on_disk_install: str,
) -> None:
    _config(monkeypatch, on_disk_install)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "pharmaos.log").write_text(f"{STAMP} boot: setup-status\n", encoding="utf-8")
    file, raw, report = _read(tmp_path, await diagnostics.make_report(tmp_path, _stamp(tmp_path)))
    assert list(file.parent.iterdir()) == [file]
    assert set(report) == TOP_KEYS
    assert list(report)[-1] == "blind_spots"
    assert report["context"]["mode"] == "owner_session"
    assert "separate Windows sign-ins" in report["file_access"]["notice"]
    assert report["app"]["commit"] == COMMIT
    assert report["schema"]["status"] == "ok"
    assert report["schema"]["applied_version"] == report["schema"]["expected_version"]
    assert report["logs"]["entries"] == [{"event": "setup_status", "utc_hour": "2026-12-16T14:00Z"}]
    assert report["failed_jobs"]["entries"] == report["e_receipts"]["entries"] == []
    assert report["failed_jobs"]["row_count"] == report["e_receipts"]["row_count"] == 0
    assert report["failed_jobs"]["status"] == report["e_receipts"]["status"] == "ok"
    assert report["integrity"]["reason"] == "amcheck_not_enabled"
    assert report["printer"]["reason"] == "printer_not_configured"
    assert report["printer"]["paper"]["reason"] == "paper_size_not_configured"
    assert report["disk"]["free_bytes"] >= 0
    assert SECRET not in raw


@pytest.mark.asyncio
async def test_amcheck_runs_only_when_already_enabled_and_reports_coverage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    on_disk_install: str,
) -> None:
    _config(monkeypatch, on_disk_install)
    conn = await asyncpg.connect(on_disk_install)
    try:
        assert not await conn.fetchval("SELECT 1 FROM pg_extension WHERE extname='amcheck'")
        before = await diagnostics.make_report(tmp_path, _stamp(tmp_path))
        assert before["integrity"]["reason"] == "amcheck_not_enabled"
        assert not await conn.fetchval("SELECT 1 FROM pg_extension WHERE extname='amcheck'")
        await conn.execute("CREATE EXTENSION amcheck")  # test provisioning, not export behavior
        after = await diagnostics.make_report(tmp_path, _stamp(tmp_path))
        assert after["integrity"]["status"] == "ok", after["integrity"]
        assert after["integrity"]["indexes_passed"] == 3
        assert after["integrity"]["indexes_failed"] == 0
        assert not after["integrity"]["heapallindexed"]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_failed_migration_exports_without_verified_login(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    on_disk_install: str,
) -> None:
    _config(monkeypatch, on_disk_install)
    migrations = tmp_path / "refused-migration"
    migrations.mkdir()
    version = "20261231000000_broken_diagnostic_fixture"
    (migrations / f"{version}.sql").write_text(
        "INSERT INTO nonexistent_fixture_table VALUES (1);", encoding="utf-8"
    )
    with pytest.raises(MigrationError, match=version):
        await asyncio.to_thread(run_migrations, on_disk_install, migrations_dir=migrations)
    known = diagnostics._known_migrations()
    known[version] = "20261231000000"
    monkeypatch.setattr(diagnostics, "_known_migrations", lambda: known)

    async def forbidden(*args: object) -> None:
        pytest.fail("Startup exporter attempted to fetch customer-linked rows")

    monkeypatch.setattr(diagnostics, "_ereceipts", forbidden)
    monkeypatch.setattr(diagnostics, "_failed_jobs", forbidden)
    _, raw, report = _read(
        tmp_path, await diagnostics.make_report(tmp_path, _stamp(tmp_path), startup_stage="migrate")
    )
    assert "without verified database readiness or app login" in raw.split('"app"')[0]
    assert report["context"]["stage"] == "migrate"
    assert report["schema"]["reason"] == "build_migrations_not_all_applied"
    assert report["schema"]["pending_build_count"] == 1
    for name in ("failed_jobs", "e_receipts"):
        assert report[name] == {"status": "unavailable", "reason": "no_verified_app_login"}


@pytest.mark.asyncio
async def test_unwritable_log_directory_does_not_prevent_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _config(monkeypatch, "postgresql://test@127.0.0.1:1/test")
    (tmp_path / "logs").mkdir(mode=0o000)
    try:
        _, _, report = _read(
            tmp_path,
            await diagnostics.make_report(
                tmp_path, _stamp(tmp_path), startup_stage="preflight", log_unwritable=True
            ),
        )
    finally:
        (tmp_path / "logs").chmod(0o700)
    assert report["logs"]["status"] == "unavailable"
    assert report["logs"]["reason"] == "log_not_writable"
    assert report["schema"]["reason"] == "database_unavailable"
    assert report["e_receipts"]["reason"] == "no_verified_app_login"


@pytest.mark.asyncio
async def test_log_rotation_and_latest_job_and_receipt_limits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    on_disk_install: str,
) -> None:
    _config(monkeypatch, on_disk_install, "printer-lan.internal")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "pharmaos.log.old").write_text(
        (f"{STAMP} boot: preflight ports\n" * 399) + f"{STAMP} boot: postgres\n", encoding="utf-8"
    )
    (logs / "pharmaos.log").write_text(f"{STAMP} boot: setup-status\n" * 399, encoding="utf-8")
    conn = await asyncpg.connect(on_disk_install)
    try:
        await conn.execute(
            """
            INSERT INTO public.catalog_import_jobs
                (file_name, stored_path, file_sha256, status, error_code, error_detail, finished_at)
            SELECT $1::text, $1::text, repeat('a', 64), 'failed',
                CASE WHEN n = 27 THEN 'E-CAT-017' ELSE 'E-CAT-018' END, $1::text,
                '2026-12-16T00:00:00Z'::timestamptz + n * interval '1 minute'
            FROM generate_series(1, 27) n
        """,
            JOB_ERROR,
        )
        branch = await conn.fetchval(
            "INSERT INTO branches(name, country_code, currency_code) "
            "VALUES ('qa', 'EG', 'EGP') RETURNING id"
        )
        await conn.execute(
            """
            INSERT INTO settings (branch_id, pharmacy_name, paper_size) VALUES ($1, 'qa', '80mm')
        """,
            branch,
        )
        # invoices.created_by is NOT NULL and the database this fixture builds has no users of its
        # own, so the invoice below needs an author that exists in THIS database - a scalar subquery
        # over an empty users table is null, which is how the first attempt failed.
        author = await conn.fetchval(
            "INSERT INTO users (username, full_name, password_hash, role_id) "
            "SELECT 'qa-diagnostics', 'qa', 'x', id FROM roles LIMIT 1 RETURNING id"
        )
        await conn.execute(
            """
            WITH invoices_in AS (
                INSERT INTO public.invoices (branch_id, invoice_number, currency_code, subtotal,
                                             total, created_by, created_at, business_day)
                -- created_by is NOT NULL: an invoice has an author, and a hand-built row has to
                -- name one rather than leave the column to a default that does not exist.
                SELECT $1, $2 || n, 'EGP', 0, 0, $4,
                    '2026-12-16T00:00:00Z'::timestamptz + n * interval '1 minute',
                    -- a document records the day it belongs to; a hand-built row sets it too
                    ('2026-12-16T00:00:00Z'::timestamptz + n * interval '1 minute')::date
                FROM generate_series(1, 60) n RETURNING id, created_at
            )
            INSERT INTO public.ereceipt_queue
                (branch_id, invoice_id, status, payload, last_error,
                 submission_attempts, created_at)
            SELECT $1, id, 'failed', to_jsonb($3::text), $3,
                extract(minute from created_at)::integer, created_at FROM invoices_in
        """,
            branch,
            INVOICE,
            JOB_ERROR,
            author,
        )
    finally:
        await conn.close()
    _, raw, report = _read(tmp_path, await diagnostics.make_report(tmp_path, _stamp(tmp_path)))
    entries = report["logs"]["entries"]
    assert len(entries) == 500
    assert [x["event"] for x in entries] == (
        ["port_preflight"] * 100 + ["postgres_start"] + ["setup_status"] * 399
    )
    j = report["failed_jobs"]["entries"]
    assert [el["failure_category"] for el in j] == ["import_interrupted"] + ["import_failed"] * 19
    r = report["e_receipts"]["entries"]
    assert [el["attempts"] for el in r] == [0] + list(range(59, 10, -1))
    assert report["printer"]["paper"]["sizes"] == ["80mm"]
    assert report["printer"]["printer_model"] == "xp-n160ii"
    assert "printer-lan.internal" not in raw
    assert INVOICE not in raw and AMOUNT not in raw and SECRET not in raw


def _safety_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Supply sensitive strings in multiple source shapes, including misleading tokens."""
    _config(monkeypatch, "postgresql://test@127.0.0.1:1/test", NAME)
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "pharmaos.log").write_text(
        f"{STAMP} boot: setup-status\n{STAMP} patient action: {NAME}\n"
        f"\tcontact {PHONE}\n  {INVOICE} charge={AMOUNT}\n  auth={SECRET}\n",
        encoding="utf-8",
    )

    async def query(*args: object) -> Any:
        key = args[1]
        assert isinstance(key, bytes)
        job = diagnostics._project_failed_job(
            {"error_code": "E-CAT-018", "error_detail": JOB_ERROR}
        )
        receipt = diagnostics._project_receipt(RECEIPT, key)
        return {
            "schema": {"status": "ok"},
            "integrity": {"status": "partial"},
            "failed_jobs": {"entries": [job]},
            "e_receipts": {"entries": [receipt]},
            "paper": {"status": "ok", "sizes": ["80mm"]},
        }

    monkeypatch.setattr(diagnostics, "_database", query)
    return asyncio.run(diagnostics.make_report(tmp_path, _stamp(tmp_path)))


def _assert_absent(raw: str, parsed: dict[str, Any], forbidden: str) -> None:
    assert forbidden not in raw
    # Detect JSON escape encodings as well as clear text bytes.
    assert forbidden not in json.dumps(parsed, ensure_ascii=False)


def test_name_never_appears_even_in_multiline_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, raw, parsed = _read(tmp_path, _safety_fixture(tmp_path, monkeypatch))
    _assert_absent(raw, parsed, NAME)
    assert parsed["logs"]["withheld_row_count"] == 4


def test_phone_never_appears_even_in_job_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, raw, parsed = _read(tmp_path, _safety_fixture(tmp_path, monkeypatch))
    _assert_absent(raw, parsed, PHONE)
    _assert_absent(raw, parsed, NORMALIZED_PHONE)
    assert parsed["failed_jobs"]["entries"][0]["failure_category"] == "import_failed"


def test_invoice_number_never_appears_even_in_typed_queue_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, raw, parsed = _read(tmp_path, _safety_fixture(tmp_path, monkeypatch))
    for value in (INVOICE, AMOUNT, "93472183", SECRET):
        _assert_absent(raw, parsed, value)
    assert set(parsed["e_receipts"]["entries"][0]) == {
        "state",
        "document_type",
        "attempts",
        "invoice_alias",
    }


def test_invoice_alias_changes_between_exports_but_groups_within_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, str, str | None]] = []
    _config(monkeypatch, "postgresql://test@127.0.0.1:1/test")

    async def query(_settings: object, key: bytes, _startup: bool) -> dict[str, Any]:
        first = diagnostics._project_receipt(RECEIPT, key)["invoice_alias"]
        repeat = diagnostics._project_receipt(RECEIPT, key)["invoice_alias"]
        seen.append((first, repeat, diagnostics._alias(key, "printer", INVOICE)))
        return {"schema": {}, "integrity": {}, "failed_jobs": {}, "e_receipts": {}, "paper": {}}

    monkeypatch.setattr(diagnostics, "_database", query)
    for _ in range(2):
        asyncio.run(diagnostics.make_report(tmp_path, _stamp(tmp_path)))
    assert all(a == b and a != alias and len(a) == 64 for a, b, alias in seen)
    assert seen[0][0] != seen[1][0]


def test_owner_login_is_required_and_legacy_zip_command_is_gone(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(diagnostics, "_verified_owner", lambda _: False)
    monkeypatch.setattr(diagnostics, "_profile", lambda: tmp_path)
    with open(os.devnull, encoding="utf-8") as empty:
        monkeypatch.setattr(diagnostics.sys, "stdin", empty)
        assert diagnostics.run_cli(None, False) == 4
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["support-bundle", "--out", "old.zip"])
    assert exc.value.code == 2


@pytest.mark.parametrize(
    "role,expected", [("super_admin", True), ("branch_manager", False), ("cashier", False)]
)
def test_only_a_verified_local_owner_session_unlocks_full_export(
    monkeypatch: pytest.MonkeyPatch, role: str, expected: bool
) -> None:
    _config(monkeypatch, "")
    real_client = httpx.Client

    def local_auth(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:8000/api/v1/auth/me"
        assert request.headers["cookie"] == "pharmaos_access=synthetic.session.token"
        return httpx.Response(200, json={"success": True, "data": {"user": {"role": role}}})

    def client(**kwargs: Any) -> httpx.Client:
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return real_client(transport=httpx.MockTransport(local_auth), **kwargs)

    monkeypatch.setattr(diagnostics.httpx, "Client", client)
    assert diagnostics._verified_owner('{"pharmaos_access":"synthetic.session.token"}') is expected


def test_failed_save_cleans_stage_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def deny_replace(*_args: object) -> None:
        raise PermissionError("synthetic disk error")

    directory = tmp_path / "private"
    monkeypatch.setattr(diagnostics.os, "replace", deny_replace)
    with pytest.raises(PermissionError):
        diagnostics.write_report(directory, {"format_version": 1})
    assert list(directory.iterdir()) == []
