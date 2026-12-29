"""The vendor-side issuance ledger, in Postgres (append-only, server-side).

The JSONL file next door (`ledger.py`) was the owner's local CRM: one line per
issue, no events, no revocation record, no re-issue, and no answer to "which
licence does this pharmacy hold on which hardware". This module is the ledger of
record. It is the only thing that knows every licence that exists, and support
reads it instead of guessing from a customer's screenshot.

Two rules the code enforces, because the schema enforces them underneath:

  * Nothing is updated in place. `issue`, `re-issue`, `revoke` and `activate` each
    APPEND events; status is derived by the `license_state` view.
  * A pharmacy holds at most one live licence. Every write for a pharmacy takes
    `pg_advisory_xact_lock` on its id first, so two operators issuing at the same
    moment serialize instead of creating two live licences for one shop.

Rotation lives here too: `retire_check(kid)` is the question that must be asked
before a kid leaves the build's trusted set, and it is answerable only because
every issuance records its kid.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

EVENT_TYPES = ("issued", "activated", "re-issued", "revoked", "expired")
REVOKE_REASONS = ("refund", "chargeback", "fraud", "terminated", "other")


class LedgerError(RuntimeError):
    """A refused ledger operation. `code` is stable; the message is for a human."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class IssuedLicence:
    """What an issuance produced: the immutable row plus the fields to sign."""

    licence_id: str
    pharmacy_id: str
    hardware_id: str
    kid: str
    edition: str
    limits: Mapping[str, Any]
    issued_at: datetime
    expires_at: datetime

    def payload_fields(self) -> dict[str, Any]:
        return {
            "licence_id": self.licence_id,
            "pharmacy_id": self.pharmacy_id,
            "hardware_id": self.hardware_id,
            "kid": self.kid,
            "edition": self.edition,
            "limits": dict(self.limits),
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
        }


def _dict_cursor_factory() -> Any:
    """Named columns everywhere: the ledger's own view returns 18 of them and
    positional indexing is how a status ends up read from the wrong column."""
    import psycopg2.extras

    return psycopg2.extras.DictCursor


def _utc(value: datetime | None) -> datetime:
    moment = value or datetime.now(UTC)
    if moment.tzinfo is None:
        raise LedgerError("naive_timestamp", "timestamps must be timezone-aware UTC instants")
    return moment.astimezone(UTC)


