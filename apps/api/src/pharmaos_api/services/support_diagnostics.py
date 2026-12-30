"""Local, deliberately lossy support export. Never serialize a source object."""

import asyncio
import hashlib
import hmac
import json
import os
import platform
import re
import secrets
import shutil
import stat
import sys
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import asyncpg
import httpx

from pharmaos_api import __version__
from pharmaos_api.cli_output import say
from pharmaos_api.config import default_data_dir, get_settings, session_server_settings
from pharmaos_api.migrations_runner import default_migrations_dir
from pharmaos_api.printing.capabilities import UNKNOWN, resolve_printer

LOG_LIMIT = 500
JOB_LIMIT = 20
RECEIPT_LIMIT = 50
# Bound reads even if an older unrotated file or a huge line is in the log directory.
LOG_TAIL_BYTES = 5 * 1024 * 1024
BOOT_STAGES = ("preflight", "postgres", "api", "migrate", "web", "setup", "recovery")
RECEIPT_STATES = frozenset(
    ("pending", "building", "signed", "submitting", "submitted", "accepted", "rejected", "failed")
)
PAPER_SIZES = frozenset(("80mm", "A4", "A5"))
JOB_FAILURES = {
    "E-CAT-016": "stored_input_unavailable",
    "E-CAT-017": "import_interrupted",
    "E-CAT-018": "import_failed",
}
# Local launcher messages have no trusted severity/context fields. Emit only fixed
# event codes, never arbitrary text, captures, kwargs, or fixed-length snippets.
LAUNCHER_EVENTS = {
    "boot: preflight ports": "port_preflight",
    "boot: all ports free, skipping cleanup": "ports_available",
    "boot: postgres": "postgres_start",
    "boot: device-init (first run - initdb + keystore)": "database_init",
    "boot: spawning api & web in parallel": "services_start",
    "boot: watchdog": "watchdog_start",
    "boot: setup-status": "setup_status",
    "first-run setup complete": "setup_complete",
    "before-quit: orchestrator shutdown": "shutdown",
}
LAUNCHER_EVENT_PREFIXES = {
    "boot: busy ports detected (": "ports_busy",
    "boot: readiness ": "readiness_refused",
    "boot: recovery required (": "recovery_required",
    "boot failed at ": "startup_failed",
    "boot FAILED: ": "startup_failed",
    "main window failed to load ": "ui_load_failed",
    "shutdown: pg_ctl stop issue: ": "postgres_stop_failed",
}
LOG_PREFIX = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z) (.*)\Z", re.ASCII)
MIGRATION_ID = re.compile(r"\d{14}_[a-z0-9_]+\Z", re.ASCII)
JSON = dict[str, Any]
INTEGRITY_TARGETS = ("_pharmaos_migrations", "catalog_import_jobs", "ereceipt_queue")
INTEGRITY_METHOD = "amcheck.bt_index_check"

BLIND_SPOTS = (
    {
        "excluded": "Unstructured logs, stack traces, SQL, and job inputs and errors",
        "why": "They can contain customer data or secrets. Only launcher event codes are exported.",
    },
    {
        "excluded": "Patient names, phone numbers, addresses, products, and payment details",
        "why": "They are not needed for these checks and are never queried for the export.",
    },
    {
        "excluded": "Invoice numbers, amounts, exact times, receipt bodies, and QR data",
        "why": "Only per-file invoice aliases, queue states, attempts and row counts are needed.",
    },
    {
        "excluded": "Device paths, hostnames, printer addresses, and configuration secrets",
        "why": "They can identify the device or expose access. Printer aliases are per file.",
    },
    {
        "excluded": "Other job types, other logs and database-wide integrity coverage",
        "why": "Only the local catalog job store, launcher log and listed indexes are checked.",
    },
    {
        "excluded": "Proof of acceptance by the tax authority",
        "why": "Receipt states come from the local queue only. No remote system is contacted.",
    },
)


