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
        if COST_FIELD.search(name):
            found.append(child)
        found += _walk_schema(sub, child, components, seen)
    if node.get("items"):
        found += _walk_schema(node["items"], f"{path}[]", components, seen)
    return found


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
