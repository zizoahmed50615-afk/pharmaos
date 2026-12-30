"""The till gateway's config, generated from the till registry.

What this closes: ``pki_service.till_caddyfile()`` could render a gateway, but its
allowlist was a hand-typed ``--allow`` and nothing tied it to the tills the
pharmacy actually has. Taking a till out of service flipped a badge in the
database and left the address admitted at the edge until somebody re-ran a
command by hand. A revocation that needs a second manual step is documentation,
not enforcement.

The rules here:

* The gateway's allowlist IS the set of active tills. A change to that set is
  written and reloaded before the registry change commits; if either half fails,
  neither is kept, so the registry and the edge never disagree.
* Serving nobody is an administrative decision, not a side effect. It has its own
  action (``set_lan_access``): the whole LAN surface answers 404 while the local
  device keeps working, and an ordinary till edit can never produce it.
* The switch itself is a DATABASE fact (``installation_state.till_lan_access``);
  ``till-gateway.json`` is a derived mirror. A derived artefact that is damaged is
  REGENERATED from the authority, never interpreted as a value: reading one bad
  byte as "enabled" re-admitted every till at the edge on the next apply, with no
  audit row, because the audit only fires when an administrator moves the switch.
  A device that has never been configured has no database value and no file, and
  that - and only that - means the default, which is OFF: a device nobody configured
  admits nobody, and the fact is logged once.
* Caddy's admin API stays off (installer gate G1d-1.13), and ``caddy reload``
  needs that API, so a reload is a restart of the gateway service performed by a
  helper the installer ships at a fixed path. The API runs
  ``<helper> reload <caddyfile>`` with no shell and a timeout, and adopts the
  change only when the helper reports the gateway came back. No helper installed
  means no change is adopted, rather than a config left for someone to notice.
* Every refusal happens before the file is touched, and a reload that fails puts
  the previous file back, so the file always says what the gateway serves.
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import json
import logging
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.config import Settings, default_data_dir, get_settings
from pharmaos_api.models import AuditLog, Till, User
from pharmaos_api.security import keystore
from pharmaos_api.services import audit_service, installation_state, pki_service, till_service

logger = logging.getLogger(__name__)

#: Next to Caddy's own config in the device data dir, never in the repo.
CADDYFILE_NAME = "Caddyfile.tills"
#: The mirror of the administrative switch, next to the generated config. It is
#: DERIVED from ``installation_state.till_lan_access``; damage to it is repaired,
#: never read as a setting.
LAN_STATE_NAME = "till-gateway.json"
#: What the helper last observed about the process it owns: PID, the process
#: creation time that proves identity (PIDs are reused), the config hash the
#: running process was started with, the last validation, the last apply.
#: The helper writes facts; this module derives the judgment from them.
GATEWAY_STATE_NAME = "till-gateway-state.json"
#: The header the edge stamps and the variable that carries its value, defined in
#: pki_service with the config that writes them.
GATEWAY_TOKEN_HEADER = pki_service.GATEWAY_TOKEN_HEADER
GATEWAY_TOKEN_ENV = pki_service.GATEWAY_TOKEN_ENV
GATEWAY_STATE_SCHEMA = 1
#: The installer's reload helper (a .cmd wrapper on Windows, a script elsewhere).
#: Installed in its own folder: see helper_path().
HELPER_NAME = "pharmaos-till-gateway.cmd" if os.name == "nt" else "pharmaos-till-gateway"
RELOAD_TIMEOUT_SECONDS = 30.0
LAN_ACCESS_ENABLED = "enabled"
LAN_ACCESS_DISABLED = "disabled"
#: Where the switch actually lives: one device-scoped row in the table first-run
#: state already uses. Chosen over a per-branch settings column because LAN
#: admission is a property of THIS DEVICE, not of a branch: a chain would end up
#: with one switch per branch and no answer to which one the edge follows.
LAN_ACCESS_STATE_KEY = "till_lan_access"
#: The causes an audit row carries, so one action name tells the deliberate
#: changes from the recovered ones without a second action to filter on.
LAN_CAUSE_SET = "set"
LAN_CAUSE_UNREADABLE = "recovered_from_unreadable_state"
LAN_CAUSE_MISSING = "recovered_from_missing_state"
LAN_CAUSE_STALE = "recovered_from_stale_state"
#: How far back the status screen looks for "something was audited from this
#: address". There is no till heartbeat, so this is the only last-seen signal the
#: device actually has; past the window the screen says unknown.
LAST_ACTIVITY_WINDOW_DAYS = 30
#: The matcher line the renderer writes. Read back rather than remembered, so the
#: status screen reports what the edge is serving, not what we meant to write.
_MATCHER_RE = re.compile(r"^[ \t]*@tills[ \t]+remote_ip[ \t]+(.+?)[ \t]*$", re.MULTILINE)


class TillGatewayError(RuntimeError):
    """The gateway could not be brought in line with the till registry.

    ``status`` is the HTTP status the API answers with. A change that would
    leave the gateway with nothing to serve is a conflict (409); a gateway that
    could not be written or reloaded is unavailable (503).
    """

    def __init__(self, message: str, *, status: int = 503) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class LanAccess:
    """Whether tills may reach this device over the LAN at all, and where that came from.

    ``source`` answers "why do we believe this": ``database`` (the authority),
    ``state_file`` (an install that predates the database value, seeded once) or
    ``default`` (no switch was ever configured on this device).
    """

    enabled: bool = True
    updated_at: str | None = None
    source: str = "database"
    #: Why the mirror could not be used as the authority, when it could not be:
    #: ``missing``, ``unreadable``, ``invalid`` or ``database_invalid``.
    state_file_problem: str | None = None


@dataclass(frozen=True)
class LanStateFile:
    """What the mirror says, or why it is not a value at all.

    ``enabled`` is None exactly when the file cannot be read AS a setting. That is
    the distinction this module turns on: a missing, truncated, garbage or
    unreadable file is damage, and damage carries no setting.
    """

    enabled: bool | None = None
    updated_at: str | None = None
    problem: str | None = None


@dataclass(frozen=True)
class GatewayApply:
    """What the last sync did, in the shape the CLI prints and the audit keeps."""

    applied: bool
    addresses: tuple[str, ...] = ()
    path: Path | None = None
    reloaded: bool = False
    reason: str = ""
    lan_access: bool = True
    #: The file as it was before this write, so a failed commit can put it back.
    #: Never rendered: it is the whole file the edge reads, addresses included.
    previous: str | None = None
    #: The LAN switch as it was, for the same rollback. None when untouched.
    lan_access_before: bool | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "applied": self.applied,
            "addresses": list(self.addresses),
            "path": str(self.path) if self.path is not None else None,
            "reloaded": self.reloaded,
            "reason": self.reason,
            "lan_access": self.lan_access,
        }


class GatewayReloader(Protocol):
    """Makes the running gateway serve a config file, or raises.

    ``stop`` is the other direction and it is not a reload: with LAN access off the
    closed config has no site block, so there is nothing for Caddy to serve and the
    honest end state is a process that is gone and a port that refuses.
    """

    def reload(self, caddyfile: Path) -> None: ...

    def stop(self, caddyfile: Path) -> None: ...


@dataclass(frozen=True)
class HelperReloader:
    """The installer's reload helper: a fixed path, a fixed argv, no shell.

    The helper restarts the Caddy service and returns 0 only once the gateway is
    serving again (installer/till-gateway/Reload-TillGateway.ps1). Nothing here
    is assembled from user input: the executable comes from the device layout,
    the subcommand is the literal ``reload``, and the only variable is the path
    of the config file the API just wrote.
    """

    helper: Path
    timeout_seconds: float = RELOAD_TIMEOUT_SECONDS
    #: The gateway secret, handed to the helper in its environment so Caddy can
    #: stamp it on the requests it proxies. Empty means "read it from the
    #: keystore when the reload runs".
    token: str = ""

    def reload(self, caddyfile: Path) -> None:
        argv = [str(self.helper), "reload", str(caddyfile)]
        # The config names the variable; this is the only place the value exists
        # outside the keystore, and it never touches the disk.
        secret = self.token.strip() or gateway_token()
        env = {**os.environ, GATEWAY_TOKEN_ENV: secret}
        started = time.monotonic()
        try:
            completed = subprocess.run(  # noqa: S603 - fixed helper path, no shell
                argv,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
                cwd=str(caddyfile.parent),
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise TillGatewayError(
                f"the gateway reload helper did not finish within "
                f"{self.timeout_seconds:g}s, so the running gateway may still be serving "
                "the previous config"
            ) from exc
        except OSError as exc:
            raise TillGatewayError(f"the gateway reload helper could not run: {exc}") from exc
        elapsed = time.monotonic() - started
        if completed.returncode != 0:
            output = (completed.stderr or completed.stdout or "").strip().splitlines()
            first = output[0].strip() if output else "no output"
            raise TillGatewayError(
                f"the gateway reload helper exited {completed.returncode} after {elapsed:.1f}s: "
                f"{first}"
            )
        logger.info(
            "till gateway reloaded by %s in %.1fs: %s",
            self.helper,
            elapsed,
            completed.stdout.strip().splitlines()[-1:] or "no output",
        )

    def stop(self, caddyfile: Path) -> None:
        """Stop the gateway the helper owns, for a device whose LAN access is off.

        The same fixed path and the same argv shape as :meth:`reload`, with the verb
        the helper also accepts. No secret is needed to stop anything, so none is
        handed over.
        """
        argv = [str(self.helper), "stop", str(caddyfile)]
        started = time.monotonic()
        try:
            completed = subprocess.run(  # noqa: S603 - fixed helper path, no shell
                argv,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
                cwd=str(caddyfile.parent),
                env={**os.environ},
            )
        except subprocess.TimeoutExpired as exc:
            raise TillGatewayError(
                f"the gateway helper did not finish stopping the gateway within "
                f"{self.timeout_seconds:g}s, so it may still be serving the previous config"
            ) from exc
        except OSError as exc:
            raise TillGatewayError(f"the gateway helper could not run: {exc}") from exc
        elapsed = time.monotonic() - started
        if completed.returncode != 0:
            output = (completed.stderr or completed.stdout or "").strip().splitlines()
            first = output[0].strip() if output else "no output"
            raise TillGatewayError(
                f"the gateway helper exited {completed.returncode} after {elapsed:.1f}s while "
                f"stopping the gateway: {first}"
            )
        logger.info(
            "till gateway stopped by %s in %.1fs: LAN access is off",
            self.helper,
            elapsed,
        )


def caddyfile_path(settings: Settings | None = None) -> Path:
    """Where the generated till Caddyfile lives."""
    config = settings or get_settings()
    if config.till_caddyfile_path:
        return Path(config.till_caddyfile_path)
    return default_data_dir() / "caddy" / CADDYFILE_NAME


def lan_state_path(settings: Settings | None = None) -> Path:
    """The administrative switch for LAN access (device state, next to the config)."""
    return caddyfile_path(settings).parent / LAN_STATE_NAME


def helper_path(settings: Settings | None = None) -> Path:
    """The installer's reload helper, or where it would be.

    Its own folder, not the caddy one: the app account can write in caddy (it
    replaces the generated config there), and a file it executes must not sit in a
    folder it can write to.
    """
    config = settings or get_settings()
    if config.till_caddy_helper:
        return Path(config.till_caddy_helper)
    return default_data_dir() / "till-gateway" / HELPER_NAME


def gateway_state_path(settings: Settings | None = None) -> Path:
    """Where the helper publishes what it last observed about its Caddy process.

    In the caddy folder, not the helper's: the API has to read it, and the API
    must not be able to write next to the executable it runs.
    """
    return caddyfile_path(settings).parent / GATEWAY_STATE_NAME


@dataclass(frozen=True)
class GatewayRecord:
    """The helper's facts about the process it owns, as it last wrote them."""

    record: dict[str, Any] | None = None
    #: None when the file was read, otherwise why we have no facts.
    problem: str | None = None


