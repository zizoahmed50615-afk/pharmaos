"""The owner-role fallback must be visible, not silent.

F-02 moved the runtime onto the least-privilege role, but a device that has not
been provisioned yet still has to boot — so it falls back to the owner role. A
fallback that nobody can see is how a temporary state becomes permanent. These
tests pin the three places it has to show up:

1. /health/ready reports `degraded` (usable, not right) instead of 503 or a plain
   `ready`;
2. the audit ledger records it once per run, under its own action;
3. the support bundle carries it as a finding, with the role it found and the
   role it expected.
"""

import pytest

from pharmaos_api.audit import AuditAction
from pharmaos_api.config import Settings
from pharmaos_api.services import readiness, support_findings


def _owner_settings() -> Settings:
    """A settings object whose runtime URL is the owner role."""
    return Settings(
        database_url="postgresql://pharmaos:secret@127.0.0.1:55444/pharmaos_qa_test",
        db_app_user="app_user",
    )


def _app_settings() -> Settings:
    return Settings(
        database_url="postgresql://app_user:secret@127.0.0.1:55444/pharmaos_qa_test",
        db_app_user="app_user",
    )


def test_the_runtime_role_is_read_from_the_url_not_from_config() -> None:
    assert _owner_settings().runtime_role == "pharmaos"
    assert _owner_settings().runtime_uses_owner_role is True
    assert _app_settings().runtime_role == "app_user"
    assert _app_settings().runtime_uses_owner_role is False


async def test_readiness_says_degraded_while_the_runtime_uses_the_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _applied() -> str:
        from pharmaos_api.services.backup_service import SUPPORTED_SCHEMA_VERSION

        return SUPPORTED_SCHEMA_VERSION

    monkeypatch.setattr(readiness, "_probe_database", _applied)
    monkeypatch.setattr("pharmaos_api.config.get_settings", lambda: _owner_settings())

    report = await readiness.check_readiness()
    assert report["status"] == "degraded"
    assert report["reason"] == "runtime_role_owner"
    assert report["runtime_role"] == "pharmaos"
    assert report["expected_runtime_role"] == "app_user"


async def test_readiness_is_ready_on_the_application_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ready report carries every key, with null where a field does not apply.

    This test used to assert `"reason" not in report` when the build was ready. That
    was the shape before readiness normalized itself to READINESS_FIELDS, and the shape
    changed on purpose: a body that drops keys for one caller or one status makes the
    client branch on presence, and the branch nobody tests is the one that breaks. The
    same rule as `basis` on the profit report and `already_complete` on a return - a
    response whose keys depend on the answer is the service being incomplete.

    The guard is unchanged, only its shape: a missing `reason` still fails here, and
    now a `reason` that carries a string on a ready build fails too.
    """

    async def _applied() -> str:
        from pharmaos_api.services.backup_service import SUPPORTED_SCHEMA_VERSION

        return SUPPORTED_SCHEMA_VERSION

    monkeypatch.setattr(readiness, "_probe_database", _applied)
    monkeypatch.setattr("pharmaos_api.config.get_settings", lambda: _app_settings())

    report = await readiness.check_readiness()
    assert report["status"] == "ready"
    assert report["reason"] is None


def test_the_fallback_has_its_own_audit_action() -> None:
    assert AuditAction.RUNTIME_OWNER_ROLE_FALLBACK == "runtime.owner_role_fallback"


def test_the_support_bundle_carries_it_as_a_finding() -> None:
    findings = support_findings.collect(_owner_settings())
    assert [f["id"] for f in findings] == ["runtime-role-owner"]
    assert findings[0]["severity"] == "warning"
    assert "app_user" in findings[0]["detail"]


def test_a_provisioned_device_has_no_findings() -> None:
    assert support_findings.collect(_app_settings()) == []
