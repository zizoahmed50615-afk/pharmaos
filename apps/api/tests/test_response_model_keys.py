"""A model is a filter: the fields it omits are fields the response stops sending.

The branch that declared a response model on every operation was typed from the OpenAPI surface,
and a model written from the surface describes the contract rather than the handler. Where the two
differ the model wins, the response loses a key, and nothing goes red unless a test happens to read
that key - which is how `eta_branch_code` and `eta_activity_code` were dropped from the ETA settings
route, and how `payload_version` was typed `str` against an `Integer` column.

This test reads the keys each handler's return path actually produces out of the source and compares
them with the fields its model declares. Three rules, all of them fatal:

* a key a handler produces that its model does not declare is a DROP;
* a route whose return path cannot be read statically must be named in
  `response_model_key_ratchet.json` with its reason - an unnamed unresolved route is a check that
  quietly covers less than it claims;
* a ratchet entry that no longer needs its excuse must be deleted, so the set can only shrink.

The counts are printed on every run, pass or fail. A check that compares nothing and passes is the
failure mode this whole file exists to end, and the only way to see it is the number.

AND THE RULE THIS FILE IS AN INSTANCE OF, written here because it took three failures in one night
to learn: EVERY CHECK THAT EXISTS HAS TO BE ABLE TO STOP THE THING IT GUARDS, OR IT IS A COMMENT
WITH A SHELL SCRIPT AROUND IT. The three that did not, all on 2026-12-24: a register header check
that exits 1 while the gate certifying the register never calls it; a regenerator that rewrote the
proofs it could not reproduce, because nothing made it stop; and a commit chain that printed a
failing tsc and ran the commit anyway. This file is the counter-example - its failure is the thing
that blocks the merge - and the rule is worth more than any one of them.
"""

from __future__ import annotations

import json
from pathlib import Path

from pharmaos_api.harness_contract import iter_operations
from pharmaos_api.main import app
from pharmaos_api.response_key_audit import audit

RATCHET = Path(__file__).with_name("response_model_key_ratchet.json")


def _ratchet() -> dict[str, object]:
    return json.loads(RATCHET.read_text(encoding="utf-8"))


def _audit():  # noqa: ANN202 - the report type lives in the module under test
    report = audit(iter_operations(app))
    print(
        f"\nresponse-model keys: {report.checked} typed operations, "
        f"{len(report.resolved)} return paths read, "
        f"{len(report.unresolved)} unresolved, "
        f"{len(report.drops)} dropped keys, "
        f"{len(report.unproduced)} declared-but-never-produced, "
        f"{len(report.unreadable)} with a named boundary"
    )
    for route, reason in sorted(report.unreadable.items()):
        print(f"  boundary: {route} ({reason})")
    for route, reason in sorted(report.unresolved.items()):
        print(f"  unresolved: {route} ({reason})")
    return report


def test_the_audit_compares_the_whole_surface() -> None:
    """The guard against a check that compares nothing: every typed operation is accounted for."""
    report = _audit()
    assert report.checked >= 270, (
        f"only {report.checked} typed operations were audited - the surface walk is broken, and a "
        "check that compares a handful of routes passes no matter what the rest say"
    )
    assert report.resolved, "no return path was read at all: the resolver found nothing to compare"


def test_no_model_drops_a_key_its_handler_produces() -> None:
    report = _audit()
    known = {
        (entry["route"], entry["key"]) for entry in _ratchet().get("drops", [])  # type: ignore[union-attr]
    }
    fresh = [drop for drop in report.drops if (drop.route, drop.key) not in known]
    assert not fresh, (
        "these response models drop a key their handler produces, so the field stops reaching "
        "clients and no screen says why:\n\n" + "\n\n".join(drop.as_line() for drop in fresh)
    )


def test_a_ratcheted_drop_that_is_fixed_is_removed_from_the_ratchet() -> None:
    report = _audit()
    present = {(drop.route, drop.key) for drop in report.drops}
    stale = [
        entry
        for entry in _ratchet().get("drops", [])  # type: ignore[union-attr]
        if (entry["route"], entry["key"]) not in present
    ]
    assert not stale, (
        "these entries are fixed, so delete them from response_model_key_ratchet.json rather than "
        f"leaving the list longer than the defect: {stale}"
    )


def test_a_required_field_no_handler_produces_fails_the_route() -> None:
    """The failure that matters: the model REQUIRES a key the handler never builds.

    FastAPI validates the payload against the model, the key is absent, and every caller of that
    route gets a 500 - so this is not documentation drift, it is a route that cannot answer. An
    OPTIONAL field nothing produces is a different, quieter thing, and the next test is where that
    gets reported instead.
    """
    report = _audit()
    known = {(entry["route"], entry["key"]) for entry in _ratchet().get("required_unproduced", [])}  # type: ignore[union-attr]
    fresh = [entry for entry in report.required_unproduced if (entry.route, entry.key) not in known]
    assert not fresh, (
        "these models require a key no return path produces, so the route answers 500 to every "
        "caller. Fix the handler, or make the field optional if the response can omit it:\n\n"
        + "\n".join(entry.as_line() for entry in fresh)
    )
    present = {(entry.route, entry.key) for entry in report.required_unproduced}
    stale = [
        entry
        for entry in _ratchet().get("required_unproduced", [])  # type: ignore[union-attr]
        if (entry["route"], entry["key"]) not in present
    ]
    assert not stale, (
        "these required-field defects are fixed, so delete them from "
        f"response_model_key_ratchet.json: {stale}"
    )