def read_gateway_state(settings: Settings | None = None) -> GatewayRecord:
    """Read the helper's state file. A problem is a fact too, and it is not a pass.

    ``problem`` is one of ``state_missing`` (the helper never ran on this device),
    ``state_unreadable`` (there but we cannot read it) or ``state_invalid`` (not
    the shape this build understands). Never raises: an unreadable state is
    something the screen has to be able to say.
    """
    path = gateway_state_path(settings)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return GatewayRecord(problem="state_missing")
    except OSError as exc:
        logger.warning("the till gateway state at %s could not be read: %s", path, exc)
        return GatewayRecord(problem="state_unreadable")
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("the till gateway state at %s is not JSON", path)
        return GatewayRecord(problem="state_invalid")
    if not isinstance(data, dict) or data.get("schema") != GATEWAY_STATE_SCHEMA:
        logger.warning("the till gateway state at %s is not schema %s", path, GATEWAY_STATE_SCHEMA)
        return GatewayRecord(problem="state_invalid")
    if str(data.get("phase") or "") not in {"running", "stopped", "failed"}:
        logger.warning("the till gateway state at %s has no usable phase", path)
        return GatewayRecord(problem="state_invalid")
    return GatewayRecord(record=data)


def gateway_running(settings: Settings | None = None) -> bool:
    """Does the helper's own record say a gateway process is running on this device?

    A missing, unreadable or invalid state file answers no: the helper writes it the
    first time it starts a gateway, so "no record" is "nothing has been started here".
    """
    record = read_gateway_state(settings).record
    if record is None:
        return False
    return str(record.get("phase")) == "running"


