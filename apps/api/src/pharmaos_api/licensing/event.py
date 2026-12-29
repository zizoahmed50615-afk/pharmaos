"""Clock-event schema + the chain hash (P4 §1 — LOCK-1, the literal formula).

    message     = b"pharmaos.clock.chain.v1\\n" || u64_be(seq) || prev_hash_bytes
                  || canonical_event_bytes
    entry_hash  = HMAC-SHA256(LICENSE_CLOCK_HMAC_KEY, message)   → 64 lowercase hex

prev_hash_bytes is the RAW 32-byte digest of the preceding row (b"" for the
genesis row, whose prev_hash column is NULL). seq is packed as fixed-width
8-byte big-endian so the message length never depends on its digit count.
The committed test vectors build the expected hash with an independent inline
hmac construction — never by calling this module.
"""

import hashlib
import hmac
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pharmaos_api.licensing.canonical import canonical_json_bytes, iso_z

CHAIN_DOMAIN = b"pharmaos.clock.chain.v1\n"
EVENT_TYPES = (
    "boot_seen",
    "rollback_detected",
    "source_regression",
    "activation",
    "state_changed",
    # First boot on which the installed licence did not match this machine. Added
    # 2026-12-17 with device binding (licensing/device_binding.py): the window that
    # lets a pharmacy keep selling while a new file travels is anchored on this
    # event, so a copy cannot restart it by copying the folder again.
    "device_mismatch",
    # A correction this device granted itself after its clock came back, and the record the rolling
    # budget is counted from (licensing/clock_correction.py). Added 2026-12-27: a clock that jumps
    # past the licence term used to leave the till dark until a new file arrived.
    "clock_correction",
)
ORIGINS = ("boot", "activation", "periodic", "reconciliation")

#: THE CHAIN'S SCHEMA VERSION, AND WHAT EACH VERSION IS ALLOWED TO CONTAIN.
#:
#: The closed `event_type` Literal above is the real defect: every future event type hits it, in the
#: field, on restored backups and on downgraded installers, and the failure it produces is a
#: validation error that reads as a broken chain. A chain is a historical record, so the schema it
#: was written under is a property of the RECORD, not of the build reading it.
#:
#: The contract: a row carries `schema_version`; a build that meets a version it does not know
#: REFUSES TO INTERPRET the chain - a named read-only state, never a validation error, never
#: tamper, and never a LOWER trusted mark (that last one is the downgrade bypass: a reader that
#: treated an unknown row as valid-but-ignored would compute a shorter window from a newer chain).
#:
#: The version is NOT part of the v1 canonical form, because adding a field there would change the
#: hash of every row already written and turn every existing chain into a hash mismatch. A later
#: version's canonical form carries its own version field, and v1 rows are the only ones without
#: one. Consequence, stated so nobody reads it as a hole: the column is not covered by the HMAC, so
#: a tampered column can force a refusal (a denial, which deleting rows already achieves) but can
#: never make this build trust a row it does not understand - an unknown event type still fails to
#: parse, and that is a broken chain, not a lower mark.
SCHEMA_VERSION = 1
KNOWN_EVENT_TYPES: dict[int, frozenset[str]] = {1: frozenset(EVENT_TYPES)}


class LicenseClockEventV1(BaseModel):
    """Strict closed event schema (P4 §1). seq / prev_hash / entry_hash are
    chain metadata and are deliberately OUTSIDE the event — they never enter
    the HMAC through this model (prev_hash enters the message separately, as
    raw bytes)."""

    model_config = ConfigDict(extra="forbid")

    event_type: Literal[
        "boot_seen",
        "rollback_detected",
        "source_regression",
        "activation",
        "state_changed",
        "device_mismatch",
        "clock_correction",
    ]
    observed_at: datetime
    high_water_utc: datetime
    origin: Literal["boot", "activation", "periodic", "reconciliation"]
    ref: str = Field(default="", max_length=64)
    anomaly_count: int = Field(default=0, ge=0)

    @field_validator("observed_at", "high_water_utc")
    @classmethod
    def _must_be_utc_instant(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware UTC instants")
        return value.astimezone(UTC)

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type,
            "observed_at": iso_z(self.observed_at),
            "high_water_utc": iso_z(self.high_water_utc),
            "origin": self.origin,
            "ref": self.ref,
            "anomaly_count": self.anomaly_count,
        }


def chain_message_bytes(seq: int, prev_hash_bytes: bytes, event: LicenseClockEventV1) -> bytes:
    """The exact HMAC input (LOCK-1), exposed for the committed test vectors —
    tests assemble the expected digest with an independent hmac construction
    over these bytes instead of trusting the production hashing function."""
    return (
        CHAIN_DOMAIN
        + seq.to_bytes(8, "big", signed=False)
        + prev_hash_bytes
        + canonical_json_bytes(event.to_canonical_dict())
    )


def chain_entry_hash(
    clock_key: bytes, seq: int, prev_hash_bytes: bytes, event: LicenseClockEventV1
) -> str:
    return hmac.new(
        clock_key, chain_message_bytes(seq, prev_hash_bytes, event), hashlib.sha256
    ).hexdigest()
