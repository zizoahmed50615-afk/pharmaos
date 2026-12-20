"""`pharmaos-license ledger …` — the ledger the owner actually runs.

The operations live in `ledger_db.py` and are tested there; this module is the
part that makes them usable by one person at a keyboard, because a library the
owner cannot run is not a shipped feature. Two commands do real work with side
effects worth naming:

  * `ledger issue` / `ledger reissue` write the ledger row, sign the licence file
    and print where it went — one step, so a file can never exist without a
    ledger record;
  * `ledger revoke` records the revocation AND signs the offline notice the
    device needs today, because the ledger alone does not reach a device.

`ledger customers` is the answer to "how many paying customers do I have": one
command, counted from live licences, not from the JSONL file that only knows what
was issued.
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pharmaos_license_cli import ledger as ledger_mod
from pharmaos_license_cli.canonical import canonical_json_bytes
from pharmaos_license_cli.ledger_db import IssuedLicence, LedgerDB, LedgerError
from pharmaos_license_cli.payload import CONTAINER_FORMAT, LicensePayloadV1
from pharmaos_license_cli.revocation import RevocationPayloadV1, sign_revocation_notice

PRESET_DAYS = {"trial": 14, "emergency": 7, "monthly": 31, "annual": 365}
KINDS = {"trial": "trial", "emergency": "emergency", "monthly": "subscription", "annual": "subscription"}


def _actor_default() -> str:
    """Who did it, as recorded on every event. Windows sets USERNAME, not USER —
    the owner's machine is Windows, and an actor of "owner" on every row is a
    weaker audit trail than the person's own login."""
    return os.environ.get("USER") or os.environ.get("USERNAME") or "owner"


def _dsn(args: argparse.Namespace) -> str:
    dsn = getattr(args, "dsn", None) or os.environ.get("PHARMAOS_LEDGER_DSN", "").strip()
    if not dsn:
        raise LedgerError(
            "no_dsn",
            "no ledger database: pass --dsn postgresql://… or set PHARMAOS_LEDGER_DSN",
        )
    return dsn


def _db(args: argparse.Namespace) -> LedgerDB:
    return LedgerDB(_dsn(args))


def _parse_limits(raw: str | None) -> dict[str, Any]:
    limits: dict[str, Any] = {}
    if not raw:
        return limits
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise LedgerError("bad_limits", f"limits must be key=value pairs (got {item!r})")
        key, _, value = item.partition("=")
        value = value.strip()
        limits[key.strip()] = int(value) if value.lstrip("-").isdigit() else value
    return limits


def _window(args: argparse.Namespace, now: datetime) -> tuple[datetime, str]:
    """Duration and licence kind from --preset / --months, same rules as `issue`."""
    preset = getattr(args, "preset", None)
    months = getattr(args, "months", None)
    if preset is not None and months is not None:
        raise LedgerError("bad_window", "use either --preset or --months, not both")
    if preset is not None:
        if preset not in PRESET_DAYS:
            raise LedgerError("bad_window", f"unknown preset {preset!r}")
        return now + timedelta(days=PRESET_DAYS[preset]), KINDS[preset]
    if months is not None:
        if months <= 0:
            raise LedgerError("bad_window", "--months must be positive")
        return now + timedelta(days=30 * months), "subscription"
    raise LedgerError("bad_window", "one of --preset / --months is required")


def _sign_licence(
    issued: IssuedLicence,
    *,
    private_key: Ed25519PrivateKey,
    kid: str,
    customer: str,
    kind: str,
    features: list[str],
) -> bytes:
    payload = LicensePayloadV1(
        schema_version=1,
        license_id=issued.licence_id,
        customer=customer,
        hwid=issued.hardware_id,
        issued_at=issued.issued_at,
        valid_until=issued.expires_at,
        kind=kind,  # type: ignore[arg-type]
        features=features,
    )
    signature = private_key.sign(canonical_json_bytes(payload.to_canonical_dict()))
    document = {
        "format": CONTAINER_FORMAT,
        "kid": kid,
        "payload": payload.to_canonical_dict(),
        "signature": base64.b64encode(signature).decode("ascii"),
    }
    return canonical_json_bytes(document)