def derive_state(
    *,
    gateway_enabled: bool,
    helper: dict[str, object],
    config: dict[str, object],
    secret: dict[str, object],
    registry: dict[str, object],
    record: GatewayRecord,
    diverged: bool,
) -> dict[str, object]:
    """One of RUNNING, DEGRADED, STOPPED, UNKNOWN — and the reason, always.

    The four are never collapsed. RUNNING is the only state that means "proven
    from here": the helper saw its process alive, that process was started on the
    file that is on disk right now, that file validates, the two allowlists agree,
    and the gateway secret is not sitting in a file another account can read.
    Anything we cannot establish is UNKNOWN with the reason, and anything that is
    up but wrong is DEGRADED with the reason. A green badge on a value we could not
    check is the failure this exists to prevent.
    """

    def verdict(name: str, reason: str | None = None) -> dict[str, object]:
        return {"name": name, "reason": reason}

    if not gateway_enabled:
        return verdict("STOPPED", "gateway_off")
    if not helper["installed"]:
        return verdict("UNKNOWN", "helper_missing")
    if not helper["executable"]:
        return verdict("UNKNOWN", "helper_not_executable")
    if record.problem is not None:
        return verdict("UNKNOWN", record.problem)
    if str(config.get("mode")) in {"missing", "unreadable"}:
        return verdict("UNKNOWN", f"config_{config.get('mode')}")
    if str(secret.get("state")) == "too_open":
        # The edge works, but the secret that proves a request came through it is
        # readable by accounts that should not have it. Not a green badge.
        return verdict("DEGRADED", "secret_too_open")
    if str(secret.get("state")) == "unknown":
        return verdict("DEGRADED", "secret_unverified")
    data = record.record or {}
    phase = str(data.get("phase"))
    if phase == "failed":
        return verdict("DEGRADED", "last_apply_failed")
    if phase == "stopped":
        return verdict("STOPPED", "process_stopped")
    if str(data.get("config_sha256") or "") != str(config.get("sha256") or ""):
        # The process is alive on a file that is no longer the one on disk.
        return verdict("DEGRADED", "config_changed_since_start")
    if diverged:
        return verdict("DEGRADED", "diverged")
    validation = data.get("last_validation") or {}
    if isinstance(validation, dict) and validation.get("ok") is False:
        return verdict("DEGRADED", "validation_failed")
    if not registry["admits"] and config.get("mode") == "allowlist":
        # The file admits addresses but the registry has none: a stale edge.
        return verdict("DEGRADED", "diverged")
    return verdict("RUNNING", None)


#: "No switch configured" is said once per run, not on every apply.
_logged_no_switch = False


def read_lan_state_file(settings: Settings | None = None) -> LanStateFile:
    """Read the mirror. Never raises: what went wrong is part of the answer.

    A file that is not there, cannot be read, is not JSON, is not an object, or
    carries a word this build does not write has NO setting in it. Reading damage
    as a value is what let one truncated byte re-admit every till at the edge.
    """
    path = lan_state_path(settings)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return LanStateFile(problem="missing")
    except OSError as exc:
        logger.warning("the LAN access switch at %s could not be read: %s", path, exc)
        return LanStateFile(problem="unreadable")
    except UnicodeDecodeError:
        # Bytes that are not text at all: the old `except OSError` let this one
        # through as an exception, so a file damaged this way did not even reach
        # the fail-open path - it failed the whole apply. Damage is a fact about
        # the file either way, and it is not a value.
        logger.warning("the LAN access switch at %s is not UTF-8 text", path)
        return LanStateFile(problem="invalid")
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("the LAN access switch at %s is not JSON", path)
        return LanStateFile(problem="invalid")
    if not isinstance(data, dict):
        logger.warning("the LAN access switch at %s is not an object", path)
        return LanStateFile(problem="invalid")
    state = data.get("lan_access", LAN_ACCESS_ENABLED)
    if str(state) not in {LAN_ACCESS_ENABLED, LAN_ACCESS_DISABLED}:
        # Before this check, any word that was not exactly "disabled" - "off",
        # "false", a typo - read as enabled: the same fail-open, quieter trigger.
        logger.warning("the LAN access switch at %s carries an unknown value %r", path, state)
        return LanStateFile(problem="invalid")
    updated = data.get("updated_at")
    return LanStateFile(
        enabled=str(state) == LAN_ACCESS_ENABLED,
        updated_at=updated if isinstance(updated, str) else None,
    )


def _log_no_switch_configured(settings: Settings | None) -> None:
    """Say "no switch configured" once per run: the default becomes a stated fact."""
    global _logged_no_switch
    if _logged_no_switch:
        return
    _logged_no_switch = True
    logger.info(
        "till gateway: no LAN access switch is configured on this device (%s does not "
        "exist and the database holds no value); LAN access is %s by default, so no till "
        "is admitted until an administrator turns it on",
        lan_state_path(settings),
        LAN_ACCESS_DISABLED,
    )


def write_lan_state_file(
    enabled: bool, settings: Settings | None = None, *, updated_at: str | None = None
) -> LanAccess:
    """Write the MIRROR, 0600 and atomic, so a reader never sees half a file.

    Called only after the database has said what the value is: `_store_lan_access`
    on a change, `_repair_state_file` when the file has come loose. Nothing derives
    admission from what this writes.
    """
    path = lan_state_path(settings)
    stamp = updated_at or datetime.now(UTC).isoformat(timespec="seconds")
    body = json.dumps(
        {
            "lan_access": LAN_ACCESS_ENABLED if enabled else LAN_ACCESS_DISABLED,
            "updated_at": stamp,
        },
        indent=2,
    )
    write_config(path, body)
    return LanAccess(enabled=enabled, updated_at=stamp, source="database")