def _unavailable(reason: str) -> JSON:
    return {"status": "unavailable", "reason": reason}


def _alias(key: bytes, domain: str, value: object) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 512:
        return None
    return hmac.new(key, f"{domain}\0{value}".encode(), hashlib.sha256).hexdigest()


def _read_log_tail(file: Path) -> tuple[list[str], bool]:
    info = file.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise OSError("Launcher log is not a regular file")
    with file.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        start = max(0, size - LOG_TAIL_BYTES)
        if start:
            handle.seek(start - 1)
            starts_at_boundary = handle.read(1) == b"\n"
        else:
            handle.seek(0)
            starts_at_boundary = True
        data = handle.read(size - start)
    lines = data.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    if not starts_at_boundary:
        lines = lines[1:]
    return [
        line.rstrip(b"\r").decode("utf-8", errors="replace") for line in lines[-LOG_LIMIT:]
    ], bool(start)


def _project_log_line(line: str) -> JSON:
    match = LOG_PREFIX.fullmatch(line)
    if match is None:
        return {"event": "line_withheld", "utc_hour": None}
    stamp, message = match.groups()
    try:
        hour = datetime.fromisoformat(stamp).strftime("%Y-%m-%dT%H:00Z")
    except ValueError:
        hour = None
    event = LAUNCHER_EVENTS.get(message)
    if event is None:
        event = next(
            (
                code
                for prefix, code in LAUNCHER_EVENT_PREFIXES.items()
                if message.startswith(prefix)
            ),
            "line_withheld",
        )
    return {"event": event, "utc_hour": hour}


def _collect_logs(logs_dir: Path, log_unwritable: bool) -> JSON:
    newest_chunks: list[list[str]] = []
    failed = False
    truncated = False
    for filename in ("pharmaos.log", "pharmaos.log.old"):
        try:
            lines, clipped = _read_log_tail(logs_dir / filename)
        except FileNotFoundError:
            continue
        except OSError:
            failed = True
            continue
        newest_chunks.append(lines)
        truncated |= clipped
        if sum(map(len, newest_chunks)) >= LOG_LIMIT:
            break
    if not newest_chunks:
        reason = (
            "log_not_writable"
            if log_unwritable
            else "log_unreadable" if failed else "launcher_log_missing"
        )
        return {**_unavailable(reason), "source": "desktop_launcher", "limit": LOG_LIMIT}
    flat = [line for chunk in reversed(newest_chunks) for line in chunk][-LOG_LIMIT:]
    reasons = [
        code
        for condition, code in (
            (log_unwritable, "log_not_writable"),
            (failed, "log_unreadable"),
            (truncated and len(flat) < LOG_LIMIT, "tail_byte_limit"),
        )
        if condition
    ]
    entries = [_project_log_line(line) for line in flat]
    return {
        "status": "partial" if reasons else "ok",
        "reasons": reasons,
        "source": "desktop_launcher",
        "limit": LOG_LIMIT,
        "row_count": len(entries),
        "withheld_row_count": sum(e["event"] == "line_withheld" for e in entries),
        "entries": entries,
    }


def _build(build_info: Path) -> JSON:
    commit = None
    try:
        with build_info.open("rb") as handle:
            stamp = json.loads(handle.read(4096))
        candidate = stamp.get("commit") if isinstance(stamp, dict) else None
        if isinstance(candidate, str) and re.fullmatch(r"[a-f0-9]{40}", candidate):
            commit = candidate
    except (OSError, ValueError):
        pass
    section = {"version": __version__, "commit": commit}
    return (
        {"status": "ok", **section}
        if commit
        else {
            "status": "partial",
            "reason": "build_commit_unavailable",
            **section,
        }
    )


def _windows() -> JSON:
    if platform.system() != "Windows":
        return _unavailable("not_windows")
    try:
        version = platform.win32_ver()[1]
    except OSError:
        return _unavailable("windows_version_unavailable")
    if not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,7}", version):
        return _unavailable("windows_version_unavailable")
    return {"status": "ok", "version": version}


