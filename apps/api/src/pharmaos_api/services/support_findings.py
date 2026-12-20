"""Findings that belong in a support bundle.

A support bundle is what a developer reads when a pharmacy reports a problem. Logs
say what happened; findings say what is WRONG with the installation right now,
in a shape that cannot be skimmed past.

First entry: the runtime role. While a device is still connecting as the database
owner (role provisioning has not run), every privilege REVOKE in the schema is
paper. That is a temporary migration state, not a supported configuration, so it
must be visible in the bundle without anyone having to read a log line.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from pharmaos_api.config import Settings


def collect(settings: Settings) -> list[dict[str, Any]]:
    """The findings for the current installation. Empty is the healthy state."""
    findings: list[dict[str, Any]] = []
    if settings.runtime_uses_owner_role:
        findings.append(
            {
                "id": "runtime-role-owner",
                "severity": "warning",
                "title": "The API is running as the database owner",
                "detail": (
                    f"runtime_role={settings.runtime_role} " f"expected_role={settings.db_app_user}"
                ),
                "action": (
                    "Run role provisioning (pharmaos-api migrate) so the application "
                    "role gets its password; this is a temporary migration state and "
                    "is scheduled for removal."
                ),
            }
        )
    return findings