async def _store_lan_access(
    session: AsyncSession,
    enabled: bool,
    settings: Settings | None = None,
    *,
    write_file: bool = True,
) -> LanAccess:
    """Record the switch where it counts, then mirror it - in the caller's transaction.

    Database first: if the file cannot be written, the transaction rolls back and
    nothing claims a value the authority does not hold. The mirror is written second
    because a mirror that runs ahead of the authority is a second answer.
    """
    await installation_state.set_values(
        session, {LAN_ACCESS_STATE_KEY: LAN_ACCESS_ENABLED if enabled else LAN_ACCESS_DISABLED}
    )
    if not write_file:
        return LanAccess(enabled=enabled, source="database")
    return write_lan_state_file(enabled, settings)


async def _audit_recovery(
    session: AsyncSession,
    access: LanAccess,
    settings: Settings | None,
    *,
    cause: str,
    state_file: str,
    file_value: bool | None = None,
    database_value: str | None = None,
) -> None:
    """One row saying the control moved without an administrator, and why.

    The same action as the administrator's change, because it is the same control;
    ``cause`` is what tells them apart, so an auditor filtering on
    ``till.lan_access_changed`` sees the deliberate changes AND the recovered ones.
    """
    await audit_service.record(
        session,
        AuditAction.TILL_LAN_ACCESS_CHANGED,
        entity_type="till_gateway",
        metadata={
            "enabled": access.enabled,
            "cause": cause,
            "state_file": state_file,
            "state_file_value": file_value,
            "database_value": database_value,
            "path": str(lan_state_path(settings)),
        },
    )


async def _repair_state_file(
    session: AsyncSession, access: LanAccess, state_file: LanStateFile, config: Settings
) -> None:
    """Regenerate the mirror from the database when it cannot be trusted.

    A file that says what the database says is left alone: an unchanged mirror is
    not a reason to write to a disk. Anything else - missing, unreadable, invalid,
    or a value that disagrees with the authority - is a derived artefact that has
    come loose, so it is rewritten rather than believed.
    """
    if state_file.problem is None and state_file.enabled == access.enabled:
        return
    write_lan_state_file(access.enabled, config, updated_at=access.updated_at)
    if state_file.problem in {"unreadable", "invalid"}:
        cause = LAN_CAUSE_UNREADABLE
    elif state_file.problem == "missing":
        cause = LAN_CAUSE_MISSING
    else:
        # A readable file saying the opposite of the database: someone edited a
        # derived artefact, and the edge follows the database.
        cause = LAN_CAUSE_STALE
    logger.warning(
        "the LAN access mirror at %s was %s; it was regenerated from the database as %s",
        lan_state_path(config),
        state_file.problem or "disagreeing with the database",
        LAN_ACCESS_ENABLED if access.enabled else LAN_ACCESS_DISABLED,
    )
    await _audit_recovery(
        session,
        access,
        config,
        cause=cause,
        state_file=state_file.problem or "disagrees",
        file_value=state_file.enabled,
    )


async def read_lan_access(
    session: AsyncSession,
    settings: Settings | None = None,
    *,
    persist: bool = False,
) -> LanAccess:
    """The switch, read from the database. The file is a mirror, never the authority.

    ``persist`` is the difference between a screen and a change. A read-only caller
    (the status screen) gets the value and writes nothing. A caller that is about to
    act on it - an apply, the administrator's switch - also records what it used:
    seeding an install that predates the database row, and regenerating a mirror
    that is missing, damaged or disagrees. Every regeneration leaves an audit row
    naming the cause, because a recovered control that leaves no trace is exactly
    the defect this replaces.
    """
    config = settings or get_settings()
    stored = await installation_state.get_row(session, LAN_ACCESS_STATE_KEY)
    state_file = read_lan_state_file(config)
    if stored is not None:
        value, updated_at = stored
        if value in {LAN_ACCESS_ENABLED, LAN_ACCESS_DISABLED}:
            access = LanAccess(
                enabled=value == LAN_ACCESS_ENABLED, updated_at=updated_at, source="database"
            )
            if persist:
                await _repair_state_file(session, access, state_file, config)
            return access
        # The database cannot be damaged by a stray byte, but it can be written by
        # hand. A word nobody wrote is not a setting either.
        logger.error(
            "the LAN access switch in the database holds %r, which this build does not "
            "write; the default (enabled) is recorded and the recovery audited",
            value,
        )
        access = LanAccess(enabled=True, source="default", state_file_problem="database_invalid")
        if persist:
            await _store_lan_access(session, True, config)
            await _audit_recovery(
                session,
                access,
                config,
                cause=LAN_CAUSE_UNREADABLE,
                state_file="database_invalid",
                database_value=value,
            )
        return access
    if state_file.problem is None:
        # An install that predates the database row: its file is the only statement
        # of the switch there is, so it seeds the authority - once. The file already
        # says this, so only the row is written.
        seeded = bool(state_file.enabled)
        access = LanAccess(enabled=seeded, updated_at=state_file.updated_at, source="state_file")
        if persist:
            await _store_lan_access(session, seeded, config, write_file=False)
            logger.info(
                "till gateway: LAN access %s seeded into the database from %s",
                LAN_ACCESS_ENABLED if seeded else LAN_ACCESS_DISABLED,
                lan_state_path(config),
            )
        return access
    if state_file.problem == "missing":
        # First install: no switch has ever been configured. That is the one case
        # where the default IS the answer, and it is said out loud rather than
        # inferred from a file that is not there.
        #
        # THE DEFAULT IS OFF, AND IT USED TO BE ON. "On" on a device nobody has
        # configured does not admit a till - there is no allowlist, so apply()
        # refuses to write the config at all - it only DECLARES the LAN surface open
        # and then leaves the device without the file that would serve it. That is
        # what a fresh install measured: Caddyfile.tills missing, switch absent, and
        # the till-gateway acceptance gate red on both. Closed is also the only
        # reading that satisfies the product's own rule that no change may widen
        # exposure by default, and it is the state the installer's till-gateway step
        # and the gate's TG.7a already describe as what a fresh install must be.
        # A device that has a value - in the database or in its mirror - keeps it.
        access = LanAccess(enabled=False, source="default")
        if persist:
            await _store_lan_access(session, False, config)
        _log_no_switch_configured(config)
        return access
    # A damaged file and no database value: nothing on this device states the
    # switch. Failing closed would take a pharmacy's tills off the LAN over one bad
    # byte, so the default stands - recorded and audited, never silent.
    access = LanAccess(enabled=True, source="default", state_file_problem=state_file.problem)
    logger.warning(
        "the LAN access switch at %s could not be read (%s) and the database holds no "
        "value: admission defaults to enabled and the recovery is audited",
        lan_state_path(config),
        state_file.problem,
    )
    if persist:
        await _store_lan_access(session, True, config)
        await _audit_recovery(
            session, access, config, cause=LAN_CAUSE_UNREADABLE, state_file=state_file.problem
        )
    return access


