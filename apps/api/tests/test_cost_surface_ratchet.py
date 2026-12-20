"""Every route that answers a cost-shaped field is registered, and each one names its proof.

The walk (tests/cost_surfaces.py) finds the surfaces; this file makes the set a ratchet, the
same shape as the response-model and raw-value ratchets: a route that declares a cost is in the
registry or the suite is red, and an entry whose route is gone is stale and also red. Registering
is not a formality - every entry has to say what proves it hides the number from a caller without
the financial permission, and an entry that says nothing fails.

The failure names the operation AND the JSON path, because the person adding a field needs to
know which field on which route, not that "the guard failed".
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.cost_surfaces import walk_cost_surfaces

from pharmaos_api.main import app

REGISTRY = Path(__file__).resolve().parent / "cost_surface_ratchet.json"


def _registered() -> dict[str, dict[str, object]]:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))["operations"]


def test_a_new_cost_surface_cannot_appear_unregistered() -> None:
    walked = walk_cost_surfaces(app.openapi())
    registered = _registered()
    new = {op: paths for op, paths in walked.items() if op not in registered}
    assert not new, (
        "these operations answer a cost-shaped field and are not in cost_surface_ratchet.json. "
        "A caller without the financial permission must not receive the number: blank it with "
        "services/financial_redaction, prove it with a test that reads the response, then "
        "regenerate the registry with scripts/export-cost-surfaces.py and name the proof:\n"
        + "\n".join(f"  {op}: {', '.join(paths)}" for op, paths in sorted(new.items()))
    )


def test_the_registry_has_no_stale_entries() -> None:
    walked = walk_cost_surfaces(app.openapi())
    gone = sorted(op for op in _registered() if op not in walked)
    assert not gone, (
        "cost_surface_ratchet.json names operations that no longer answer a cost-shaped field - "
        "regenerate it rather than leaving the registry larger than the tree:\n  "
        + "\n  ".join(gone)
    )


def test_each_registered_route_still_answers_the_paths_it_registered() -> None:
    walked = walk_cost_surfaces(app.openapi())
    problems: list[str] = []
    for operation, entry in _registered().items():
        if operation not in walked:
            continue
        before = set(entry["paths"])  # type: ignore[arg-type]
        now = set(walked[operation])
        for path in sorted(now - before):
            problems.append(f"{operation}: {path} is answered and not registered")
        for path in sorted(before - now):
            problems.append(f"{operation}: {path} is registered and no longer answered")
    assert not problems, "a registered cost surface moved:\n  " + "\n  ".join(problems)


def test_every_registered_surface_names_what_proves_it() -> None:
    unproved = sorted(
        op for op, entry in _registered().items() if entry.get("proved_by") in (None, "", "UNPROBED")
    )
    assert not unproved, (
        "these cost surfaces have no proof that the number is hidden from a caller without the "
        "financial permission - probe them, or record why they cannot be probed:\n  "
        + "\n  ".join(unproved)
    )


def _resolve(schema: dict, node: object, seen: int = 0) -> object:
    """Follow a $ref to its definition. Bounded, because a schema may reference itself."""
    while isinstance(node, dict) and "$ref" in node and seen < 20:
        node = schema["components"]["schemas"][node["$ref"].split("/")[-1]]
        seen += 1
    return node


def _field_node(schema: dict, model: dict, dotted: str) -> object:
    """Walk a registry path ("data.items[].unit_cost") through the response schema."""
    node: object = model
    for raw in dotted.split("."):
        name = raw.replace("[]", "")
        node = _resolve(schema, node)
        if not isinstance(node, dict):
            return None
        node = node.get("properties", {}).get(name)
        if node is None:
            return None
        node = _resolve(schema, node)
        # "items[]" names the ELEMENT of an array, not the array: the field lives one level down.
        if raw.endswith("[]") and isinstance(node, dict) and "items" in node:
            node = _resolve(schema, node["items"])
    return _resolve(schema, node)


def _is_nullable(node: object) -> bool:
    if not isinstance(node, dict):
        return False
    if node.get("type") == "null":
        return True
    return any(part.get("type") == "null" for part in node.get("anyOf", []) if isinstance(part, dict))


def _handler_source(operation_id: str) -> str | None:
    """The decorated source of the handler behind an operationId.

    FastAPI in this version keeps included routers as opaque `_IncludedRouter` objects, so the
    route's own attributes are not reachable from `app.routes`. The handler function is: it lives
    in one of the routers modules under its own name, which is exactly what operationId carries.
    """
    import importlib
    import inspect
    import pkgutil

    import pharmaos_api.routers as routers_pkg

    # operationId is generated as "<function name>_<path>_<method>", so the function is the
    # LONGEST module-level name the id starts with.
    best: tuple[int, object] | None = None
    for info in pkgutil.iter_modules(routers_pkg.__path__):
        module = importlib.import_module(f"{routers_pkg.__name__}.{info.name}")
        for name in dir(module):
            if not operation_id.startswith(name) or len(name) < 4:
                continue
            handler = getattr(module, name)
            if callable(handler) and (best is None or len(name) > best[0]):
                best = (len(name), handler)
    if best is None:
        return None
    try:
        return inspect.getsource(best[1])
    except (OSError, TypeError):
        return None


def test_a_money_field_cannot_be_nulled_back_into_the_response() -> None:
    """The ratchet above finds DECLARED fields. This one finds a declared field that says "no value"
    where the service meant "not for you".

    THE DEFECT THIS EXISTS FOR, found on 2026-12-20: inventory_service.oversell_variance_lines
    builds its items without unit_cost when the caller may not see it, and OversellLineData
    declared `unit_cost: str | None = None`, so FastAPI filled the key back in as null. No number
    leaked - the route has always passed include_money from can_see_financial, and every ref in the
    old repository that has the route passes it - but the caller received `unit_cost: null`, which
    reads as "unknown" rather than "not for you". The walk in cost_surfaces.py cannot see that: it
    reads names off the schema, not values off a response.

    So a registered money field must be one of two shapes: never nullable (it always carries a
    number), or nullable on a route that sets response_model_exclude_none (an unbuilt field is
    omitted instead of nulled).
    """
    schema = app.openapi()
    offenders: list[str] = []
    for op, entry in _registered().items():
        method, path = op.split(" ", 1)
        operation = schema["paths"].get(path, {}).get(method.lower())
        if operation is None:
            continue
        body = (
            (operation.get("responses", {}).get("200", {}).get("content") or {})
            .get("application/json", {})
            .get("schema")
        )
        if body is None:
            continue
        source = _handler_source(str(operation.get("operationId", ""))) or ""
        # ONLY THE ROUTES THAT DECIDE MONEY BY PERMISSION. On those, a null means "not for you"
        # dressed as "no value", and there is no legitimate null to protect. Elsewhere - a batch
        # whose purchase price was never recorded - null is a real fact about the row, and a rule
        # that forced it away would be lying in the other direction.
        if "can_see_financial" not in source:
            continue
        excludes_none = "response_model_exclude_none=True" in source
        for dotted in entry.get("paths", []):
            node = _field_node(schema, body, str(dotted))
            if node is None or not _is_nullable(node):
                continue
            if not excludes_none:
                offenders.append(f"{op}: {dotted}")
    assert not offenders, (
        "these money fields can arrive as null - the service said 'not for you' and the schema says "
        "'no value'. Either give the field a non-optional type, or set response_model_exclude_none "
        "on the route so the key is omitted:\n  " + "\n  ".join(offenders)
    )