def _load_signer(args: argparse.Namespace) -> tuple[str, Ed25519PrivateKey]:
    from pharmaos_license_cli import keys as keys_mod

    passphrase = keys_mod.prompt_passphrase(confirm=False)
    kid, seed = keys_mod.load_key_file(Path(args.key_file), passphrase=passphrase)
    return kid, Ed25519PrivateKey.from_private_bytes(seed)


def _write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


# -- commands ---------------------------------------------------------------
def cmd_migrate(args: argparse.Namespace) -> int:
    applied = _db(args).migrate()
    for name in applied:
        print(f"applied {name}")
    print("ledger schema is up to date")
    return 0


def cmd_issue(args: argparse.Namespace) -> int:
    db = _db(args)
    kid, private_key = _load_signer(args)
    now = datetime.now(UTC)
    expires_at, kind = _window(args, now)
    if args.issued_at is not None:
        now = datetime.fromisoformat(args.issued_at.replace("Z", "+00:00")).astimezone(UTC)
        expires_at, kind = _window(args, now)
    issued = db.issue(
        pharmacy_id=args.pharmacy,
        hardware_id=args.hwid,
        kid=kid,
        edition=args.edition,
        limits=_parse_limits(args.limits),
        expires_at=expires_at,
        actor=args.actor,
        now=now,
    )
    raw = _sign_licence(
        issued,
        private_key=private_key,
        kid=kid,
        customer=args.customer or args.pharmacy,
        kind=kind,
        features=[f.strip() for f in (args.features or "").split(",") if f.strip()],
    )
    out = _write(Path(args.out or f"{issued.licence_id}.license"), raw)
    print(f"issued {issued.licence_id} for {args.pharmacy} ({args.hwid})")
    print(f"  valid until : {issued.expires_at.isoformat().replace('+00:00', 'Z')}")
    print(f"  edition     : {issued.edition}  limits: {dict(issued.limits)}")
    print(f"  kid         : {kid}")
    print(f"  file        : {out}")
    return 0


def cmd_reissue(args: argparse.Namespace) -> int:
    db = _db(args)
    kid, private_key = _load_signer(args)
    issued = db.reissue(
        licence_id=args.license_id,
        new_hardware_id=args.hwid,
        actor=args.actor,
        reason=args.reason,
        expires_at=(
            datetime.fromisoformat(args.expires_at.replace("Z", "+00:00")).astimezone(UTC)
            if args.expires_at
            else None
        ),
    )
    raw = _sign_licence(
        issued,
        private_key=private_key,
        kid=issued.kid,
        customer=args.customer or issued.pharmacy_id,
        kind="subscription",
        features=[f.strip() for f in (args.features or "").split(",") if f.strip()],
    )
    out = _write(Path(args.out or f"{issued.licence_id}.license"), raw)
    print(f"re-issued {args.license_id} -> {issued.licence_id} on {args.hwid}")
    print(f"  {args.license_id} now reads superseded (kept, not deleted)")
    print(f"  valid until : {issued.expires_at.isoformat().replace('+00:00', 'Z')}")
    print(f"  file        : {out}")
    return 0