def _disk(data_dir: Path) -> JSON:
    try:
        return {
            "status": "ok",
            "scope": "device_data_volume",
            "free_bytes": shutil.disk_usage(data_dir).free,
        }
    except OSError:
        return _unavailable("data_volume_unavailable")


def _printer(settings: Any, sizes: JSON, key: bytes) -> JSON:
    if settings is None:
        return _unavailable("printer_configuration_unavailable")
    configured = bool(settings.printer_host)
    model = resolve_printer(settings.printer_model)
    result: JSON = {
        "scope": "local_escpos_device_default",
        "configured": configured,
        "printer_model": model.model if configured and model is not UNKNOWN else None,
        "printer_alias": _alias(key, "printer", settings.printer_host) if configured else None,
        "paper": sizes,
    }
    if not configured:
        return {"status": "partial", "reason": "printer_not_configured", **result}
    if sizes["status"] != "ok" or result["printer_model"] is None:
        return {"status": "partial", "reason": "printer_configuration_incomplete", **result}
    return {"status": "ok", **result}


def _project_failed_job(row: Mapping[str, Any]) -> JSON:
    return {
        "kind": "catalog_import",
        "state": "failed",
        "failure_category": JOB_FAILURES.get(row["error_code"], "unclassified"),
    }


def _project_receipt(row: Mapping[str, Any], key: bytes) -> JSON:
    attempts = row["submission_attempts"]
    return {
        "state": (state if (state := row["status"]) in RECEIPT_STATES else "unrecognized"),
        "document_type": (
            kind if (kind := row["document_type"]) in ("receipt", "credit_note") else "unrecognized"
        ),
        "attempts": attempts if type(attempts) is int and 0 <= attempts <= 2147483647 else None,
        "invoice_alias": _alias(key, "invoice", row["invoice_number"]),
    }


def _known_migrations() -> dict[str, str]:
    return {
        file.stem: file.stem.split("_", 1)[0]
        for file in default_migrations_dir().glob("*.sql")
        if MIGRATION_ID.fullmatch(file.stem)
    }


async def _schema(conn: Any) -> JSON:
    known = _known_migrations()
    if not known:
        return _unavailable("build_migration_list_unavailable")
    try:
        rows = await conn.fetch("SELECT version FROM public._pharmaos_migrations")
    except asyncpg.UndefinedTableError:
        return _unavailable("migration_ledger_missing")
    matched = {row["version"] for row in rows if row["version"] in known}
    unrecognized = len(rows) - len(matched)
    reason = (
        "unrecognized_migration"
        if unrecognized
        else "build_migrations_not_all_applied" if matched != known.keys() else None
    )
    result = {
        "applied_version": max((known[stem] for stem in matched), default=None),
        "expected_version": max(known.values()),
        "applied_row_count": len(rows),
        "unrecognized_row_count": unrecognized,
        "pending_build_count": len(known) - len(matched),
    }
    return (
        {"status": "partial", "reason": reason, **result} if reason else {"status": "ok", **result}
    )