def helper_from_settings(settings: Settings, *, token: str = "") -> HelperReloader | None:
    path = helper_path(settings)
    if not path.is_file():
        return None
    return HelperReloader(
        helper=path, timeout_seconds=settings.till_caddy_reload_timeout_seconds, token=token
    )


def gateway_token() -> str:
    """The gateway secret the config must carry, or a refusal naming how to make one.

    Without it the API ignores the client address the gateway stamps, so every
    till would look like 127.0.0.1: a config written in that state is not
    fail-closed, it is useless. Refuse instead of writing it.
    """
    token = (keystore.get_till_gateway_token() or "").strip()
    if not token:
        raise TillGatewayError(
            "the till gateway has no shared secret in the keystore (TILL_GATEWAY_TOKEN), so "
            "the API would ignore the client address the gateway sends. No config was "
            "written: run `pharmaos-api pki till-caddyfile --create-token`."
        )
    return token


def till_address(till: Till) -> str:
    """The one address this till may be reached from. Never a range."""
    raw = (till.client_address or "").strip()
    try:
        ipaddress.ip_address(raw)
    except ValueError:
        raise TillGatewayError(
            f"till {till.code} has an address the gateway cannot match ({raw!r}): a till is "
            "one IP address, never a hostname or a range",
            status=409,
        ) from None
    return raw


async def active_addresses(session: AsyncSession) -> tuple[str, ...]:
    """The allowlist: the addresses of the tills that are in service, in registry order."""
    addresses: list[str] = []
    for till in await till_service.list_all(session, active_only=True):
        address = till_address(till)
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise TillGatewayError(
            "no active till: an empty allowlist leaves the gateway with nothing to serve, so "
            "nothing was written. Put a till back in service, or turn LAN access off "
            'explicitly (POST /api/v1/tills/lan-access {"enabled": false}) if this pharmacy '
            "no longer has a counter on the LAN.",
            status=409,
        )
    return tuple(addresses)


