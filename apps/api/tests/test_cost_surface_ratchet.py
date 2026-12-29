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

from pharmaos_api.main import app
from tests.cost_surfaces import walk_cost_surfaces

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
        op
        for op, entry in _registered().items()
        if entry.get("proved_by") in (None, "", "UNPROBED")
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
    return any(
        part.get("type") == "null" for part in node.get("anyOf", []) if isinstance(part, dict)
    )


def _schema_with(**properties: object) -> dict:
    """A one-route OpenAPI document whose 2xx body has exactly these properties."""
    return {
        "paths": {
            "/x": {
                "get": {
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": dict(properties),
                                    }
                                }
                            }
                        }
                    }
                }
            }
        },
        "components": {"schemas": {}},
    }


def test_a_boolean_policy_named_after_cost_is_not_a_cost_surface() -> None:
    """A switch is not a figure, and the walk judges the declared TYPE, not the name.

    `refuse_sales_below_cost` matches the name pattern because the policy is about cost. It
    carries no number, so there is nothing to hide from a caller without the financial
    permission - and excusing it in the registry instead would be a hole any real cost field
    could later be registered behind.
    """
    walked = walk_cost_surfaces(_schema_with(refuse_sales_below_cost={"type": "boolean"}))
    assert walked == {}


def test_a_numeric_or_string_field_named_after_cost_is_still_a_surface() -> None:
    """The exclusion is the type, not the name: everything else keeps being reported."""
    for kind in ({"type": "number"}, {"type": "string"}, {}):
        walked = walk_cost_surfaces(_schema_with(unit_cost=kind))
        assert walked == {"GET /x": ["unit_cost"]}, kind


def test_a_nullable_number_is_still_a_surface_and_a_nullable_boolean_is_not() -> None:
    """The tree declares nullable fields as unions; a union of boolean+null is still a switch."""
    nullable_number = {"anyOf": [{"type": "number"}, {"type": "null"}]}
    nullable_boolean = {"anyOf": [{"type": "boolean"}, {"type": "null"}]}
    assert walk_cost_surfaces(_schema_with(cost=nullable_number)) == {"GET /x": ["cost"]}
    assert walk_cost_surfaces(_schema_with(cost=nullable_boolean)) == {}