async def _integrity(conn: Any) -> JSON:
    """Only named PK B-trees with the extension already enabled, not a DB-wide test."""
    method = {
        "engine": "postgresql",
        "method": INTEGRITY_METHOD,
        "scope": "primary_btree_indexes_on_diagnostics_tables",
        "heapallindexed": False,
        "target_table_count": len(INTEGRITY_TARGETS),
    }
    namespace = await conn.fetchval("""
        SELECT pg_catalog.quote_ident(n.nspname) FROM pg_catalog.pg_extension e
        JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace
        WHERE e.extname = 'amcheck'
    """)
    if namespace is None:
        return {**_unavailable("amcheck_not_enabled"), **method}
    indexes = await conn.fetch(
        """
        SELECT i.indexrelid AS oid FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class t ON t.oid = i.indrelid
        JOIN pg_catalog.pg_class idx ON idx.oid = i.indexrelid
        JOIN pg_catalog.pg_am am ON am.oid = idx.relam
        WHERE t.relnamespace = 'public'::pg_catalog.regnamespace
        AND t.relname = ANY($1::text[]) AND t.relkind = 'r' AND idx.relkind = 'i'
        AND i.indisprimary AND i.indisvalid AND am.amname = 'btree'
        ORDER BY t.relname
    """,
        list(INTEGRITY_TARGETS),
    )
    # quote_ident was computed by PostgreSQL, not by a source string formatter.
    # Keep dynamic identifier limited to simple extension namespaces and fail closed.
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", namespace):
        return {**_unavailable("amcheck_schema_not_supported"), **method}
    passed = failed = skipped = denied = 0
    for index in indexes:
        try:
            async with conn.transaction(readonly=True):
                await conn.execute(
                    f"SELECT {namespace}.bt_index_check($1::oid::regclass, false)", index["oid"]
                )
            passed += 1
        except asyncpg.PostgresError as exc:
            if exc.sqlstate in ("XX001", "XX002"):
                failed += 1
            elif exc.sqlstate == "42501":
                denied += 1
            else:
                skipped += 1
    coverage = {
        **method,
        "indexes_passed": passed,
        "indexes_failed": failed,
        "indexes_unchecked": len(INTEGRITY_TARGETS) - passed - failed,
    }
    if failed:
        return {"status": "failed", "reason": "corruption_reported", **coverage}
    if passed == len(INTEGRITY_TARGETS):
        return {"status": "ok", **coverage}
    reason = (
        "amcheck_execution_failed"
        if skipped
        else "amcheck_permission_denied" if denied else "target_indexes_missing"
    )
    return {"status": "partial" if passed else "unavailable", "reason": reason, **coverage}


async def _failed_jobs(conn: Any) -> JSON:
    rows = await conn.fetch("""
        SELECT error_code FROM public.catalog_import_jobs
        WHERE NOT is_deleted AND status = 'failed'
        ORDER BY COALESCE(finished_at, updated_at, created_at) DESC, id DESC LIMIT 20
    """)
    return {
        "status": "ok",
        "limit": JOB_LIMIT,
        "row_count": len(rows),
        "entries": [_project_failed_job(row) for row in rows],
    }


async def _ereceipts(conn: Any, key: bytes) -> JSON:
    rows = await conn.fetch("""
        SELECT q.status, q.document_type, q.submission_attempts, i.invoice_number
        FROM public.ereceipt_queue q LEFT JOIN public.invoices i ON i.id = q.invoice_id
        WHERE NOT q.is_deleted
        ORDER BY q.created_at DESC, q.id DESC LIMIT 50
    """)
    entries = [_project_receipt(row, key) for row in rows]
    unrecognized = any(
        e["state"] == "unrecognized"
        or e["document_type"] == "unrecognized"
        or e["attempts"] is None
        or e["invoice_alias"] is None
        for e in entries
    )
    return {
        "status": "partial" if unrecognized else "ok",
        **({"reason": "receipt_metadata_unrecognized"} if unrecognized else {}),
        "limit": RECEIPT_LIMIT,
        "row_count": len(entries),
        "entries": entries,
    }


async def _paper(conn: Any) -> JSON:
    rows = await conn.fetch("SELECT DISTINCT paper_size FROM public.settings WHERE NOT is_deleted")
    sizes = sorted(row["paper_size"] for row in rows if row["paper_size"] in PAPER_SIZES)
    if not rows:
        return _unavailable("paper_size_not_configured")
    if len(sizes) != len(rows):
        return {"status": "partial", "reason": "unrecognized_paper_size", "sizes": sizes}
    return {"status": "ok", "sizes": sizes}


