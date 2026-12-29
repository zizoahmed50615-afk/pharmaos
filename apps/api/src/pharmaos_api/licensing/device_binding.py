"""Is the licence installed on the machine it was issued for — after activation?

Activation compares the licence's hardware id to the machine's and refuses a
mismatch (E-LIC-004). Boot evaluation did not: it verified the signature, the
clock chain and the external stores, then copied `payload.hwid` into the row. So
a copy of the database, the keystore and the %PROGRAMDATA% store presented a
licence that verified on different hardware, and the only thing between one
licence and two pharmacies was that nobody had copied the folder yet.

This module is the comparison, kept pure so its rules are testable without a
database:

  * `match` — the file belongs to this machine, at any identity tier the product
    has ever derived. Tier 3 matters: every licence issued before 2026-12-14 was
    hashed from an older identity, and those files are accepted at activation.
    Flagging them at boot would put a paying pharmacy into a warning window for a
    hash WE changed.
  * `mismatch` — the file belongs to a different machine. A real answer, with a
    bounded self-service window before it becomes read-only.
  * `unknown` — the machine cannot establish its own identity (no PowerShell, a
    placeholder serial). NOT a mismatch: refusing a sale because our collector
    failed would accuse the customer of the thing we cannot see. The e-receipt
    chain depends on this distinction too, so `unknown` must never be treated as
    a refusal by a caller.

The window is a product decision, argued in
docs/licence-device-binding.md: a replaced motherboard is indistinguishable from
a copied folder without a signed artefact, so the only cure is a new file; the
window is what stops that cure from being an emergency at 9pm.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pharmaos_api.licensing.hwid import HwidCollectionError, collect_sources, match_licence_hwid

#: How long a mismatched installation keeps working while a new file travels.
#: Seven days: long enough that a pharmacy is never dark waiting for the owner,
#: short enough that a copied install is not a second free pharmacy for a month.
DEVICE_MISMATCH_WINDOW = timedelta(days=7)

#: The diagnostic the status surface and the middleware key on. Named, so a
#: refusal reads "this licence is for another machine" and not "expired".
DIAGNOSTIC_DEVICE_MISMATCH = "device_mismatch"

STATE_MATCH = "match"
STATE_MISMATCH = "mismatch"
STATE_UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class BindingVerdict:
    state: str
    licence_hwid: str | None = None
    machine_hwid: str | None = None
    tier: int | None = None
    label: str = ""
    reason: str | None = None  # why the identity was unavailable, when unknown

    @property
    def is_mismatch(self) -> bool:
        return self.state == STATE_MISMATCH


def evaluate_binding(
    *,
    licence_hwid: str | None,
    machine_hwid: str | None,
    sources: tuple[str, str, str, str] | None = None,
    sources_provider: Callable[[], tuple[str, str, str, str]] | None = None,
) -> BindingVerdict:
    """Compare the licence's hardware id to this machine's.

    `sources` (baseboard, processor, disk, machine_guid) are the raw identity
    components when the caller already has them. When the current fingerprint
    does not match outright, the legacy tiers are checked — and only then is the
    collector called, because on Windows it shells out to PowerShell and the
    happy path must not pay for it.
    """
    if not licence_hwid:
        return BindingVerdict(STATE_UNKNOWN, machine_hwid=machine_hwid, reason="no_licence_hwid")

    if machine_hwid is not None and licence_hwid == machine_hwid:
        return BindingVerdict(
            STATE_MATCH, licence_hwid=licence_hwid, machine_hwid=machine_hwid, tier=1, label="v2"
        )

    if sources is None:
        # Resolved at call time, not bound as a default: a default captured at
        # import cannot be replaced by a caller or a test, which is how a
        # collector failure ends up untested.
        provider = sources_provider if sources_provider is not None else collect_sources
        try:
            sources = provider()
        except HwidCollectionError as exc:
            # We could not read the machine. Say so; do not call it a mismatch.
            return BindingVerdict(
                STATE_UNKNOWN,
                licence_hwid=licence_hwid,
                machine_hwid=machine_hwid,
                reason=exc.reason,
            )
        except Exception as exc:  # noqa: BLE001 - any collector failure is "unknown"
            return BindingVerdict(
                STATE_UNKNOWN,
                licence_hwid=licence_hwid,
                machine_hwid=machine_hwid,
                reason=type(exc).__name__,
            )

    try:
        matched = match_licence_hwid(licence_hwid, *sources)
    except HwidCollectionError as exc:
        return BindingVerdict(
            STATE_UNKNOWN, licence_hwid=licence_hwid, machine_hwid=machine_hwid, reason=exc.reason
        )
    if matched is None:
        return BindingVerdict(
            STATE_MISMATCH,
            licence_hwid=licence_hwid,
            machine_hwid=machine_hwid,
            label="none",
        )
    return BindingVerdict(
        STATE_MATCH,
        licence_hwid=licence_hwid,
        machine_hwid=matched.device_hwid,
        tier=matched.tier,
        label=matched.label,
    )


@dataclass(frozen=True, slots=True)
class Window:
    """Where a mismatch stands relative to its deadline."""

    since: datetime
    deadline: datetime
    expired: bool
    days_left: int


def mismatch_window(
    since: datetime, now: datetime, window: timedelta = DEVICE_MISMATCH_WINDOW
) -> Window:
    moment = now.astimezone(UTC) if now.tzinfo else now.replace(tzinfo=UTC)
    start = since.astimezone(UTC) if since.tzinfo else since.replace(tzinfo=UTC)
    deadline = start + window
    remaining = deadline - moment
    days_left = max(0, -(-remaining // timedelta(days=1)))  # ceil, so "0" means < 1 day left
    return Window(
        since=start, deadline=deadline, expired=moment >= deadline, days_left=int(days_left)
    )
