# ruff: noqa: F811, F401
"""A failed interaction check has a route forward, and the route belongs to a manager.

Pinned here: the grant names the failure it was given (an empty one is refused), a cashier cannot
grant their own override, and a user without the acknowledgment permission cannot grant one at
all. The happy path needs a live dataset and a full sale, and is exercised end to end by the POS
suite; what this file pins is the three refusals that make the grant a control rather than a
bypass.
"""

import uuid

import pytest

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.services import ddi_service


class _Requester:
    def __init__(self, uid):
        self.id = uid
        self.username = "cashier"


class _Approver:
    def __init__(self, uid):
        self.id = uid
        self.username = "manager"
        self.full_name = "Manager"


@pytest.mark.asyncio
async def test_an_override_must_name_the_check_that_failed(monkeypatch):
    called = {}

    async def _no_auth(*a, **k):  # pragma: no cover - must not be reached
        called["auth"] = True
        return _Approver(uuid.uuid4())

    monkeypatch.setattr("pharmaos_api.services.auth_service.authenticate", _no_auth)
    with pytest.raises(ApiError) as err:
        await ddi_service.issue_override_ack(
            None,
            requester=_Requester(uuid.uuid4()),
            branch_id=uuid.uuid4(),
            basket_items=[("m1", "p1", "1")],
            failure="   ",
            approver_username="manager",
            approver_password="x",
        )
    assert err.value.http_status == 422
    # THE REFUSAL HAPPENS BEFORE ANY CREDENTIAL IS TOUCHED: a request that cannot say what failed
    # is not a request an approver should be asked to sign.
    assert "auth" not in called


@pytest.mark.asyncio
async def test_a_cashier_cannot_grant_their_own_override(monkeypatch):
    same = uuid.uuid4()
    requester = _Requester(same)

    async def _auth(*a, **k):
        return _Approver(same)

    async def _has_perm(*a, **k):
        return True

    monkeypatch.setattr("pharmaos_api.services.auth_service.authenticate", _auth)
    monkeypatch.setattr("pharmaos_api.deps.user_has_permission", _has_perm)
    with pytest.raises(ApiError) as err:
        await ddi_service.issue_override_ack(
            None,
            requester=requester,
            branch_id=uuid.uuid4(),
            basket_items=[("m1", "p1", "1")],
            failure="the interaction service did not answer",
            approver_username="cashier",
            approver_password="x",
        )
    assert err.value.code == ErrorCode.DDI_PERMISSION_DENIED


@pytest.mark.asyncio
async def test_an_approver_without_the_permission_is_refused(monkeypatch):
    async def _auth(*a, **k):
        return _Approver(uuid.uuid4())

    async def _no_perm(*a, **k):
        return False

    monkeypatch.setattr("pharmaos_api.services.auth_service.authenticate", _auth)
    monkeypatch.setattr("pharmaos_api.deps.user_has_permission", _no_perm)
    with pytest.raises(ApiError) as err:
        await ddi_service.issue_override_ack(
            None,
            requester=_Requester(uuid.uuid4()),
            branch_id=uuid.uuid4(),
            basket_items=[("m1", "p1", "1")],
            failure="the interaction service did not answer",
            approver_username="intern",
            approver_password="x",
        )
    assert err.value.code == ErrorCode.DDI_PERMISSION_DENIED
