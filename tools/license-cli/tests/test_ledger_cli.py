"""The commands the owner actually runs, run the way he runs them.

`ledger_db.py`'s tests prove the operations; these prove the commands: one
`ledger issue` leaves a ledger row AND a licence file the API accepts, `ledger
customers` answers "how many paying customers" in one line, `ledger retire-check`
exits non-zero when retiring a kid would strand somebody, and the old JSONL
ledger can be imported so the count is not missing early customers.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pharmaos_license_cli.cli import main
from pharmaos_license_cli.keys import save_key_file
from pharmaos_license_cli.ledger_db import LedgerDB

api_payload = pytest.importorskip(
    "pharmaos_api.licensing.payload", reason="the file proof needs the API package installed"
)
api_keyring = pytest.importorskip("pharmaos_api.licensing.keyring")

DSN = os.environ.get("PHARMAOS_LEDGER_TEST_DSN", "").strip()
pytestmark = pytest.mark.skipif(not DSN, reason="PHARMAOS_LEDGER_TEST_DSN is not set")

PASSPHRASE = b"correct horse battery staple"
KID = "kid00001"
HWID = "PHAR-AAAA-BBBB-CCCC-DDDD"


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    import psycopg2

    conn = psycopg2.connect(DSN)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS license_ledger CASCADE")
    conn.close()
    LedgerDB(DSN).migrate()

    key_file = tmp_path / "license-signing.key"
    save_key_file(key_file, kid=KID, private_seed=os.urandom(32), passphrase=PASSPHRASE)
    monkeypatch.setenv("PHARMAOS_LICENSE_PASSPHRASE", PASSPHRASE.decode())
    monkeypatch.chdir(tmp_path)
    return key_file, tmp_path / "ledger.jsonl"


def _run(*argv: str, key_file: Path | None = None, ledger_path: Path | None = None) -> int:
    """Global options go before the subcommand, `--dsn` before the nested one —
    the same order the owner types."""
    head: list[str] = []
    if key_file is not None:
        head += ["--key-file", str(key_file)]
    if ledger_path is not None:
        head += ["--ledger", str(ledger_path)]
    return main([*head, "ledger", "--dsn", DSN, *argv])


def test_ledger_issue_writes_a_row_and_a_file_the_api_accepts(
    workspace: tuple[Path, Path],
) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key_file, _ = workspace
    code = _run(
        "issue",
        "--pharmacy", "ph-01001234", "--customer", "صيدلية النور", "--hwid", HWID,
        "--preset", "annual", "--limits", "pos_terminals=2,devices=1", "--out", "ph.license",
        key_file=key_file,
    )
    assert code == 0

    written = Path("ph.license")
    assert written.is_file()
    # The file must verify through the API's own parser, with a ring that trusts
    # this kid: that is the whole contract between the two packages.
    from pharmaos_license_cli.keys import load_key_file

    kid, seed = load_key_file(key_file, passphrase=PASSPHRASE)
    ring = api_keyring.LicenseKeyRing({kid: Ed25519PrivateKey.from_private_bytes(seed).public_key()})
    container = api_payload.parse_license_file(written.read_bytes(), keys=ring)
    assert container.kid == KID
    assert container.payload.hwid == HWID
    assert container.payload.customer == "صيدلية النور"

    # and the ledger knows the same licence, with its limits and edition
    state = LedgerDB(DSN).check(container.payload.license_id)
    assert state["status"] == "active"
    assert state["pharmacy_id"] == "ph-01001234"
    assert state["limits"] == {"pos_terminals": 2, "devices": 1}


def test_ledger_customers_answers_the_question_in_one_command(
    workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    key_file, _ = workspace
    for pharmacy in ("ph-a", "ph-b"):
        assert _run(
            "issue", "--pharmacy", pharmacy, "--hwid", HWID, "--preset", "monthly",
            key_file=key_file,
        ) == 0
    capsys.readouterr()

    assert _run("customers", "--list", key_file=key_file) == 0
    out = capsys.readouterr().out
    assert "paying customers today: 2" in out
    assert "ph-a" in out and "ph-b" in out


def test_ledger_revoke_records_it_and_signs_the_offline_notice(
    workspace: tuple[Path, Path],
) -> None:
    key_file, _ = workspace
    assert _run(
        "issue", "--pharmacy", "ph-a", "--hwid", HWID, "--preset", "annual", "--out", "a.license",
        key_file=key_file,
    ) == 0
    licence_id = api_payload.parse_license_file(
        Path("a.license").read_bytes(),
        keys=api_keyring.LicenseKeyRing(
            {KID: _public_key(key_file)}
        ),
    ).payload.license_id

    assert _run(
        "revoke", "--license-id", licence_id, "--reason", "refund", "--note", "returned",
        key_file=key_file,
    ) == 0

    assert LedgerDB(DSN).check(licence_id)["status"] == "revoked"
    notice = Path(f"revoke-{licence_id}.json")
    assert notice.is_file()
    # the notice verifies with the same key set, so it will stop the device today
    from pharmaos_api.licensing.revocation import parse_revocation_notice

    ring = api_keyring.LicenseKeyRing({KID: _public_key(key_file)})
    assert parse_revocation_notice(notice.read_bytes(), keys=ring).payload.reason == "refund"


def test_retire_check_exits_non_zero_while_a_live_licence_depends_on_the_kid(
    workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    key_file, _ = workspace
    assert _run(
        "issue", "--pharmacy", "ph-a", "--hwid", HWID, "--preset", "annual", key_file=key_file
    ) == 0
    capsys.readouterr()
    assert _run("retire-check", "--kid", KID, key_file=key_file) == 1
    assert "DO NOT retire" in capsys.readouterr().out


def test_the_old_jsonl_ledger_can_be_imported_so_early_customers_are_counted(
    workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    key_file, jsonl = workspace
    now = datetime.now(UTC)
    jsonl.write_text(
        '{"license_id": "LIC-2026-000900", "customer": "صيدلية قديمة", '
        f'"hwid": "{HWID}", "kind": "subscription", '
        f'"issued_at": "{(now - timedelta(days=10)).isoformat().replace("+00:00", "Z")}", '
        f'"valid_until": "{(now + timedelta(days=355)).isoformat().replace("+00:00", "Z")}", '
        '"features": [], "file": "LIC-2026-000900.license", "kid": "kidold01", '
        f'"created_at": "{now.isoformat().replace("+00:00", "Z")}"}}\n',
        encoding="utf-8",
    )
    capsys.readouterr()

    assert _run(
        "import-jsonl", "--file", str(jsonl), key_file=key_file, ledger_path=jsonl
    ) == 0
    capsys.readouterr()
    assert _run("customers", key_file=key_file) == 0
    assert "paying customers today: 1" in capsys.readouterr().out
    # importing twice is a no-op, not a duplicate customer
    assert _run("import-jsonl", "--file", str(jsonl), key_file=key_file) == 0
    assert "already present 1" in capsys.readouterr().out


def _public_key(key_file: Path) -> object:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from pharmaos_license_cli.keys import load_key_file

    _, seed = load_key_file(key_file, passphrase=PASSPHRASE)
    return Ed25519PrivateKey.from_private_bytes(seed).public_key()


def test_show_with_a_pharmacy_prints_the_event_history(
    workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    key_file, _ = workspace
    assert _run(
        "issue", "--pharmacy", "ph-a", "--hwid", HWID, "--preset", "annual", key_file=key_file
    ) == 0
    capsys.readouterr()
    assert _run("show", "--pharmacy", "ph-a", "--events", key_file=key_file) == 0
    out = capsys.readouterr().out
    assert "history:" in out
    assert "issued" in out


def test_python_dash_m_propagates_a_refused_exit_code(
    workspace: tuple[Path, Path]
) -> None:
    """`python -m pharmaos_license_cli` used to answer 0 for a refusal, so a
    script could not tell "may retire" from "DO NOT retire"."""
    import subprocess
    import sys

    key_file, _ = workspace
    assert _run(
        "issue", "--pharmacy", "ph-a", "--hwid", HWID, "--preset", "annual", key_file=key_file
    ) == 0
    completed = subprocess.run(
        [
            sys.executable, "-m", "pharmaos_license_cli",
            "--key-file", str(key_file),
            "ledger", "--dsn", DSN, "retire-check", "--kid", KID,
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PHARMAOS_LICENSE_PASSPHRASE": PASSPHRASE.decode()},
        check=False,
    )
    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "DO NOT retire" in completed.stdout
