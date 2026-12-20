"""The harness fixtures are held to the API's declared shapes, from the API side.

The defect this guards against, because it is the reason the file exists: the POS
search row could not draw a price for a week and every gate was green. The route
returned a plain dict, so nothing described the response, and the render harness
stubbed `/api/v1/pos/search` with `price`, `scientific_name`, `on_hand` and
`branch_id` - four fields the API has never sent. The fixture was richer than the
API, the row rendered against invented data, and the missing price was invisible.

`apps/web/src/lib/fixture-contract.test.ts` is the other half: it fails when a
fixture and the exported contract disagree. This half fails when the exported
contract and the response models disagree, which is what happens the moment
somebody changes a model and does not re-run the exporter.

Run: cd apps/api && .venv/bin/python -m pytest tests/test_harness_contract.py -q
"""

from __future__ import annotations

from pharmaos_api.harness_contract import (
    ROUTES,
    build_contract,
    contract_path,
    fields_of,
    render,
)
from pharmaos_api.main import app


def test_the_exported_contract_is_not_stale() -> None:
    """A model change without a re-export is a red test, not a quiet disagreement."""
    expected = render(build_contract(app))
    actual = contract_path().read_text(encoding="utf-8")
    assert actual == expected, (
        "apps/web/harness/api-contract.json no longer matches the API's declared response "
        "shapes. Re-export it and update the harness fixtures and the web types together:\n"
        "  cd apps/api && .venv/bin/python scripts/export-harness-contract.py"
    )


def test_every_listed_route_declares_a_shape() -> None:
    """Every route the harness stubs is in the contract, with fields it can be held to.

    `build_contract` now describes every operation that declares a response model, so
    this test is the narrower assertion it started as: the routes the render harness
    actually stubs are among them, and none of them exported an empty property list.
    `tests/test_response_models.py` holds the rest of the surface to declaring one.
    """
    contract = build_contract(app)
    assert set(ROUTES) <= set(contract["routes"])
    for path, entry in contract["routes"].items():
        fields = fields_of(entry)
        if entry["kind"] == "map-of-records":
            # A map whose values are records of more than one kind: the fields are held per
            # state, so the assertion is that every state declares them and there is more
            # than one state - a "union" of one is a row wearing a disguise.
            assert len(fields) > 1, f"{path} declares a single variant"
        for state, declared in fields.items():
            assert declared, f"{path} ({state or 'row'}) exported an empty property list"


def test_pos_search_carries_the_fields_a_cashier_chooses_with() -> None:
    """price, strength and scientific_name are named here on purpose.

    Deleting one from the model narrows the row again - the exact defect this
    change fixes - so the removal has to break a test that says why.
    """
    properties = set(build_contract(app)["routes"]["/api/v1/pos/search"]["properties"])
    assert {"price", "strength", "scientific_name"} <= properties


def test_the_three_new_fields_are_declared_nullable() -> None:
    """The empty case is the one that fails silently, so it is declared, not assumed.

    A catalogue row with no strength on file must be able to say nothing. If the
    schema made strength non-nullable the API would either drop the row or invent a
    value, and the screen would show a strength nobody recorded.
    """
    item = app.openapi()["components"]["schemas"]["PosSearchItemOut"]["properties"]
    for field in ("price", "strength", "scientific_name"):
        variants = item[field].get("anyOf", [item[field]])
        assert {"type": "null"} in variants, f"{field} must be declared nullable"


def test_the_stock_route_is_held_to_a_field_list_per_state() -> None:
    """A map of records is held state by state, because the record says which state it is.

    One union of every field would call a correct `never_counted` record wrong for having
    no quantity - the absent key is the fix, so a guard that reads its absence as a missing
    field would undo it. The contract therefore carries the fields per state, taken from the
    schema's own discriminator, and a new state added to the union appears here as a variant
    a fixture must then cover.
    """
    entry = build_contract(app)["routes"]["/api/v1/pos/stock"]

    assert entry["kind"] == "map-of-records"
    assert sorted(entry["variants"]) == ["counted", "never_counted", "unsellable"]
    assert entry["variants"]["never_counted"] == ["state"]
    assert entry["variants"]["counted"] == ["counted_at", "quantity", "state"]
    assert entry["variants"]["unsellable"] == ["counted_at", "quantity", "state", "unusable"]
