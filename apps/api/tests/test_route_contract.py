"""The URL surface is one versioned namespace with no two routes on one address.

The API is consumed by three clients that are deployed separately from it: the web
dashboard, the Electron shell and the mobile app. They reach it through paths like
`/api/v1/pos/sales`, and two things about those paths have to hold for the client to
be able to build them at all:

  * every route lives under `/api/v1`. A route added at `/dashboard` is reachable by
    nobody who builds paths from the version constant, and the mobile router - which
    subclasses APIRouter rather than instantiating it - is exactly where that mistake
    was available;
  * no two routes answer the same method on the same path. When they do, FastAPI
    keeps both and the FIRST one wins for every request, so the second is dead code
    that reads as live and a fix made in it changes nothing.

Neither is checked anywhere else: a duplicate path is a successful import and a
green test run.

Mutation: adding a `@router.post('/sales')` a second time to routers/pos.py fails
with the method and path; giving a router `prefix='/api/v2'` (or a path without the
prefix) fails naming the module and the route.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROUTERS = REPO / "apps/api/src/pharmaos_api/routers"
ROUTE_METHODS = {"get", "post", "put", "patch", "delete"}
API_PREFIX = "/api/v1"


def _modules() -> list[Path]:
    return sorted(path for path in ROUTERS.glob("*.py") if path.name != "__init__.py")


def _prefix(tree: ast.Module) -> str:
    """The router's prefix, whether it is an APIRouter or a subclass of one."""
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id.endswith("Router")
        ):
            for keyword in node.keywords:
                if keyword.arg == "prefix":
                    return ast.literal_eval(keyword.value)
    return ""


def _routes(tree: ast.Module) -> list[tuple[str, str, str]]:
    """(full path, METHOD, function name) for every route in the module."""
    prefix = _prefix(tree)
    out: list[tuple[str, str, str]] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr in ROUTE_METHODS
            ):
                continue
            path = ast.literal_eval(decorator.args[0]) if decorator.args else ""
            out.append((prefix + path, decorator.func.attr.upper(), node.name))
    return out


def _all_routes() -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for full, method, function in _routes(tree):
            rows.append((full, method, path.name, function))
    return rows


def test_the_scan_found_the_url_surface() -> None:
    rows = _all_routes()
    assert len(rows) > 250, f"only {len(rows)} routes found"
    # Every method is represented: a reader that only understood `get` would still
    # pass the two assertions below on a fraction of the surface.
    assert {method for _, method, _, _ in rows} >= {"GET", "POST", "PUT", "PATCH", "DELETE"}


def test_every_route_is_under_the_version_prefix() -> None:
    offenders = [
        f"{module}: {method} {path} ({function})"
        for path, method, module, function in _all_routes()
        if not path.startswith(API_PREFIX)
    ]
    assert not offenders, "routes outside " + API_PREFIX + ": " + "; ".join(offenders)


def test_no_two_routes_share_a_method_and_path() -> None:
    rows = _all_routes()
    counts = Counter((path, method) for path, method, _, _ in rows)
    duplicated = sorted(address for address, count in counts.items() if count > 1)
    named = [
        f"{method} {path} -> "
        + ", ".join(
            f"{module}:{function}" for p, m, module, function in rows if (p, m) == (path, method)
        )
        for path, method in duplicated
    ]
    assert not duplicated, "the same address answers twice: " + "; ".join(named)