async def _read_section(conn: Any, collect: Callable[..., Awaitable[JSON]], *args: Any) -> JSON:
    try:
        async with conn.transaction(readonly=True):
            return await collect(conn, *args)
    except (TimeoutError, OSError, asyncpg.PostgresError):
        return _unavailable("database_section_unavailable")


async def _database(settings: Any, key: bytes, startup: bool) -> JSON:
    result = {
        name: _unavailable("database_unavailable")
        for name in ("schema", "integrity", "failed_jobs", "e_receipts", "paper")
    }
    if startup:
        for name in ("failed_jobs", "e_receipts"):
            result[name] = _unavailable("no_verified_app_login")
    if settings is None:
        return result
    try:
        url = settings.resolved_database_url
        address = urlsplit(url)
        if (
            address.hostname not in ("127.0.0.1", "::1", "localhost")
            or "," in address.netloc
            or address.query
        ):
            return result
        conn = await asyncpg.connect(
            url,
            host="::1" if address.hostname == "::1" else "127.0.0.1",
            port=address.port or 5432,
            timeout=3,
            command_timeout=4,
            server_settings=session_server_settings(
                statement_timeout="2500",
                lock_timeout="500",
                default_transaction_read_only="on",
            ),
        )
    except Exception:  # noqa: BLE001 - config, keystore and connection fail independently of export
        return result
    try:
        result["schema"] = await _read_section(conn, _schema)
        result["integrity"] = await _read_section(conn, _integrity)
        result["paper"] = await _read_section(conn, _paper)
        if not startup:
            result["failed_jobs"] = await _read_section(conn, _failed_jobs)
            result["e_receipts"] = await _read_section(conn, _ereceipts, key)
    finally:
        # This dedicated connection has no transactions left to commit.
        conn.terminate()
    return result


async def make_report(
    data_dir: Path,
    build_info: Path,
    *,
    startup_stage: str | None = None,
    log_unwritable: bool = False,
) -> JSON:
    if startup_stage is not None and startup_stage not in BOOT_STAGES:
        raise ValueError("Unsupported startup stage")
    key = secrets.token_bytes(32)
    try:
        settings = get_settings()
    except Exception:  # noqa: BLE001 - invalid device config must not block startup diagnostics
        settings = None
    db = await _database(settings, key, startup_stage is not None)
    paper = db.pop("paper")
    context = (
        {
            "mode": "startup_failure",
            "stage": startup_stage,
            "notice": "Generated without verified database readiness or app login. "
            "Job and receipt rows were not read.",
        }
        if startup_stage is not None
        else {"mode": "owner_session"}
    )
    return {
        "format_version": 1,
        "context": context,
        "file_access": {
            "scope": "current_os_user_profile",
            "notice": "Local OS administrators and people sharing the same Windows account "
            "can access this file. Use separate Windows sign-ins on a shared till. "
            "Nothing is sent automatically.",
        },
        "app": _build(build_info),
        "schema": db["schema"],
        "logs": _collect_logs(data_dir / "logs", log_unwritable),
        "integrity": db["integrity"],
        "failed_jobs": db["failed_jobs"],
        "printer": _printer(settings, paper, key),
        "windows": _windows(),
        "disk": _disk(data_dir),
        "e_receipts": db["e_receipts"],
        "blind_spots": list(BLIND_SPOTS),
    }


