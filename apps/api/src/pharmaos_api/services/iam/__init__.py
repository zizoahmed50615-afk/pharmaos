"""IAM v2: the authorization engine and its anti-escalation guards.

Landed by the rescue patch from the closed repository. `deps.effective_permission_codes` remains
the single definition every route already uses; this package is where a DENY, a per-permission
explanation and the escalation rules live, so the two cannot answer differently once wired (see
docs/IAM-wiring.md).
"""
