"""A movement's retry key is read in one place, and every route that posts money or
stock goes through it.

`services/idempotency.py` says what the rule is: the key comes from the body field or
the `Idempotency-Key` header, the body wins, and `normalize_key` is the only
implementation of that rule. It also says what goes wrong without it - a credit note,
an exchange, a drawer movement, an expense, a debt collection and a parked cart each
did the work twice on a retry, because each route had its own idea of where the key
was.

There is no test that can see the shape of a route from the outside: a route that
reads `request.headers.get('idempotency-key')` itself and forwards the raw string
works perfectly until a client sends both, or sends an 8-character key with trailing
whitespace, and then the retry creates a second document. So this reads the routers
and holds three things:

  1. every `idempotency_key=` a route forwards to a service is the variable a helper
     returned, never a raw body or header value;
  2. every header read of the key happens inside a helper call;
  3. every request model that carries an `idempotency_key` field belongs to a route
     that calls a helper - a field nobody reads is a retry that silently doubles.

The counts are asserted, because a scan that found no routes would pass all three.

Mutation: replacing `idempotency_key=idem_key` with `idempotency_key=body.idempotency_key`
in routers/cashier.py fails (1) naming the function and the expression; deleting the
`normalize_key` call fails (1) and (3); adding an `idempotency_key` field to a new
request model with no helper call fails (3).
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROUTERS = REPO / "apps/api/src/pharmaos_api/routers"

HELPERS = {"normalize_key", "read_key"}
ROUTE_METHODS = {"get", "post", "put", "patch", "delete"}


def _modules() -> list[Path]:
    return sorted(path for path in ROUTERS.glob("*.py") if path.name != "__init__.py")


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _is_helper_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in HELPERS
    )


def _functions(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [
        node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def _routes(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Module-level functions carrying a route decorator."""
    out = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr in ROUTE_METHODS
            ):
                out.append(node)
                break
    return out


def _helper_variables(function: ast.AST) -> dict[str, str]:
    """Local names assigned from a helper: name -> helper."""
    bound: dict[str, str] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and _is_helper_call(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    bound[target.id] = node.value.func.attr  # type: ignore[union-attr]
    return bound


def _forwarded_keys(function: ast.AST) -> list[str]:
    forwarded = []
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "idempotency_key":
                    forwarded.append(ast.unparse(keyword.value))
    return forwarded


def _key_models(tree: ast.Module) -> list[str]:
    """Request models (pydantic BaseModel classes) that carry the key field."""
    out = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for statement in node.body:
            if (
                isinstance(statement, ast.AnnAssign)
                and isinstance(statement.target, ast.Name)
                and statement.target.id == "idempotency_key"
            ):
                out.append(node.name)
    return out


def test_the_scan_found_the_routes_it_is_guarding() -> None:
    routes = 0
    forwards = 0
    for path in _modules():
        for function in _routes(_parse(path)):
            routes += 1
            forwards += len(_forwarded_keys(function))
    assert routes > 200, f"only {routes} routes found across the routers"
    assert forwards >= 8, f"only {forwards} idempotency_key= forwards found"


def test_a_forwarded_key_is_the_helpers_answer() -> None:
    offenders: list[str] = []
    for path in _modules():
        for function in _functions(_parse(path)):
            forwarded = _forwarded_keys(function)
            if not forwarded:
                continue
            bound = _helper_variables(function)
            for expression in forwarded:
                if expression not in bound:
                    offenders.append(
                        f"{path.name}:{function.name} forwards idempotency_key={expression}, "
                        "which is not the value a helper returned"
                    )
    assert not offenders, "; ".join(offenders)


def test_the_header_is_read_only_inside_a_helper_call() -> None:
    offenders: list[str] = []
    for path in _modules():
        for function in _functions(_parse(path)):
            helper_calls = [node for node in ast.walk(function) if _is_helper_call(node)]
            inside = {id(child) for call in helper_calls for child in ast.walk(call)}
            for node in ast.walk(function):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get"
                ):
                    continue
                arguments = [ast.unparse(argument).lower() for argument in node.args]
                if not any("idempotency-key" in argument for argument in arguments):
                    continue
                if id(node) not in inside:
                    offenders.append(
                        f"{path.name}:{function.name} reads the idempotency header itself "
                        "instead of through services/idempotency.py"
                    )
    assert not offenders, "; ".join(offenders)


def test_a_model_that_carries_a_key_has_a_route_that_uses_it() -> None:
    offenders: list[str] = []
    models = 0
    for path in _modules():
        tree = _parse(path)
        for model in _key_models(tree):
            models += 1
            uses = [
                function
                for function in _functions(tree)
                if any(
                    isinstance(argument.annotation, ast.Name) and argument.annotation.id == model
                    for argument in function.args.args
                )
            ]
            if not uses:
                offenders.append(
                    f"{path.name}: {model} carries idempotency_key but no route takes it"
                )
                continue
            if not any(_helper_variables(function) for function in uses):
                offenders.append(
                    f"{path.name}: the route taking {model} never calls an idempotency helper"
                )
    assert models >= 8, f"only {models} request models with an idempotency_key field"
    assert not offenders, "; ".join(offenders)
