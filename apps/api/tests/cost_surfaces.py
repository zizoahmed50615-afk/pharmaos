"""Every operation whose DECLARED response carries a cost-shaped field, at any depth.

The walk is recursive on purpose. A top-level-only walk reported one route on this tree and
called it clean; the real answer was nineteen, because the cost fields sit inside list items
(`data[].price_check.cost_per_sale_unit`), inside maps of buckets
(`data.buckets.expired.batches[].purchase_price`) and inside union members. The same blindness
has appeared three times tonight in three different instruments, and every time it agreed with
itself and went green.

The schema is the app's own OpenAPI, which is also what the screens are built against, so the
guard and the client read one definition rather than two.
"""

from __future__ import annotations

import re
from typing import Any

#: What counts as money on a response. Named here, once.
#:
#: THE PATTERN IS APPLIED TO A DECLARED TYPE, NOT TO A NAME ALONE (20261222120000). A field the
#: API declares as a boolean is not a cost surface however it is spelled - `refuse_sales_below_cost`
#: is a policy switch whose name matches because the policy is about cost, and it carries no figure
#: for anyone to hide. The exclusion is written as a rule rather than as an exception in the
#: registry, because an exception is a hole: a future numeric `cost` field could be registered
#: behind the same sentence. Everything that is not unambiguously boolean - a number, a string, a
#: mixed union, a shape this walk does not recognise - stays a surface.
COST_FIELD = re.compile(
    r"(^|_)(unit_cost|cost_per_sale_unit|cost_per_unit|purchase_price|avg_cost|"
    r"last_purchase_price|margin_percent|margin|cost)(_|$)"
)


def _walk_schema(
    node: Any, path: str, components: dict[str, Any], seen: frozenset[str]
) -> list[str]:
    if not isinstance(node, dict):
        return []
    ref = node.get("$ref")
    if isinstance(ref, str):
        name = ref.rsplit("/", 1)[-1]
        if name in seen:
            return []
        return _walk_schema(components.get(name, {}), path, components, seen | {name})
    found: list[str] = []
    for key in ("allOf", "anyOf", "oneOf"):
        for member in node.get(key) or []:
            found += _walk_schema(member, path, components, seen)
    for name, sub in (node.get("properties") or {}).items():
        child = f"{path}.{name}" if path else name
        # A NAME IS NOT A NUMBER. `refuse_sales_below_cost` is a boolean policy switch whose name
        # matches the pattern because the policy is about cost; it carries no figure, and no
        # caller can be shown it "by mistake" - there is nothing to hide. A boolean is excluded
        # here rather than excused in the registry, because an excuse is a hole: any future cost
        # field could be registered behind the same sentence. The test is on the DECLARED type, so
        # a numeric field named the same way is still a surface - which is exactly the case the
        # pattern exists for.
        if COST_FIELD.search(name) and not _is_boolean(sub, components, frozenset()):
            found.append(child)
        found += _walk_schema(sub, child, components, seen)
    if node.get("items"):
        found += _walk_schema(node["items"], f"{path}[]", components, seen)
    return found


def _is_boolean(node: Any, components: dict[str, Any], seen: frozenset[str]) -> bool:
    """True only for a property the API declares as a bare boolean.

    Resolves $refs and the anyOf/oneOf unions this tree uses for nullable fields. Anything that is
    not unambiguously a boolean - a string, a number, a mixed union, a shape this function does not
    recognise - is NOT a boolean, so it stays a cost surface. Fail towards reporting.
    """
    if not isinstance(node, dict):
        return False
    ref = node.get("$ref")
    if isinstance(ref, str):
        name = ref.rsplit("/", 1)[-1]
        if name in seen:
            return False
        return _is_boolean(components.get(name, {}), components, seen | {name})
    members = [m for key in ("allOf", "anyOf", "oneOf") for m in (node.get(key) or [])]
    if members:
        resolved = [_resolve_type(member, components, seen) for member in members]
        # null is a property of the value being absent, not of what it is when present: a
        # nullable boolean is still a switch, and a nullable number is still a figure.
        kinds = [kind for kind in resolved if kind != "null"]
        return bool(kinds) and all(kind == "boolean" for kind in kinds)
    return node.get("type") == "boolean"


def _resolve_type(node: Any, components: dict[str, Any], seen: frozenset[str]) -> str | None:
    if not isinstance(node, dict):
        return None
    ref = node.get("$ref")
    if isinstance(ref, str):
        name = ref.rsplit("/", 1)[-1]
        if name in seen:
            return None
        return _resolve_type(components.get(name, {}), components, seen | {name})
    return node.get("type")


def walk_cost_surfaces(schema: dict[str, Any]) -> dict[str, list[str]]:
    """operation -> the JSON paths in its 2xx response that name money."""
    components = (schema.get("components") or {}).get("schemas") or {}
    out: dict[str, list[str]] = {}
    for route, operations in (schema.get("paths") or {}).items():
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            paths: list[str] = []
            for code, response in (operation.get("responses") or {}).items():
                if not str(code).startswith("2"):
                    continue
                for media in (response.get("content") or {}).values():
                    paths += _walk_schema(media.get("schema") or {}, "", components, frozenset())
            if paths:
                out[f"{method.upper()} {route}"] = sorted(set(paths))
    return out
