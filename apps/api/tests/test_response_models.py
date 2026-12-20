"""Every route declares the shape it answers with, and the gap can only shrink.

The defect this guards against is the one `harness_contract.py` was written for, one
layer out: `/api/v1/pos/search` returned a plain dict, so nothing described the
response, the render harness invented four fields the API never sent, and the row
could not draw a price for a week while every gate was green. Declaring the model on
that one route fixed that one route. 280 of 283 operations still answered with a dict
typed `dict[str, object]`, so the same defect was still available everywhere else.

Three rules, and each one is a test below:

  * an operation that does not declare a model must be on the baseline, so a NEW
    route cannot land untyped;
  * a baseline entry that now declares a model, or that no longer exists, is a
    failure, so converting a route means deleting its line and the list only shrinks;
  * every declared model reaches the exported contract, so a declared shape is a
    shape something can be held to.

Run: cd apps/api && .venv/bin/python -m pytest tests/test_response_models.py -q
"""

from __future__ import annotations

import json

from fastapi import FastAPI

from pharmaos_api.harness_contract import (
    FILE_RESPONSE_OPERATIONS,
    Operation,
    baseline_path,
    build_contract,
    documents_a_file_body,
    fields_of,
    iter_operations,
)
from pharmaos_api.main import app


def _baseline_entries() -> list[str]:
    return list(json.loads(baseline_path().read_text(encoding="utf-8"))["untyped"])


def _operations() -> list[Operation]:
    return iter_operations(app)


def test_the_enumeration_sees_the_whole_surface() -> None:
    """A walk that sees five routes would make every other test here pass for nothing.

    FastAPI wraps an included router, so `app.routes` is not the surface. This is the
    false-zero guard for the three tests below.
    """
    operations = _operations()
    assert len(operations) > 250, (
        f"only {len(operations)} operations were enumerated; the walk is missing the "
        "included routers and the tests below would pass without checking anything"
    )
    paths = {operation.path for operation in operations}
    assert "/api/v1/pos/sale" in paths


def test_every_operation_declares_a_response_model() -> None:
    """An untyped operation must be a known debt, named on the baseline.

    A file route is not debt: it answers with bytes, so it cannot declare a JSON model,
    and it is named one by one in FILE_RESPONSE_OPERATIONS with its reason -
    `test_a_file_response_is_named_one_by_one` below is the guard for that set, and it
    fails a named route that declares a shape, a named route that answers JSON again,
    and an unnamed route that answers a file. So the two sets together are the surface,
    and neither can absorb the other's failures: a JSON route cannot be excused by the
    file list, and a file route cannot be parked on the untyped ratchet.
    """
    allowed = set(_baseline_entries()) | set(FILE_RESPONSE_OPERATIONS)
    undeclared = [operation.key for operation in _operations() if not operation.declares_a_shape]
    new = sorted(key for key in undeclared if key not in allowed)
    assert not new, (
        "these operations answer with an undeclared shape:\n  "
        + "\n  ".join(new)
        + "\n\nDeclare a response model on the route (see routers/pos.py, SaleOut). A "
        "route that returns `success_envelope({...})` typed `dict[str, object]` has no "
        "contract, so a screen that needs a field nothing sends fails silently. If the "
        "route genuinely cannot declare one yet, add its line to "
        f"{baseline_path().name} - and delete the line when you convert it."
    )


def test_a_file_response_is_named_one_by_one() -> None:
    """A route that answers with bytes is an exception, and an exception is a decision.

    Both directions, because either one alone rots: an operation whose response class
    answers a non-JSON media type must be named here (a new download cannot land
    silently), and every entry must really be one (a route that starts answering JSON
    cannot keep the exemption).
    """
    by_key = {operation.key: operation for operation in _operations()}
    baseline = set(_baseline_entries())
    file_routes = {key for key, operation in by_key.items() if documents_a_file_body(operation)}
    assert file_routes == set(FILE_RESPONSE_OPERATIONS), (
        "these operations answer with a non-JSON body but are not named in "
        f"FILE_RESPONSE_OPERATIONS: {sorted(file_routes - set(FILE_RESPONSE_OPERATIONS))}; "
        "these are named but answer JSON now: "
        f"{sorted(set(FILE_RESPONSE_OPERATIONS) - file_routes)}"
    )
    for key, reason in FILE_RESPONSE_OPERATIONS.items():
        assert reason.strip(), f"{key}: the exception carries no reason"
        assert not by_key[
            key
        ].declares_a_shape, (
            f"{key}: declares a response model, so it does not need the file exemption"
        )
        assert key not in baseline, f"{key}: a file response is not a debt to pay off"


def test_a_file_route_does_not_publish_a_json_schema() -> None:
    """The schema has to say what the body is, or every generated client is wrong.

    `GET /api/v1/stocktake/sessions/{session_id}/export.csv` published
    application/json for a text/csv body until its `response_class` was named. This is
    the assertion that keeps that from coming back: a named file route must document a
    non-JSON content type, and must not document application/json at all.
    """
    document = app.openapi()
    for key in FILE_RESPONSE_OPERATIONS:
        method, path = key.split(" ", 1)
        responses = document["paths"][path][method.lower()]["responses"]
        content = responses["200"].get("content") or {}
        assert content, f"{key}: the schema documents no body at all"
        assert (
            "application/json" not in content
        ), f"{key}: the schema claims application/json for a route that answers with a file"