def write_config(path: Path, text: str) -> None:
    """Write a device file 0600, atomically: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", text=True)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def write_config_or_explain(path: Path, text: str) -> None:
    """Write the generated config, or say what to do about a folder it may not write.

    Since 30 December 2026 the caddy folder grants Modify to SYSTEM, Administrators and the account
    the install ran as - not to Users - because the file it holds carries the gateway token. A
    device whose app runs under a different Windows account therefore fails HERE, and this is where
    that failure has to become a sentence a pharmacist can act on: a bare 500 from a permission
    error reads as "the product is broken" and leaves nobody with a next step, and a log line
    nobody reads is the same as a silent failure.
    """
    try:
        write_config(path, text)
    except OSError as exc:
        logger.error("could not write the till gateway config at %s: %s", path, exc)
        raise TillGatewayError(
            f"the till gateway config could not be written to {path} "
            f"({exc.__class__.__name__}: {exc}). The Windows account running PharmaOS needs Modify "
            "on that folder: reinstall PharmaOS under that account, or grant it, then try again.",
            status=503,
        ) from exc


def _restore_file(path: Path, previous: str | None) -> bool:
    """Put a file back the way the running gateway still reads it. True on success."""
    try:
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            write_config(path, previous)
    except OSError as exc:
        logger.error("could not restore %s: %s", path, exc)
        return False
    return True


async def apply(
    session: AsyncSession,
    *,
    actor: User | None = None,
    settings: Settings | None = None,
    reloader: GatewayReloader | None = None,
    skip_reload: bool = False,
    pki_dir: Path | str | None = None,
    path: Path | str | None = None,
) -> GatewayApply:
    """Write the gateway config from the registry and reload, or raise.

    Every refusal happens before the CONFIG file is touched, so a gateway that is
    off, a missing secret, an empty allowlist or an unmatched address leaves both
    the config and the running gateway exactly as they were. (The switch's mirror
    may be regenerated from the database on the way, which is bookkeeping, not a
    decision about who is admitted.) A reload that fails puts
    the previous file back, so the file never claims something the gateway is not
    serving.
    """
    config = settings or get_settings()
    if not config.till_gateway_enabled:
        raise TillGatewayError(
            "the till gateway is off (TILL_GATEWAY_ENABLED), so there is no gateway config "
            "to generate. Turn it on before managing tills on the LAN.",
            status=409,
        )
    target = Path(path) if path else caddyfile_path(config)
    # The database is the authority. `persist=True` because this call is about to
    # write the edge config from the answer: an install that predates the database
    # row is seeded, and a mirror that is damaged is regenerated, before admission
    # is derived - never after.
    lan = await read_lan_access(session, config, persist=True)
    # THE SECRET IS ONLY NEEDED BY A GATEWAY THAT SERVES SOMETHING. The closed document has
    # no proxy and names no environment variable, so a device that has never had a gateway
    # token can still record that its surface is closed - which is the whole point of a
    # fresh install being provisioned closed rather than not provisioned at all.
    token = gateway_token() if lan.enabled else ""
    addresses = await active_addresses(session) if lan.enabled else ()
    text = pki_service.till_caddyfile(
        Path(pki_dir) if pki_dir else pki_service.default_dir(),
        listen=config.till_gateway_listen,
        web_upstream=config.till_web_upstream,
        api_upstream=f"{config.api_host}:{config.api_port}",
        allowed_cidrs=addresses,
        gateway_token_env=GATEWAY_TOKEN_ENV,
        serve_nobody=not lan.enabled,
    )
    if target.is_file() and target.read_text(encoding="utf-8") == text:
        # A rename does not move the allowlist; restarting the gateway would drop
        # every till's open connection for nothing.
        return GatewayApply(
            applied=False,
            addresses=addresses,
            path=target,
            reason="the config is unchanged",
            lan_access=lan.enabled,
        )

    # A GATEWAY THAT IS NOT RUNNING HAS NOTHING TO RELOAD, and starting one to serve a
    # config that admits nobody would open :9443 on a device whose switch says closed. A
    # closed surface that accepts connections is exactly the lie TG.7a exists to catch: with
    # LAN access off the port must REFUSE, not answer 404. So the file is written, the mirror
    # follows it, and the helper is left alone - it starts Caddy on the first apply that
    # admits a till.
    nothing_to_reload = (not lan.enabled) and reloader is None and not gateway_running(config)
    loader: GatewayReloader | None = None
    if not skip_reload and not nothing_to_reload:
        loader = reloader or helper_from_settings(config, token=token)
        if loader is None:
            raise TillGatewayError(
                "the till gateway reload helper is not installed "
                f"({helper_path(config)}), so a change to the allowlist could not take effect "
                "at the edge. Nothing was written: install the helper (installer/"
                "till-gateway/Install-TillGatewayHelper.ps1)."
            )

    previous = target.read_text(encoding="utf-8") if target.is_file() else None
    write_config_or_explain(target, text)
    reloaded = False
    reason = ""
    if loader is None:
        reason = (
            "LAN access is off and no gateway is running, so there was nothing to reload"
            if nothing_to_reload
            else "reload was not requested"
        )
    else:
        try:
            # TWO DIRECTIONS, ONE MEANING: the edge ends up matching the file. With the
            # switch on that is a restart on the allowlist; with it off it is a stop,
            # because the closed config has no site block to serve and a port that still
            # accepts would be a closed surface in name only.
            if lan.enabled:
                loader.reload(target)
            else:
                loader.stop(target)
        except TillGatewayError as exc:
            if not _restore_file(target, previous):
                raise TillGatewayError(
                    f"{exc}. The previous config could not be restored, so {target} is newer "
                    "than what the running gateway serves."
                ) from exc
            raise
        reloaded = True

    await audit_service.record(
        session,
        AuditAction.TILL_GATEWAY_APPLIED,
        actor=actor,
        entity_type="till_gateway",
        metadata={
            "path": str(target),
            "listen": config.till_gateway_listen,
            "addresses": list(addresses),
            "lan_access": lan.enabled,
            "reloaded": reloaded,
        },
    )
    return GatewayApply(
        applied=True,
        addresses=addresses,
        path=target,
        reloaded=reloaded,
        reason=reason,
        lan_access=lan.enabled,
        previous=previous,
    )


async def restore_previous(state: GatewayApply, *, settings: Settings | None = None) -> bool:
    """Undo an applied config change: file back, switch back, gateway restarted on it.

    This is the second half of "reload succeeded, then the commit failed". The
    edge and the registry must end up agreeing, so the file the gateway is serving
    goes back to the one that matches the row that was just rolled back. Returns
    False when the gateway could not be put back (the divergence is then healed at
    the next start by :func:`reconcile`).
    """
    if not state.applied or state.path is None:
        return True
    config = settings or get_settings()
    if state.lan_access_before is not None and state.lan_access_before != state.lan_access:
        # The database half of this rollback is the caller's: the transaction that
        # held the new value was rolled back before we got here. The mirror has to
        # follow it back, or the file would state a value the authority does not.
        write_lan_state_file(state.lan_access_before, config)
    if not _restore_file(state.path, state.previous):
        return False
    loader = helper_from_settings(config)
    if loader is None:
        logger.error(
            "restored %s but the reload helper is missing, so the running gateway still "
            "serves the newer config until the next start reconciles it",
            state.path,
        )
        return False
    try:
        loader.reload(state.path)
    except TillGatewayError as exc:
        logger.error("restored %s but the gateway did not reload on it: %s", state.path, exc)
        return False
    return True


async def sync(session: AsyncSession, *, actor: User | None = None) -> GatewayApply:
    """Bring the gateway in line with the registry after a till changed.

    A pharmacy that never turned the gateway on has nothing to sync: that is a
    no-op, not a refusal, so the one-till install keeps working unchanged.
    Everything else goes through :func:`apply` and fails closed.
    """
    config = get_settings()
    if not config.till_gateway_enabled:
        return GatewayApply(
            applied=False,
            reason="the till gateway is off (TILL_GATEWAY_ENABLED)",
        )
    return await apply(session, actor=actor, settings=config)


async def set_lan_access(
    session: AsyncSession,
    *,
    actor: User,
    enabled: bool,
    reloader: GatewayReloader | None = None,
    settings: Settings | None = None,
) -> GatewayApply:
    """Turn LAN access on or off for the whole device.

    The only supported way to serve nobody: every till address stops being
    admitted at the edge while the local device keeps working on loopback. It is
    an administrative decision with its own audit row, not something a till edit
    can produce.
    """
    config = settings or get_settings()
    before = await read_lan_access(session, config, persist=True)
    if before.enabled == enabled:
        # Idempotent: still make sure the config and the mirror match the switch.
        state = await apply(session, actor=actor, settings=config, reloader=reloader)
        return state
    # Database first, then the mirror, then the edge. If the apply fails, both are
    # put back in this transaction and the router's rollback undoes the row too.
    await _store_lan_access(session, enabled, config)
    try:
        state = await apply(session, actor=actor, settings=config, reloader=reloader)
    except TillGatewayError:
        await _store_lan_access(session, before.enabled, config)
        raise
    await audit_service.record(
        session,
        AuditAction.TILL_LAN_ACCESS_CHANGED,
        actor=actor,
        entity_type="till_gateway",
        metadata={
            "enabled": enabled,
            "cause": LAN_CAUSE_SET,
            "addresses": list(state.addresses),
            "path": str(state.path) if state.path is not None else None,
        },
    )
    return GatewayApply(
        applied=state.applied,
        addresses=state.addresses,
        path=state.path,
        reloaded=state.reloaded,
        reason=state.reason,
        lan_access=enabled,
        previous=state.previous,
        lan_access_before=before.enabled,
    )


async def reconcile(*, settings: Settings | None = None) -> GatewayApply | None:
    """Heal a config/registry divergence at start-up.

    The window this covers: the config was written and the gateway reloaded, then
    the process died before the registry commit (or before the compensating
    restore). On the next start the file is regenerated from the registry and
    reloaded if it differs. Never fatal: a gateway that cannot be reconciled is
    logged and left alone.
    """
    config = settings or get_settings()
    if not config.till_gateway_enabled:
        return None
    from pharmaos_api.db import get_session_factory  # local: db imports config

    async with get_session_factory()() as session:
        try:
            result = await apply(session, settings=config)
        except TillGatewayError as exc:
            logger.warning("till gateway reconciliation skipped: %s", exc)
            return None
        await session.commit()
    if result.applied:
        logger.warning(
            "till gateway config did not match the till registry at start-up and was "
            "rewritten: %s",
            describe(result),
        )
    return result


def describe(result: GatewayApply) -> str:
    """One line for a log or an operator message."""
    if not result.applied:
        return f"till gateway not rewritten: {result.reason}"
    state = "reloaded" if result.reloaded else "written, not reloaded"
    if not result.lan_access:
        return f"till gateway {state} at {result.path}: LAN access is off"
    return f"till gateway {state} at {result.path}: {', '.join(result.addresses)}"


# ---------------------------------------------------------------------------
# What the edge is serving right now (the settings screen reads this)
# ---------------------------------------------------------------------------


def parse_admitted(text: str) -> tuple[str, ...] | None:
    """The addresses a rendered config admits, or None when it admits nobody.

    None is "no matcher at all", which is what LAN access off renders, and it is
    deliberately different from an empty tuple: a matcher with no address would
    be a mistake, while no matcher is a decision.
    """
    match = _MATCHER_RE.search(text)
    if match is None:
        return None
    return tuple(match.group(1).split())


def config_state(settings: Settings | None = None) -> dict[str, object]:
    """The generated config as it is on disk, read fresh every time.

    Never from a stored field: the file is the thing the gateway reads, so it is
    the thing the screen has to report. ``mode`` is one of ``allowlist``,
    ``serve_nobody``, ``missing`` (nothing was ever written) or ``unreadable``.
    """
    config = settings or get_settings()
    path = caddyfile_path(config)
    try:
        raw = path.read_bytes()
        written_at = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(timespec="seconds")
    except FileNotFoundError:
        return {
            "path": str(path),
            "exists": False,
            "written_at": None,
            "mode": "missing",
            "admits": None,
            "sha256": None,
        }
    except OSError as exc:
        logger.warning("the till gateway config at %s could not be read: %s", path, exc)
        return {
            "path": str(path),
            "exists": True,
            "written_at": None,
            "mode": "unreadable",
            "admits": None,
            "sha256": None,
        }
    text = raw.decode("utf-8", errors="replace")
    admits = parse_admitted(text)
    return {
        "path": str(path),
        "exists": True,
        "written_at": written_at,
        "mode": "serve_nobody" if not admits else "allowlist",
        "admits": list(admits) if admits is not None else None,
        # What the helper compares its running process against: a hash, never the
        # file (it carries the gateway secret).
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


@dataclass(frozen=True)
class SecretPosture:
    """Where the gateway secret lives, and whether that place is closed enough.

    ``ok``       nothing on disk carries it: the config names the variable and the
                 helper hands Caddy the value through its environment.
    ``too_open`` a literal secret is in the config and another account can read it.
    ``unknown``  this device cannot tell, which is not a pass: no config yet, a
                 config that does not say which secret it stamps, a keystore with no
                 secret to give the helper, or a platform whose permissions cannot be
                 checked from here.
    """

    state: str
    detail: str
    path: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {"state": self.state, "detail": self.detail, "path": self.path}


def secret_posture(settings: Settings | None = None) -> SecretPosture:
    """Check, on every status request, what could hold the gateway secret.

    The generated config must not carry the secret: it is handed to ``caddy run``
    in the environment (pki_service.till_caddyfile writes ``{env.PHARMAOS_GATEWAY_TOKEN}``).
    An installer or an operator who pastes a literal back into the file would
    otherwise leave it readable by every account on the box, and nothing would
    say so. This is that "so".
    """
    config = settings or get_settings()
    path = caddyfile_path(config)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return SecretPosture("unknown", "the gateway config is not written yet", str(path))
    except OSError as exc:
        logger.warning("the till gateway config at %s could not be read: %s", path, exc)
        return SecretPosture("unknown", "the gateway config cannot be read", str(path))
    if f"{{env.{GATEWAY_TOKEN_ENV}}}" in text:
        if not (keystore.get_till_gateway_token() or "").strip():
            return SecretPosture(
                "unknown",
                "the config asks Caddy for the secret through the environment, but the API "
                "has none in its keystore to give the helper",
                str(path),
            )
        return SecretPosture(
            "ok",
            "the secret is handed to Caddy through the environment and is not written to any file",
            str(path),
        )
    if GATEWAY_TOKEN_HEADER not in text:
        return SecretPosture(
            "unknown", "the config does not say which secret the gateway stamps", str(path)
        )
    if os.name == "nt":
        return SecretPosture(
            "unknown",
            "the config carries a literal secret and its Windows ACL cannot be checked from "
            "here; installer/verify/Verify-TillGateway.ps1 checks it on the device",
            str(path),
        )
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        return SecretPosture("unknown", "the config cannot be inspected", str(path))
    if mode & 0o077:
        return SecretPosture(
            "too_open",
            f"the config carries a literal secret and is readable beyond its owner "
            f"(mode {mode:04o})",
            str(path),
        )
    return SecretPosture(
        "ok", f"the config carries a literal secret, owner-only (mode {mode:04o})", str(path)
    )


def helper_state(settings: Settings | None = None) -> dict[str, object]:
    """Whether the installer's helper is actually there, and runnable.

    On Windows "executable" can only mean "present" from here: whether the app
    account may run it is an ACL question, and the acceptance script
    (installer/verify/Verify-TillGateway.ps1) is what checks that.
    """
    config = settings or get_settings()
    path = helper_path(config)
    try:
        installed = path.is_file()
    except OSError:
        installed = False
    return {
        "path": str(path),
        "installed": installed,
        "executable": bool(installed and os.access(path, os.X_OK)),
        "timeout_seconds": config.till_caddy_reload_timeout_seconds,
    }


async def registry_state(session: AsyncSession) -> dict[str, object]:
    """The allowlist the registry says should be admitted. Never raises.

    An empty registry is a state to show, not an error to raise: the status screen
    has to be able to describe a device that has no counter. An address the
    gateway cannot match (a hostname, a range) is reported separately, because it
    is a real reason a change would be refused.
    """
    addresses: list[str] = []
    invalid: list[dict[str, str]] = []
    for till in await till_service.list_all(session, active_only=True):
        raw = (till.client_address or "").strip()
        try:
            ipaddress.ip_address(raw)
        except ValueError:
            invalid.append({"code": till.code, "address": raw})
            continue
        if raw not in addresses:
            addresses.append(raw)
    return {"admits": addresses, "invalid": invalid}


def divergence(
    *,
    gateway_enabled: bool,
    lan_enabled: bool,
    config: dict[str, Any],
    registry: dict[str, Any],
) -> dict[str, Any]:
    """Do the edge and the registry agree, and if not, in which direction.

    ``in_sync`` is the only happy state. ``diverged`` names both sides, so the
    screen can say which till is admitted without a row (or revoked but still
    admitted). ``unknown`` is what we say when the file cannot be read, rather
    than assuming it matches.
    """
    if not gateway_enabled:
        return {
            "state": "gateway_off",
            "admitted_not_in_registry": [],
            "in_registry_not_admitted": [],
        }
    mode = str(config.get("mode"))
    if mode in {"missing", "unreadable"}:
        return {
            "state": "unknown",
            "reason": "config_missing" if mode == "missing" else "config_unreadable",
            "admitted_not_in_registry": [],
            "in_registry_not_admitted": [],
        }
    admitted = [str(a) for a in (config.get("admits") or [])]
    wanted = [str(a) for a in (registry.get("admits") or [])]
    admitted_not_in_registry = [a for a in admitted if a not in wanted]
    in_registry_not_admitted = [a for a in wanted if a not in admitted]
    if not lan_enabled:
        # Serving nobody is a decision, so the registry not being admitted is
        # expected. Something admitted anyway is not.
        if admitted_not_in_registry:
            return {
                "state": "diverged",
                "admitted_not_in_registry": admitted_not_in_registry,
                "in_registry_not_admitted": [],
            }
        return {
            "state": "lan_access_off",
            "admitted_not_in_registry": [],
            "in_registry_not_admitted": [],
        }
    if admitted_not_in_registry or in_registry_not_admitted:
        return {
            "state": "diverged",
            "admitted_not_in_registry": admitted_not_in_registry,
            "in_registry_not_admitted": in_registry_not_admitted,
        }
    return {"state": "in_sync", "admitted_not_in_registry": [], "in_registry_not_admitted": []}


def _process_facts(record: GatewayRecord) -> dict[str, object]:
    """The helper's own observations, reshaped for the screen. No interpretation."""
    if record.record is None:
        return {
            "known": False,
            "problem": record.problem,
            "phase": None,
            "pid": None,
            "started_at": None,
            "config_sha256": None,
            "observed_at": None,
            "last_validation": None,
            "last_apply": None,
        }
    data = record.record
    return {
        "known": True,
        "problem": None,
        "phase": data.get("phase"),
        "pid": data.get("pid"),
        "started_at": data.get("process_started_at"),
        "config_sha256": data.get("config_sha256"),
        "observed_at": data.get("updated_at"),
        "last_validation": data.get("last_validation"),
        "last_apply": data.get("last_apply"),
    }