class LedgerDB:
    """Operations over the `license_ledger` schema. One instance per process."""

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    # -- plumbing ---------------------------------------------------------
    @contextmanager
    def _connect(self) -> Iterator[Any]:
        import psycopg2
        import psycopg2.extras

        conn = psycopg2.connect(self._dsn)
        try:
            # The migration files carry Arabic and typographic punctuation (the
            # product's comments do), so the session must not fall back to the
            # cluster's default encoding.
            conn.set_client_encoding("UTF8")
            conn.autocommit = False
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _cursor(self) -> Iterator[Any]:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=_dict_cursor_factory()) as cur:
                yield cur
            conn.commit()

    def migrate(self) -> list[str]:
        """Apply every migration in order. Idempotent (CREATE IF NOT EXISTS)."""
        applied: list[str] = []
        files = sorted(MIGRATIONS_DIR.glob("*.sql"))
        if not files:
            raise LedgerError("no_migrations", f"no migrations found under {MIGRATIONS_DIR}")
        with self._connect() as conn:
            with conn.cursor(cursor_factory=_dict_cursor_factory()) as cur:
                for path in files:
                    cur.execute(path.read_text(encoding="utf-8"))
                    applied.append(path.name)
            conn.commit()
        return applied

    # -- operations -------------------------------------------------------
    def issue(
        self,
        *,
        pharmacy_id: str,
        hardware_id: str,
        kid: str,
        edition: str = "standard",
        limits: Mapping[str, Any] | None = None,
        expires_at: datetime,
        actor: str,
        now: datetime | None = None,
        licence_id: str | None = None,
    ) -> IssuedLicence:
        moment = _utc(now)
        expiry = _utc(expires_at)
        if expiry <= moment:
            raise LedgerError("bad_window", "expires_at must be after the issue time")
        with self._connect() as conn:
            with conn.cursor(cursor_factory=_dict_cursor_factory()) as cur:
                self._lock_pharmacy(cur, pharmacy_id)
                live = self._live_for_pharmacy(cur, pharmacy_id)
                if live is not None:
                    raise LedgerError(
                        "already_licensed",
                        f"{pharmacy_id} already holds a live licence {live['licence_id']} "
                        f"(status {live['status']}); re-issue or revoke it instead",
                    )
                new_id = licence_id or self._next_licence_id(cur, moment)
                cur.execute(
                    """
                    INSERT INTO license_ledger.licences
                        (licence_id, pharmacy_id, hardware_id, kid, edition, limits,
                         issued_at, expires_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        new_id,
                        pharmacy_id,
                        hardware_id,
                        kid,
                        edition,
                        json.dumps(dict(limits or {})),
                        moment,
                        expiry,
                    ),
                )
                self._append_event(
                    cur,
                    licence_id=new_id,
                    event_type="issued",
                    actor=actor,
                    occurred_at=moment,
                    data={"hardware_id": hardware_id, "kid": kid, "edition": edition},
                )
            conn.commit()
        return IssuedLicence(
            licence_id=new_id,
            pharmacy_id=pharmacy_id,
            hardware_id=hardware_id,
            kid=kid,
            edition=edition,
            limits=dict(limits or {}),
            issued_at=moment,
            expires_at=expiry,
        )

    def reissue(
        self,
        *,
        licence_id: str,
        new_hardware_id: str,
        actor: str,
        reason: str,
        kid: str | None = None,
        expires_at: datetime | None = None,
        now: datetime | None = None,
    ) -> IssuedLicence:
        """Replace a licence for a new device. The old row is NEVER touched: the
        new licence records it as its predecessor, and the view reads the old one
        as `superseded`."""
        moment = _utc(now)
        with self._connect() as conn:
            with conn.cursor(cursor_factory=_dict_cursor_factory()) as cur:
                old = self._row(cur, licence_id, for_update=True)
                self._lock_pharmacy(cur, old["pharmacy_id"])
                if old["status"] == "revoked":
                    raise LedgerError(
                        "licence_revoked",
                        f"{licence_id} is revoked; a revoked licence is not re-issued — "
                        "issue a new licence for that pharmacy instead",
                    )
                if old["status"] == "superseded":
                    raise LedgerError(
                        "already_superseded",
                        f"{licence_id} was already replaced by {old['superseded_by']}; "
                        "re-issue that one",
                    )
                new_id = self._next_licence_id(cur, moment)
                expiry = _utc(expires_at) if expires_at is not None else old["expires_at"]
                new_kid = kid or old["kid"]
                cur.execute(
                    """
                    INSERT INTO license_ledger.licences
                        (licence_id, pharmacy_id, hardware_id, kid, edition, limits,
                         issued_at, expires_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        new_id,
                        old["pharmacy_id"],
                        new_hardware_id,
                        new_kid,
                        old["edition"],
                        json.dumps(old["limits"] or {}),
                        moment,
                        expiry,
                    ),
                )
                self._append_event(
                    cur,
                    licence_id=new_id,
                    event_type="issued",
                    actor=actor,
                    occurred_at=moment,
                    data={"hardware_id": new_hardware_id, "kid": new_kid},
                )
                self._append_event(
                    cur,
                    licence_id=new_id,
                    event_type="re-issued",
                    actor=actor,
                    occurred_at=moment,
                    reason=reason,
                    related_license_id=licence_id,
                    data={
                        "previous_hardware_id": old["hardware_id"],
                        "new_hardware_id": new_hardware_id,
                        "superseded_licence_id": licence_id,
                    },
                )
            conn.commit()
        return IssuedLicence(
            licence_id=new_id,
            pharmacy_id=old["pharmacy_id"],
            hardware_id=new_hardware_id,
            kid=new_kid,
            edition=old["edition"],
            limits=old["limits"] or {},
            issued_at=moment,
            expires_at=expiry,
        )

    def revoke(
        self,
        *,
        licence_id: str,
        actor: str,
        reason: str,
        note: str = "",
        now: datetime | None = None,
    ) -> None:
        if reason not in REVOKE_REASONS:
            raise LedgerError("bad_reason", f"reason must be one of {REVOKE_REASONS}")
        moment = _utc(now)
        with self._connect() as conn:
            with conn.cursor(cursor_factory=_dict_cursor_factory()) as cur:
                row = self._row(cur, licence_id, for_update=True)
                if row["status"] == "revoked":
                    raise LedgerError("already_revoked", f"{licence_id} is already revoked")
                if row["status"] == "superseded":
                    raise LedgerError(
                        "licence_superseded",
                        f"{licence_id} was replaced by {row['superseded_by']}; revoke that one",
                    )
                self._append_event(
                    cur,
                    licence_id=licence_id,
                    event_type="revoked",
                    actor=actor,
                    occurred_at=moment,
                    reason=reason,
                    data={"note": note[:200]},
                )
            conn.commit()

    def activate(
        self,
        *,
        licence_id: str,
        hardware_id: str,
        actor: str,
        client_version: str | None = None,
        now: datetime | None = None,
    ) -> None:
        moment = _utc(now)
        with self._connect() as conn:
            with conn.cursor(cursor_factory=_dict_cursor_factory()) as cur:
                row = self._row(cur, licence_id, for_update=True)
                if row["hardware_id"] != hardware_id:
                    raise LedgerError(
                        "hardware_mismatch",
                        f"{licence_id} is bound to {row['hardware_id']}, not {hardware_id}",
                    )
                self._append_event(
                    cur,
                    licence_id=licence_id,
                    event_type="activated",
                    actor=actor,
                    occurred_at=moment,
                    data={"hardware_id": hardware_id, "client_version": client_version},
                )
            conn.commit()

    def import_licence(
        self,
        *,
        licence_id: str,
        pharmacy_id: str,
        hardware_id: str,
        kid: str,
        edition: str,
        limits: Mapping[str, Any],
        issued_at: datetime,
        expires_at: datetime,
        actor: str = "import",
    ) -> None:
        """Record a licence that was issued before the ledger existed (the old
        JSONL file). It appends an `issued` event with actor `import`, so the
        customer count is not missing everyone who bought early — and the row is
        marked as imported rather than passed off as newly sold."""
        moment = _utc(issued_at)
        expiry = _utc(expires_at)
        with self._connect() as conn:
            with conn.cursor(cursor_factory=_dict_cursor_factory()) as cur:
                cur.execute(
                    """
                    INSERT INTO license_ledger.licences
                        (licence_id, pharmacy_id, hardware_id, kid, edition, limits,
                         issued_at, expires_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        licence_id,
                        pharmacy_id,
                        hardware_id or "PHAR-0000-0000-0000-0000",
                        kid,
                        edition,
                        json.dumps(dict(limits or {})),
                        moment,
                        expiry,
                    ),
                )
                self._append_event(
                    cur,
                    licence_id=licence_id,
                    event_type="issued",
                    actor=actor,
                    occurred_at=moment,
                    data={"hardware_id": hardware_id, "kid": kid, "imported": True},
                )
            conn.commit()

    # -- reads ------------------------------------------------------------
    def check(self, licence_id: str) -> dict[str, Any]:
        """The answer the device asks for and caches: is this licence still good?"""
        with self._cursor() as cur:
            return self._row(cur, licence_id)

    def state(self, licence_id: str) -> dict[str, Any]:
        return self.check(licence_id)

    def for_pharmacy(self, pharmacy_id: str) -> list[dict[str, Any]]:
        with self._cursor() as cur:
            cur.execute(
                "SELECT * FROM license_ledger.license_state WHERE pharmacy_id = %s "
                "ORDER BY issued_at DESC",
                (pharmacy_id,),
            )
            return list(cur.fetchall())

    def all_licences(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._cursor() as cur:
            if status is None:
                cur.execute("SELECT * FROM license_ledger.license_state ORDER BY issued_at DESC")
            else:
                cur.execute(
                    "SELECT * FROM license_ledger.license_state WHERE status = %s "
                    "ORDER BY issued_at DESC",
                    (status,),
                )
            return list(cur.fetchall())

    def events(self, licence_id: str) -> list[dict[str, Any]]:
        with self._cursor() as cur:
            cur.execute(
                "SELECT event_id, licence_id, event_type, occurred_at, actor, reason, "
                "related_license_id, data FROM license_ledger.license_events "
                "WHERE licence_id = %s ORDER BY event_id",
                (licence_id,),
            )
            return list(cur.fetchall())

    def live_for_kid(self, kid: str) -> int:
        """Live licences signed by `kid` (not revoked, not superseded, not expired)."""
        with self._cursor() as cur:
            cur.execute(
                "SELECT count(*) AS n FROM license_ledger.license_state "
                "WHERE kid = %s AND status = 'active'",
                (kid,),
            )
            return int(cur.fetchone()["n"])

    def retire_check(self, kid: str) -> dict[str, Any]:
        """May this kid leave the build's trusted set?

        No, while any live licence was signed by it: retiring the kid makes every
        one of those files unopenable, which is exactly the stranding a rotation
        exists to avoid. Expired, revoked and re-issued licences do not block it,
        because none of them needs to verify again.
        """
        live = self.live_for_kid(kid)
        return {"kid": kid, "live_licences": live, "may_retire": live == 0}

    def paying_customers(self, now: datetime | None = None) -> int:
        """Distinct pharmacies with a live licence — the number nobody could answer."""
        moment = _utc(now)
        with self._cursor() as cur:
            cur.execute(
                "SELECT count(DISTINCT pharmacy_id) AS n FROM license_ledger.license_state "
                "WHERE status = 'active' AND expires_at > %s",
                (moment,),
            )
            return int(cur.fetchone()["n"])

    # -- internals --------------------------------------------------------
    def _append_event(
        self,
        cur: Any,
        *,
        licence_id: str,
        event_type: str,
        actor: str,
        occurred_at: datetime,
        reason: str | None = None,
        related_license_id: str | None = None,
        data: Mapping[str, Any] | None = None,
    ) -> None:
        cur.execute(
            """
            INSERT INTO license_ledger.license_events
                (licence_id, event_type, occurred_at, actor, reason, related_license_id, data)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                licence_id,
                event_type,
                occurred_at,
                actor,
                reason,
                related_license_id,
                json.dumps(dict(data or {})),
            ),
        )

    def _lock_pharmacy(self, cur: Any, pharmacy_id: str) -> None:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"pharmacy:{pharmacy_id}",))

    def _live_for_pharmacy(self, cur: Any, pharmacy_id: str) -> dict[str, Any] | None:
        cur.execute(
            "SELECT * FROM license_ledger.license_state "
            "WHERE pharmacy_id = %s AND status IN ('active', 'expired') "
            "ORDER BY issued_at DESC LIMIT 1",
            (pharmacy_id,),
        )
        return cur.fetchone()

    def _next_licence_id(self, cur: Any, moment: datetime) -> str:
        year = moment.year
        cur.execute(
            "SELECT COALESCE(max(split_part(licence_id, '-', 3)::int), 0) AS n "
            "FROM license_ledger.licences WHERE licence_id LIKE %s",
            (f"LIC-{year}-%",),
        )
        return f"LIC-{year:04d}-{int(cur.fetchone()['n']) + 1:06d}"

    def _row(self, cur: Any, licence_id: str, *, for_update: bool = False) -> dict[str, Any]:
        if for_update:
            cur.execute(
                "SELECT 1 FROM license_ledger.licences WHERE licence_id = %s FOR UPDATE",
                (licence_id,),
            )
            if cur.fetchone() is None:
                raise LedgerError("not_found", f"{licence_id} is not in the ledger")
        cur.execute(
            "SELECT * FROM license_ledger.license_state WHERE licence_id = %s", (licence_id,)
        )
        row = cur.fetchone()
        if row is None:
            raise LedgerError("not_found", f"{licence_id} is not in the ledger")
        return dict(row)


def default_expiry(issued_at: datetime, months: int = 12) -> datetime:
    return _utc(issued_at) + timedelta(days=30 * months)


def rows_to_json(rows: Sequence[Mapping[str, Any]]) -> str:
    return json.dumps([dict(row) for row in rows], default=str, ensure_ascii=False, indent=2)
