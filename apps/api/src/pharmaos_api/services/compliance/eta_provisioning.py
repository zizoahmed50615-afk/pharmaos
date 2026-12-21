"""Provisioning checks for the ETA e-receipt credentials: what is set, what is missing, and writing.

Split out of the CLI so the answers can be tested without a device, a database or a keyring. The
command that uses this is `python -m pharmaos_api.cli eta-provision`.

Two rules shape it:

1. A secret is never printed. The report carries whether an entry is set, how long it is and a
   short sha256 fingerprint, so two devices can be compared without either one revealing the value.
2. Missing is named, not summarised. "Not configured" sends an operator to a document; the name of
   the settings field or keystore entry sends them to the line to fix.
"""

from __future__ import annotations

import hashlib

from pharmaos_api.services.compliance.eta_http_adapter import (
    REQUIRED_KEYSTORE_ENTRIES,
    REQUIRED_SETTINGS,
)

#: Which secret field of the provisioning input fills which keystore entry. The input keys are what
#: the JSON on stdin carries; the entry names are what the adapter reads.
PROVISION_INPUT_KEYS = {
    "client_secret": "ETA_CLIENT_SECRET",
    "pre_shared_key": "ETA_PRESHARED_KEY",
}


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def secret_report(read_secret) -> dict[str, dict[str, object]]:
    """Per keystore entry: set, length and fingerprint. Never the value."""
    report: dict[str, dict[str, object]] = {}
    for entry in REQUIRED_KEYSTORE_ENTRIES.values():
        value = read_secret(entry)
        text = str(value) if value is not None else ""
        report[entry] = (
            {"set": True, "length": len(text), "sha256_prefix": _fingerprint(text)}
            if text
            else {"set": False}
        )
    return report


def settings_report(settings: object) -> tuple[dict[str, dict[str, object]], list[str]]:
    """Per non-secret setting: set or not, plus the env var that carries it.

    Returns the report and the names of the missing ones, phrased the way an operator can act on:
    the settings field first, then the env var to put it in.
    """
    report: dict[str, dict[str, object]] = {}
    missing: list[str] = []
    for name in REQUIRED_SETTINGS:
        value = getattr(settings, name, None)
        text = str(value).strip() if value is not None else ""
        report[name] = {"set": bool(text), "env": name.upper()}
        if not text:
            missing.append(f"{name} (env {name.upper()})")
    return report, missing


def parse_secret_input(payload: object) -> tuple[dict[str, str], list[str]]:
    """Read the provisioning input into {keystore entry: value}.

    Accepts the two documented keys (client_secret, pre_shared_key) or the keystore entry names
    themselves, because an operator copying from the runbook will use one or the other. Anything
    empty is dropped and named, so a blank line cannot silently overwrite a working secret.
    """
    if not isinstance(payload, dict):
        return {}, ["the input must be a JSON object"]
    accepted = dict(PROVISION_INPUT_KEYS)
    accepted.update({entry: entry for entry in REQUIRED_KEYSTORE_ENTRIES.values()})
    provided: dict[str, str] = {}
    problems: list[str] = []
    for key, entry in accepted.items():
        if key not in payload:
            continue
        value = str(payload.get(key) or "").strip()
        if value:
            provided[entry] = value
        else:
            problems.append(f"{key} was given but empty")
    if not provided and not problems:
        problems.append(
            "no secret in the input: expected " + " or ".join(sorted(PROVISION_INPUT_KEYS))
        )
    return provided, problems


def write_secrets(
    provided: dict[str, str], *, set_secret, read_secret
) -> tuple[list[str], list[str]]:
    """Write the secrets, then read each one back and compare.

    A write that does not read back identically is a failure, not a success with a warning: the
    whole point of the command is that the adapter will find these entries later.
    """
    written: list[str] = []
    problems: list[str] = []
    for entry, value in provided.items():
        set_secret(entry, value)
        written.append(entry)
        if read_secret(entry) != value:
            problems.append(f"{entry} did not read back identically after writing")
    return written, problems


def checklist(settings: object, *, read_secret) -> dict[str, object]:
    """The whole credential picture: the two secrets, the non-secret settings, and completeness."""
    secrets = secret_report(read_secret)
    settings_fields, missing_settings = settings_report(settings)
    missing = [
        f"keystore entry {entry} is not set" for entry, item in secrets.items() if not item["set"]
    ]
    missing += [f"setting {item} is not set" for item in missing_settings]
    return {
        "keystore": secrets,
        "settings": settings_fields,
        "missing": missing,
        "complete": not missing,
    }


def serial_comparison(would_send: str | None, expected: str | None) -> dict[str, object]:
    """Compare the serial this device would send with the one ETA registered for the POS.

    Empty on either side is NOT a match and not a pass: a device that cannot produce a serial, or
    an operator who gave nothing to compare against, has no evidence either way, and the caller
    reports that rather than a green tick. Surrounding whitespace is trimmed because it comes from
    a form or a chat message; case is not touched, because a serial is compared, not normalised.
    """
    expected_text = (expected or "").strip()
    if not expected_text:
        return {}
    candidate = (would_send or "").strip()
    return {
        "expected": expected_text,
        "would_send": candidate or None,
        "matches": bool(candidate) and candidate == expected_text,
    }