def test_the_baseline_has_no_stale_entries() -> None:
    """A converted route must lose its line, and a deleted route must not keep one."""
    baseline = set(_baseline_entries())
    operations = {operation.key: operation for operation in _operations()}
    converted = sorted(
        key for key in baseline & operations.keys() if operations[key].declares_a_shape
    )
    vanished = sorted(key for key in baseline if key not in operations)
    assert not converted, (
        "these operations declare a response model now, so their baseline lines are "
        "stale. Delete them:\n  " + "\n  ".join(converted)
    )
    assert (
        not vanished
    ), "these baseline lines name operations that no longer exist. Delete them:\n  " + "\n  ".join(
        vanished
    )


def test_the_baseline_is_sorted_and_unique() -> None:
    """A sorted list keeps a conversion diff to one deleted line per route."""
    entries = _baseline_entries()
    assert entries == sorted(entries), "the baseline must be sorted"
    assert len(entries) == len(set(entries)), "the baseline must not repeat a route"


def test_every_declared_shape_reaches_the_contract() -> None:
    """A model that never reaches the artifact is a model nothing is held to."""
    contract = build_contract(app)
    covered = set(contract["routes"])
    covered |= {key.split(" ", 1)[1] for key in contract["not_held_to_a_fixture"]}
    declared = {operation.path for operation in _operations() if operation.declares_a_shape}
    missing = sorted(declared - covered)
    assert not missing, (
        "these routes declare a response model but do not reach the exported contract:\n  "
        + "\n  ".join(missing)
    )
    for path, entry in contract["routes"].items():
        for state, declared in fields_of(entry).items():
            assert declared, f"{path} ({state or 'row'}): the contract entry declares no fields"


def test_a_bare_container_model_counts_as_no_model() -> None:
    """`response_model=dict[str, object]` describes nothing, so it is not a declaration.

    This is the rule that keeps the baseline honest: the health route carries exactly
    that annotation and it is on the baseline, not counted as typed.
    """
    bare = Operation(method="GET", path="/x", name="x", response_model=dict[str, object])
    untyped = Operation(method="GET", path="/y", name="y", response_model=None)
    assert not bare.declares_a_shape
    assert not untyped.declares_a_shape


def test_a_new_untyped_route_is_refused() -> None:
    """The rule bites on a fresh app, not only on the one that happens to be imported.

    Two routes on a throwaway app: one declares a model, one does not. The gate's
    comparison is the one under test, so this proves the check refuses an untyped
    route without depending on the baseline.
    """
    from pydantic import BaseModel

    class Row(BaseModel):
        value: str

    probe = FastAPI()

    @probe.get("/typed", response_model=Row)
    async def typed() -> Row:
        return Row(value="x")

    @probe.get("/untyped")
    async def untyped() -> dict[str, object]:
        return {"value": "x"}

    undeclared = [op.key for op in iter_operations(probe) if not op.declares_a_shape]
    assert undeclared == ["GET /untyped"]


def test_a_purchase_order_always_carries_its_settlement_block() -> None:
    """The create response used to omit the block every other order response had.

    `POST /purchases/orders` returned the order without `settlement` because it never
    called `attach_settlement`, so a client had to handle a missing key on one endpoint
    and not on the others. The route was fixed; this is the assertion that it cannot go
    back, because a field with a default would silently reappear as absent.
    """
    from pharmaos_api.routers.purchases import PurchaseOrderData, PurchaseOrderRowData

    for model in (PurchaseOrderRowData, PurchaseOrderData):
        field = model.model_fields["settlement"]
        assert field.is_required(), (
            f"{model.__name__}.settlement must not have a default: an order response "
            "without the settlement block is the defect this holds shut"
        )


def test_a_route_that_returns_a_response_declares_no_model() -> None:
    """A model on a Response-returning route is documentation that enforces nothing.

    FastAPI does not run response-model serialization on a handler that returns a Response
    instance: the value goes out as-is, so a `response_model` there appears in the contract
    export as a shape that nothing checks. Eight device-pairing routes and health/ready were
    exactly that until they were converted to inject the response and set their headers on it,
    and pairing payloads are the worst place in the product to have a filter that is not
    filtering.

    The rule this holds: such a route may declare `response_model=None` (a file body) and
    nothing else. The alternative - a model that lies about being enforced - is worse than
    no model, because a client author reads the export and believes it.
    """
    from pharmaos_api.harness_contract import handlers_that_build_a_response

    builders = handlers_that_build_a_response()
    assert builders, "the AST walk found no Response builders at all - the check is broken"

    offenders = [
        operation.key
        for operation in iter_operations(app)
        if operation.endpoint is not None
        and operation.endpoint.__name__ in builders
        and operation.declares_a_shape
    ]
    assert offenders == [], (
        "these routes return a Response and declare a model that FastAPI will not enforce: "
        f"{offenders}. Inject the response and set the header on it, then return the payload."
    )