def write_report(directory: Path, report: JSON) -> Path:
    """Publish one JSON atomically in a preselected user-profile directory."""
    # sys.platform, not os.name: mypy narrows a literal sys.platform comparison, so this else
    # branch is not analysed on the platform whose stubs have no os.getuid - which is the only
    # platform where the direct call is a type error, and a platform this branch never runs on.
    # _prepare_windows_directory already refuses anything that is not win32, so the guard now says
    # the same thing the callee does.
    if sys.platform == "win32":
        _prepare_windows_directory(directory)
    else:
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
            raise OSError("Export folder is not private")
    target = directory / f"pharmaos-diagnostics-{secrets.token_hex(12)}.json"
    with tempfile.NamedTemporaryFile(
        mode="w", dir=directory, encoding="utf-8", suffix=".tmp", delete=False
    ) as handle:
        temp = Path(handle.name)
        try:
            with handle:
                json.dump(report, handle, indent=2, ensure_ascii=True, allow_nan=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    return target


def _prepare_windows_directory(directory: Path) -> None:
    """Apply a protected, inheritable ACL before writing any temp file."""
    if sys.platform != "win32":
        raise OSError("Windows ACLs are unavailable")
    import ctypes
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", ctypes.c_void_p),
            ("bInheritHandle", wintypes.BOOL),
        ]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    make_descriptor = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
    make_descriptor.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    )
    create_dir = kernel.CreateDirectoryW
    create_dir.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(SecurityAttributes))
    set_acl = advapi.SetFileSecurityW
    set_acl.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p)
    kernel.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel.LocalFree.restype = ctypes.c_void_p
    sd = ctypes.c_void_p()
    # Protected (no parent ACEs), inherited by files: owner rights, SYSTEM,
    # and local administrators only. A typical non-elevated owner is its OS user.
    if not make_descriptor(
        "D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)", 1, ctypes.byref(sd), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), sd, False)
        if create_dir(str(directory), ctypes.byref(attrs)):
            return
        error = ctypes.get_last_error()
        if error != 183:  # ERROR_ALREADY_EXISTS
            raise ctypes.WinError(error)
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError("Export folder is not a plain directory")
        # DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION.
        if not set_acl(str(directory), 0x80000004, sd):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.LocalFree(sd)


def _profile() -> Path:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        # Use the OS user profile, not a destination chosen by a renderer or
        # a mutable LOCALAPPDATA environment variable. CSIDL_LOCAL_APPDATA.
        folder = ctypes.create_unicode_buffer(260)
        get_folder = ctypes.WinDLL("shell32").SHGetFolderPathW
        get_folder.argtypes = (
            wintypes.HWND,
            ctypes.c_int,
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
        )
        if get_folder(None, 0x1C, None, 0, folder):
            raise OSError("Cannot read the Windows local profile")
        return Path(folder.value)
    path = Path.home() / ".local" / "share"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _verified_owner(cookie_input: str) -> bool:
    """Use the running API's actual session guard, including revocation."""
    try:
        configured_name = get_settings().access_cookie_name
        cookies = json.loads(cookie_input)
        token = cookies.get(configured_name) if isinstance(cookies, dict) else None
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", configured_name)
            or not isinstance(token, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,8192}", token)
        ):
            return False
        with httpx.Client(trust_env=False, timeout=3, follow_redirects=False) as client:
            response = client.get(
                "http://127.0.0.1:8000/api/v1/auth/me",
                headers={"Cookie": f"{configured_name}={token}"},
            )
        if response.status_code != 200:
            return False
        payload = response.json()
        return bool(payload["success"] is True and payload["data"]["user"]["role"] == "super_admin")
    except Exception:  # noqa: BLE001 - all local authentication errors fail closed
        return False


def run_cli(startup_stage: str | None, log_unwritable: bool) -> int:
    if startup_stage is None and not _verified_owner(sys.stdin.readline(65537)):
        say("owner_session_required", file=sys.stderr)
        return 4
    if getattr(sys, "frozen", False):
        stamp = Path(sys.executable).parent.parent / "build-info.json"
    else:
        stamp = default_migrations_dir().parents[1] / "installer" / "dist" / "build-info.json"
    try:
        report = asyncio.run(
            make_report(
                default_data_dir(),
                stamp,
                startup_stage=startup_stage,
                log_unwritable=log_unwritable,
            )
        )
        file = write_report(_profile() / "PharmaOS Diagnostics", report)
    except (OSError, ValueError):
        say("diagnostics_could_not_be_saved", file=sys.stderr)
        return 1
    say(json.dumps({"path": str(file)}, ensure_ascii=True))
    return 0