async def last_apply(session: AsyncSession) -> dict[str, object] | None:
    """The newest recorded apply, so the screen can say when the edge last moved."""
    row = (
        await session.execute(
            select(
                AuditLog.action, AuditLog.created_at, AuditLog.actor_username, AuditLog.metadata_
            )
            .where(
                AuditLog.action.in_(
                    [AuditAction.TILL_GATEWAY_APPLIED, AuditAction.TILL_LAN_ACCESS_CHANGED]
                )
            )
            # THE SAME TIEBREAK AS THE TILL SCREEN, for the same reason: both rows this query can
            # return are written in ONE transaction - naming a till writes the registry change and
            # the gateway apply together - so created_at cannot separate them, and `id` is a random
            # UUID that makes the answer repeat without making it right. chain_seq is the insert
            # order, dense and gap-free; NULLS LAST because a pre-chain row carries NULL and DESC
            # would put it first.
            .order_by(AuditLog.created_at.desc(), text("audit_logs.chain_seq DESC NULLS LAST"))
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    meta = row.metadata_ or {}
    return {
        "action": row.action,
        "at": row.created_at.isoformat(),
        "actor": row.actor_username,
        "addresses": list(meta.get("addresses") or []),
        "reloaded": meta.get("reloaded"),
        "lan_access": meta.get("lan_access"),
    }


async def status(session: AsyncSession, settings: Settings | None = None) -> dict[str, object]:
    """Everything the till screen needs about the gateway, computed per request.

    Nothing here is remembered between requests: the config is read from disk, the
    helper is stat-ed, the switch is read, the registry is queried, and the two
    allowlists are compared. A value this device cannot know is ``null`` (the
    screen shows "unknown"), never a plausible default.
    """
    config = settings or get_settings()
    lan = await read_lan_access(session, config)
    cfg = config_state(config)
    helper = helper_state(config)
    registry = await registry_state(session)
    enabled = bool(config.till_gateway_enabled)
    blocked = None
    if enabled and not helper["installed"]:
        blocked = "helper_missing"
    diverged = divergence(
        gateway_enabled=enabled, lan_enabled=lan.enabled, config=cfg, registry=registry
    )
    record = read_gateway_state(config)
    process = _process_facts(record)
    secret = secret_posture(config)
    return {
        "gateway": {
            "enabled": enabled,
            "listen": config.till_gateway_listen,
            "web_upstream": config.till_web_upstream,
            "lan_access": "on" if lan.enabled else "off",
            "lan_access_updated_at": lan.updated_at,
        },
        "helper": helper,
        "config": cfg,
        #: Where the gateway secret lives and whether that place is closed enough.
        "secret": secret.as_dict(),
        "registry": registry,
        "divergence": diverged,
        #: What the helper last observed about the process it owns (facts only).
        "process": process,
        #: The one word the screen leads with, derived here and never stored.
        "state": derive_state(
            gateway_enabled=enabled,
            helper=helper,
            config=cfg,
            secret=secret.as_dict(),
            registry=registry,
            record=record,
            diverged=diverged["state"] == "diverged",
        ),
        "last_apply": await last_apply(session),
        #: What a change that moves the allowlist would do right now.
        "change_blocked": blocked,
    }
