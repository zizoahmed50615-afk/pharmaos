"""IAM: the one authorization decision and the anti-escalation rules around it."""

from pharmaos_api.services.iam.authorization_service import (
    AuthorizationService,
    PermissionAccess,
    account_is_active,
    explain_authorization,
    get_effective_permissions,
    has_all_permissions,
    has_any_permission,
    has_permission,
)
from pharmaos_api.services.iam.iam_guard import (
    assert_can_assign_role,
    assert_can_grant,
    assert_can_manage,
    assert_can_set_branches,
    can_manage,
)

__all__ = [
    "AuthorizationService",
    "PermissionAccess",
    "account_is_active",
    "assert_can_assign_role",
    "assert_can_grant",
    "assert_can_manage",
    "assert_can_set_branches",
    "can_manage",
    "explain_authorization",
    "get_effective_permissions",
    "has_all_permissions",
    "has_any_permission",
    "has_permission",
]