def cmd_revoke(args: argparse.Namespace) -> int:
    db = _db(args)
    kid, private_key = _load_signer(args)
    state = db.check(args.license_id)
    db.revoke(
        licence_id=args.license_id,
        actor=args.actor,
        reason=args.reason,
        note=args.note or "",
    )
    notice = RevocationPayloadV1(
        schema_version=1,
        license_id=args.license_id,
        hwid=state["hardware_id"],
        revoked_at=datetime.now(UTC),
        reason=args.reason,
        note=args.note or "",
    )
    out = _write(
        Path(args.out or f"revoke-{args.license_id}.json"),
        sign_revocation_notice(notice, private_key=private_key, kid=kid),
    )
    print(f"revoked {args.license_id} ({state['hardware_id']}) reason={args.reason}")
    print(f"  ledger      : revoked event appended")
    print(f"  notice      : {out}  (send it; the device stops when it is applied)")
    print("  a NEW licence id is the only way back for that pharmacy")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    db = _db(args)
    if args.pharmacy:
        rows = db.for_pharmacy(args.pharmacy)
        if not rows:
            print(f"no licences for {args.pharmacy}")
            return 1
    else:
        rows = [db.check(args.license_id)] if args.license_id else db.all_licences(args.status)
    for row in rows:
        print(
            f"{row['licence_id']}  {row['status']:<10} {row['hardware_id']}  "
            f"kid={row['kid']}  until={row['expires_at']:%Y-%m-%d}  "
            f"days={row['days_remaining']}"
            + (f"  superseded_by={row['superseded_by']}" if row.get("superseded_by") else "")
            + (f"  revoked={row['revoked_reason']}" if row.get("revoked_reason") else "")
        )
    if args.events:
        for row in rows:
            print()
            print(f"  {row['licence_id']} history:")
            for event in db.events(row["licence_id"]):
                print(
                    f"    {event['occurred_at']:%Y-%m-%d %H:%M}  {event['event_type']:<10} "
                    f"{event['actor']:<8} {event['reason'] or ''}"
                    + (
                        f" -> {event['related_license_id']}"
                        if event.get("related_license_id")
                        else ""
                    )
                )
    return 0


def cmd_customers(args: argparse.Namespace) -> int:
    db = _db(args)
    live = db.all_licences("active")
    print(f"paying customers today: {db.paying_customers()}")
    if args.list:
        for row in live:
            print(
                f"  {row['pharmacy_id']:<24} {row['licence_id']}  "
                f"until {row['expires_at']:%Y-%m-%d}  ({row['days_remaining']} days)"
            )
    if args.expiring_soon is not None:
        horizon = datetime.now(UTC) + timedelta(days=args.expiring_soon)
        soon = [r for r in live if r["expires_at"] <= horizon]
        print(f"expiring within {args.expiring_soon} days: {len(soon)}")
        for row in soon:
            print(f"  {row['pharmacy_id']:<24} {row['licence_id']}  {row['expires_at']:%Y-%m-%d}")
    return 0


def cmd_retire_check(args: argparse.Namespace) -> int:
    verdict = _db(args).retire_check(args.kid)
    print(
        f"kid {verdict['kid']}: live licences = {verdict['live_licences']} -> "
        f"{'may retire' if verdict['may_retire'] else 'DO NOT retire'}"
    )
    if not verdict["may_retire"]:
        print(
            "  retiring this kid makes those files unopenable on a build that no "
            "longer trusts it; re-issue or wait for expiry first"
        )
        return 1
    return 0


def cmd_import_jsonl(args: argparse.Namespace) -> int:
    """Bring the old JSONL ledger into the database so counts are not missing the
    customers who were issued before the ledger existed."""
    db = _db(args)
    entries = ledger_mod.read_entries(Path(args.file or args.ledger))
    imported = skipped = 0
    for entry in entries:
        licence_id = str(entry.get("license_id") or "")
        if not licence_id:
            continue
        try:
            db.check(licence_id)
            skipped += 1
            continue
        except LedgerError:
            pass
        issued_at = datetime.fromisoformat(str(entry["issued_at"]).replace("Z", "+00:00"))
        expires_at = datetime.fromisoformat(str(entry["valid_until"]).replace("Z", "+00:00"))
        db.import_licence(
            licence_id=licence_id,
            pharmacy_id=str(entry.get("customer") or licence_id),
            hardware_id=str(entry.get("hwid") or ""),
            kid=str(entry.get("kid") or "unknown"),
            edition=str(entry.get("kind") or "standard"),
            limits={},
            issued_at=issued_at,
            expires_at=expires_at,
            actor="import",
        )
        imported += 1
    print(f"imported {imported}, already present {skipped}")
    return 0


