"""The audit answers, or names a boundary. It does not crash.

Two routes added on 2026-12-18 (the licence acceptance pair) walked the resolver round a
cycle: a name bound to a dict that spreads a name bound to that dict. `seen` bounded function
identities, so a call that called itself stopped, but the expression being resolved was never
in the set, and the walk went round until Python raised RecursionError - eight tests failing
with one crash rather than one test failing with an answer.

A payload that refers to itself has no fixed set of keys, so it is a named boundary. This test
is the reproduction: on the tree before the guard it raises RecursionError.
"""

from __future__ import annotations

from pharmaos_api.harness_contract import iter_operations
from pharmaos_api.main import app
from pharmaos_api.response_key_audit import audit


def test_a_payload_that_refers_to_itself_is_read_not_followed_for_ever() -> None:
    report = audit(iter_operations(app))
    assert report.checked >= 270, "the surface walk found too little to be checking anything"
    assert report.resolved, "no return path was read at all"
    assert not report.drops


def test_the_acceptance_routes_are_read_rather_than_crashing_the_audit() -> None:
    """The two routes that produced the cycle, named so a regression points at them."""
    report = audit(iter_operations(app))
    for route in (
        "POST /api/v1/license/tamper/accept-damaged-history",
        "POST /api/v1/license/tamper/accept-restored-history",
    ):
        assert route not in report.unresolved, f"{route} could not be read"