def test_an_optional_field_no_handler_produces_is_reported_not_failed() -> None:
    """Reporting, not failing: a model documenting a field that never arrives.

    The list is printed on every run so it cannot grow unnoticed, but an optional field the handler
    leaves out is a response that still answers - failing a build on it would teach people to widen
    the ratchet instead of reading the list.
    """
    report = _audit()
    print(
        f"\noptional declared-but-never-produced: {len(report.optional_unproduced)}"
        + "".join(f"\n  {entry.as_line()}" for entry in report.optional_unproduced)
    )
    assert len(report.optional_unproduced) <= 40, (
        f"{len(report.optional_unproduced)} optional fields are never produced - past this point "
        "the walk has stopped reading return paths and is reporting the model surface instead"
    )


def test_requiredness_survives_a_nullable_field() -> None:
    """A nullable parent is optional; the keys inside it are still required when it is sent.

    `price_check: PriceCheckRowData | None = None` means the route may answer null there. It does
    not mean the handler may send a `price_check` object with half its required keys missing: that
    is a 500 the moment a check exists. An audit that treated a nullable parent as making its
    children optional reported the receive route's five missing names as documentation drift, and
    the real defect hid among them.
    """
    from pydantic import BaseModel

    from pharmaos_api.response_key_audit import _declared_fields

    class Inner(BaseModel):
        always: str
        sometimes: str | None

    class Outer(BaseModel):
        required_inner: Inner
        optional_inner: Inner | None = None

    fields = _declared_fields(Outer)
    assert fields["required_inner.always"][1] is True
    assert fields["required_inner.sometimes"][1] is True
    assert fields["optional_inner"][1] is False, "a nullable field with a default is not required"
    assert fields["optional_inner.always"][1] is True, (
        "a key inside a nullable field was reported as optional: when the handler does send that "
        "object, an absent required key is still a 500"
    )
    assert fields["optional_inner.sometimes"][1] is True


def test_a_route_with_a_named_boundary_says_what_the_walk_could_not_read() -> None:
    """A verdict with a boundary, not a shrug: the model was compared, and this part was not.

    The alternative to this list is `unresolved`, and an unresolved route is a check that is not
    checking at all. A boundary route is checked everywhere except the part named - so the reason
    has to name the construct, and it has to stay on the list until the walk learns to read it.
    """
    report = _audit()
    entries = {entry["route"]: entry for entry in _ratchet().get("unreadable", [])}  # type: ignore[union-attr]
    for route, reason in sorted(report.unreadable.items()):
        assert route in entries, (
            f"{route} answered a verdict with an unreadable part ({reason}) and is not in the "
            "ratchet: name it there with the reason, or teach the walk the construct"
        )
        assert reason.strip(), f"{route} has a boundary with no reason recorded"
        label = str(entries[route].get("label", ""))
        assert label.startswith(("permanent", "temporary")), (
            f"{route} has a boundary with no label. Say whether it is `permanent:` by nature - a "
            "map keyed at run time that the model declares as a dict, and nobody should look at it "
            "again - or `temporary:` with what would make it readable. A list that mixes the two "
            "without saying which is the place things go to be forgotten."
        )
        if label.startswith("temporary"):
            assert "readable if" in label, (
                f"{route} is labelled temporary and does not say what would make it readable, "
                "which makes it permanent with extra words"
            )
    stale = [route for route in entries if route not in report.unreadable]
    assert not stale, f"these routes read cleanly now, so delete them from the ratchet: {stale}"


def test_every_unresolved_route_is_named_with_its_reason() -> None:
    report = _audit()
    known = {entry["route"] for entry in _ratchet().get("unresolved", [])}  # type: ignore[union-attr]
    unnamed = sorted(set(report.unresolved) - known)
    assert not unnamed, (
        "these routes' return paths could not be read, so their models were never checked. Name "
        "each one in response_model_key_ratchet.json with the reason, or make the return path "
        f"readable: {unnamed}"
    )
    for entry in _ratchet().get("unresolved", []):  # type: ignore[union-attr]
        assert str(entry.get("reason", "")).strip(), (
            f"ratchet entry for {entry.get('route')} has no reason; a name without a reason is a "
            "route nobody will ever come back to"
        )


def test_a_ratcheted_route_that_became_readable_is_removed_from_the_ratchet() -> None:
    report = _audit()
    resolved = set(report.resolved)
    stale = [
        entry["route"]
        for entry in _ratchet().get("unresolved", [])  # type: ignore[union-attr]
        if entry["route"] in resolved
    ]
    assert not stale, f"these routes now read cleanly, so delete them from the ratchet: {stale}"


def test_every_key_preserving_callee_still_exists_and_says_why() -> None:
    """The one hand-written judgement in the audit, kept honest.

    `KEY_PRESERVING_CALLEES` names the functions the walk trusts to return their argument's shape
    unchanged. Each entry is a claim about one function, so each needs a reason and the function has
    to still be there: a rename would otherwise leave the audit resolving through a name that no
    longer exists, which reads as clean and means nothing.
    """
    from pharmaos_api.response_key_audit import _PACKAGE, KEY_PRESERVING_CALLEES

    assert KEY_PRESERVING_CALLEES, "the registry is empty - either it is unused or it was wiped"
    sources = "\n".join(
        path.read_text(encoding="utf-8") for path in _PACKAGE.rglob("*.py") if path.is_file()
    )
    for name, reason in KEY_PRESERVING_CALLEES.items():
        assert reason.strip(), f"{name} is trusted to keep keys with no reason recorded"
        assert f"def {name}(" in sources, (
            f"{name} is in KEY_PRESERVING_CALLEES and no function of that name exists in the "
            "package: delete the entry or correct the name"
        )
