"""
A ROUTE'S RESPONSE MODEL MUST DECLARE EVERY KEY THE SERVICE HANDS IT.

THE DEFECT THIS WAS WRITTEN FROM, 2026-12-25, twice in one day. `till_day_report` computed a
`supplier_payments` block and `TillDayReportData` - the model the route answers with - did not
declare it, so FastAPI dropped it on the way out and the counter's card could never print a
supplier line. Four hours later the same shape appeared again: a `signing_kid` added to the
licence state and to `public_view`, and a `LicenseStatusData` that did not declare it.

WHY THE EXISTING CONTRACT GATE CANNOT SEE THIS, and it is the whole reason this test exists
rather than a line added to that one: `check-api-contract.mjs` and the API's own staleness test
both build the contract from `app.openapi()`, which is derived FROM the response models. A
contract built from the models can never disagree with the models. FastAPI filtering an
undeclared key is silent by design, so nothing in the response tells you it happened. The only
place the two can be compared is the boundary: the keys the service returns against the fields
the model declares.

WHAT THIS CHECKS. For every route in the app that declares a `response_model` and answers with a
dict the source can resolve statically - a dict literal, or a call to a service function whose
own `return` is a dict literal - every key of that dict must be a field of the model (or of one
member of a union).

WHAT IT DOES NOT CHECK, stated so a green is not read as more than it is: keys a service adds
through `**spread` or builds in a comprehension, routes whose dict is assembled by a helper the
source cannot follow, and routes that return a pydantic model directly rather than a dict. Each
of those is counted and printed, never silently passed.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import textwrap
import types
import typing
from pathlib import Path

import pytest

ROUTERS = Path(__file__).resolve().parents[1] / "src" / "pharmaos_api" / "routers"


def _dict_keys(node: ast.AST) -> set[str] | None:
    """The literal keys of a dict display, or None when it is not one."""
    if not isinstance(node, ast.Dict):
        return None
    keys: set[str] = set()
    for key in node.keys:
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            keys.add(key.value)
        else:
            return None  # a spread or a computed key: not statically known
    return keys


def _returns(tree: ast.AST) -> list[ast.Return]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Return)]


def _module_source(module: types.ModuleType) -> ast.AST:
    return ast.parse(textwrap.dedent(inspect.getsource(module)))


def _function_source(fn: typing.Any) -> ast.AST | None:
    try:
        return ast.parse(textwrap.dedent(inspect.getsource(fn)))
    except (OSError, TypeError):
        return None


def _called_function(node: ast.AST, module: types.ModuleType) -> typing.Any:
    """Resolve `service.fn(...)` / `await service.fn(...)` to the function object, or None."""
    if isinstance(node, ast.Await):
        node = node.value
    if not isinstance(node, ast.Call):
        return None
    target = node.func
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
        holder = getattr(module, target.value.id, None)
        if holder is None:
            # `from ... import cashier_service` inside the function body is common; the router
            # module has it at module level too, so this is only a fallback.
            return None
        return getattr(holder, target.attr, None)
    if isinstance(target, ast.Name):
        return getattr(module, target.id, None)
    return None


def _envelope_argument(node: ast.AST) -> ast.AST:
    """The ANSWER inside an envelope, whether the envelope is a call or a dict written by hand.

    `success_envelope(x)` answers with x. A hand-written `{"success": True, "data": x}` is the same
    envelope in a different spelling, and this function used to know only the call - so for those
    routes the comparison ran against the ENVELOPE's keys while `_declared_fields` had already
    descended to the inner model, and every one of them reported "answers with ['data', 'success']
    that its response model does not declare". Measured 30 Dec 2026 on inventory.trace_batch: the
    route answers {"success": True, "data": result} and BatchTraceOut (routers/inventory.py:532)
    declares both keys, so nothing was dropped - the report was the check's. Its own docstring names
    this exact failure ("that is how the first version reported a route as an offender simply
    because its `data` was nullable"); the fix there was the descent, and the same rule is owed
    here.
    """
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "success_envelope"
    ):
        if node.args:
            return node.args[0]
        for kw in node.keywords:
            if kw.arg == "data":
                return kw.value
        return node
    if isinstance(node, ast.Dict):
        keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
        if set(keys) == {"success", "data"}:
            for key, value in zip(node.keys, node.values, strict=False):
                if isinstance(key, ast.Constant) and key.value == "data":
                    return value
    return node


def _keys_for_return(node: ast.AST, module: types.ModuleType) -> set[str] | None:
    """The keys the route's answer carries, when the source says so statically."""
    node = _envelope_argument(node)
    literal = _dict_keys(node)
    if literal is not None:
        return literal
    fn = _called_function(node, module)
    if fn is None:
        return None
    source = _function_source(fn)
    if source is None:
        return None
    keys: set[str] = set()
    found = False
    for ret in _returns(source):
        if ret.value is None:
            continue
        candidate = _dict_keys(_envelope_argument(ret.value))
        if candidate is None:
            return None
        keys |= candidate
        found = True
    return keys if found else None


def _model_fields(model: typing.Any) -> set[str] | None:
    fields = getattr(model, "model_fields", None)
    if isinstance(fields, dict):
        return set(fields)
    return None


def _declared_fields(annotation: typing.Any) -> set[str] | None:
    """Fields of the model that describes the ANSWER, descending through the envelope.

    Nearly every route answers with `success_envelope(data)` and declares an envelope model whose
    `data` field carries the real shape. Comparing the dict's keys against the envelope's own fields
    would report `success` and `data` as the only declared names and call every route an offender -
    which is exactly what the first run of this test did: 193 of 183. The envelope is one level up
    from the thing being compared, so the comparison descends to `data`.
    """
    fields = _model_fields(annotation)
    if fields is not None and "data" in fields and len(fields) <= 3:
        inner_annotation = annotation.model_fields["data"].annotation
        # `data: dict[str, object]` accepts anything, so it cannot drop anything: those routes are a
        # different class from the one that bit, and reporting them would bury the real ones under
        # a hundred lines of "a dict model passes a dict through". They are counted as not compared.
        if inner_annotation in (dict, object) or typing.get_origin(inner_annotation) is dict:
            return None
        # A descent that cannot resolve its member (a union with None, a model this file cannot
        # import) returns None - "not compared" - and must NOT fall through to the envelope's own
        # fields, which is how the first version reported a route as an offender simply because its
        # `data` was nullable.
        return _declared_fields(inner_annotation)
    if fields is not None:
        return fields
    members = typing.get_args(annotation)
    if members:
        collected: set[str] = set()
        for member in members:
            member_fields = _model_fields(member)
            if member_fields is None:
                return None
            collected |= member_fields
        return collected
    return None


def _accepts_any_dict(annotation: typing.Any) -> bool:
    """True when the model's `data` is a bare dict, so nothing can be dropped by construction.

    These are not a coverage gap and must not be counted as one: a model that says `data: dict[str,
    object]` passes whatever the service built straight through. They are a different class of route
    from the one that bit, and lumping them into "could not read" overstates the gap by most of it.
    """
    fields = _model_fields(annotation)
    if fields is None or "data" not in fields or len(fields) > 3:
        return False
    inner = annotation.model_fields["data"].annotation
    if inner in (dict, object) or typing.get_origin(inner) is dict:
        return True
    members = typing.get_args(inner)
    return bool(members) and all(_accepts_any_dict(member) for member in members)


def _routes() -> typing.Iterator[tuple[str, typing.Any, ast.AsyncFunctionDef, ast.Module]]:
    for path in sorted(ROUTERS.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = importlib.import_module(f"pharmaos_api.routers.{path.stem}")
        source = _module_source(module)
        for node in ast.walk(source):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call):
                    continue
                model_node = next(
                    (kw.value for kw in decorator.keywords if kw.arg == "response_model"), None
                )
                if model_node is None:
                    continue
                yield path.stem, module, node, model_node


def test_a_hand_written_envelope_is_read_as_an_envelope() -> None:
    """The shape that reported inventory.trace_batch for keys its model declares.

    `_declared_fields` descends through the envelope to the inner model, and `_envelope_argument`
    knew only the `success_envelope(x)` CALL form - so a route that writes {"success": True,
    "data": result} by hand was compared envelope-against-inner and both keys read as missing.
    That is a false report on a route with nothing wrong with it, and the fix must not cost the
    check the defect it exists for: a plain literal dict still yields its keys, so a service that
    answers with a key its model does not declare is still caught.
    """
    module = types.ModuleType("stub")

    def keys(body: str) -> set[str] | None:
        source = ast.parse(textwrap.dedent(body))
        handler = next(n for n in ast.walk(source) if isinstance(n, ast.AsyncFunctionDef))
        ret = next(n for n in ast.walk(handler) if isinstance(n, ast.Return) and n.value)
        return _keys_for_return(ret.value, module)

    # the envelope over a model, hand-written: the answer is the variable, which cannot be followed
    assert keys("""
        async def h():
            return {"success": True, "data": result}
    """) is None
    # the same envelope over a literal: the answer is the literal's keys
    assert keys("""
        async def h():
            return {"success": True, "data": {"a": 1}}
    """) == {"a"}
    # the call form is unchanged
    assert keys("""
        async def h():
            return success_envelope({"a": 1})
    """) == {"a"}
    # AND THE DEFECT IS STILL SEEN: no envelope, so the dict IS the answer
    assert keys("""
        async def h():
            return {"a": 1, "b": 2}
    """) == {"a", "b"}


def test_every_response_model_declares_the_keys_its_service_returns() -> None:
    checked: list[str] = []
    unchecked: list[str] = []
    passes_any_dict: list[str] = []
    offenders: list[str] = []

    for module_name, module, handler, model_node in _routes():
        try:
            model = eval(  # noqa: S307 - names resolved in the router module's own namespace
                compile(ast.Expression(model_node), "<response_model>", "eval"), vars(module)
            )
        except (
            Exception
        ):  # pragma: no cover - a name this test cannot resolve is reported, not passed
            unchecked.append(f"{module_name}.{handler.name} (response_model name not resolvable)")
            continue
        declared = _declared_fields(model)
        if declared is None:
            if _accepts_any_dict(model):
                passes_any_dict.append(f"{module_name}.{handler.name}")
            else:
                unchecked.append(f"{module_name}.{handler.name} (model is not a pydantic model)")
            continue
        returns = [r for r in _returns(handler) if r.value is not None]
        if not returns:
            unchecked.append(f"{module_name}.{handler.name} (no return statement)")
            continue
        route_checked = False
        for ret in returns:
            keys = _keys_for_return(ret.value, module)
            if keys is None:
                continue
            route_checked = True
            missing = keys - declared
            if missing:
                offenders.append(
                    f"{module_name}.{handler.name} answers with {sorted(missing)} that its"
                    " response model does not declare - FastAPI drops them silently"
                )
        if route_checked:
            checked.append(f"{module_name}.{handler.name}")
        else:
            unchecked.append(
                f"{module_name}.{handler.name} (answer built where the source cannot follow)"
            )

    print(
        f"response-model keys: {len(checked)} route(s) compared against the dict their service"
        " returns,"
        f" {len(unchecked)} not statically resolvable, {len(passes_any_dict)} taking any dict"
        f" (cannot drop a key), {len(offenders)} with a dropped key"
    )
    print(
        f"  {len(passes_any_dict)} route(s) declare data: dict, so they pass the service's dict"
        " untouched and cannot drop a key - not a gap"
    )
    for line in unchecked:
        print(f"  not compared: {line}")
    if offenders:
        pytest.fail("\n".join(offenders))