# -- wiring -----------------------------------------------------------------
def add_commands(sub: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    migrate = sub.add_parser("migrate", help="create/upgrade the ledger schema")
    migrate.set_defaults(func=cmd_migrate)

    issue = sub.add_parser("issue", help="issue a licence: ledger row + signed file")
    issue.add_argument("--pharmacy", required=True, help="pharmacy id (yours to choose)")
    issue.add_argument("--customer", help="name printed in the licence (default: the id)")
    issue.add_argument("--hwid", required=True, help="PHAR-XXXX-XXXX-XXXX-XXXX from the device")
    issue.add_argument("--preset", choices=sorted(PRESET_DAYS))
    issue.add_argument("--months", type=int)
    issue.add_argument("--edition", default="standard")
    issue.add_argument("--limits", help="key=value pairs, e.g. pos_terminals=2,devices=1")
    issue.add_argument("--features", default="")
    issue.add_argument("--actor", default=_actor_default())
    issue.add_argument("--issued-at", help="backdate, ISO-8601 (imports and rehearsals)")
    issue.add_argument("--out")
    issue.set_defaults(func=cmd_issue)

    reissue = sub.add_parser("reissue", help="replace a licence for a new device")
    reissue.add_argument("--license-id", required=True)
    reissue.add_argument("--hwid", required=True, help="the NEW device's code")
    reissue.add_argument("--reason", required=True, help="why (device replaced, disk died…)")
    reissue.add_argument("--customer")
    reissue.add_argument("--features", default="")
    reissue.add_argument("--expires-at", help="keep the old expiry by default")
    reissue.add_argument("--actor", default=_actor_default())
    reissue.add_argument("--out")
    reissue.set_defaults(func=cmd_reissue)

    revoke = sub.add_parser("revoke", help="revoke in the ledger and sign the offline notice")
    revoke.add_argument("--license-id", required=True)
    revoke.add_argument(
        "--reason", required=True, choices=["refund", "chargeback", "fraud", "terminated", "other"]
    )
    revoke.add_argument("--note", default="")
    revoke.add_argument("--actor", default=_actor_default())
    revoke.add_argument("--out")
    revoke.set_defaults(func=cmd_revoke)

    show = sub.add_parser("show", help="licence state and its event history")
    show.add_argument("--license-id")
    show.add_argument("--pharmacy")
    show.add_argument("--status", choices=["active", "expired", "revoked", "superseded"])
    show.add_argument("--events", action="store_true")
    show.set_defaults(func=cmd_show)

    customers = sub.add_parser("customers", help="how many paying customers today")
    customers.add_argument("--list", action="store_true", help="one line per live licence")
    customers.add_argument("--expiring-soon", type=int, metavar="DAYS")
    customers.set_defaults(func=cmd_customers)

    retire = sub.add_parser("retire-check", help="may this kid leave the trusted set?")
    retire.add_argument("--kid", required=True)
    retire.set_defaults(func=cmd_retire_check)

    importer = sub.add_parser("import-jsonl", help="import the old JSONL ledger")
    importer.add_argument("--file", help="default: the --ledger path")
    importer.set_defaults(func=cmd_import_jsonl)


def run(args: argparse.Namespace) -> int:
    """Entry point used by cli.main: one place that turns a LedgerError into a
    readable line and a non-zero exit instead of a traceback."""
    try:
        return int(args.func(args))
    except LedgerError as exc:
        print(f"error: {exc} ({exc.code})", file=sys.stderr)
        return 1
    except Exception as exc:  # psycopg2 connection failures etc.
        print(f"error: {exc}", file=sys.stderr)
        return 1


__all__ = ["add_commands", "run"]
