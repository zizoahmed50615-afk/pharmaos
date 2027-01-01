"""The returns history can say what the pharmacy did with the money.

The owner's sentence asks "whether it was an exchange or a return only". The product wrote that
answer - `exchanges.return_id` and `new_invoice_id`, in the same transaction as the refund - and no
read path ever joined it, so an exchange and a plain refund looked identical in the history. These
cases pin the answer, and the filters that make the history a question a manager can ask.
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_exchange_w2 import _exchange, _exchange_body, _item_id
from tests.test_receivables_w2 import (  # noqa: F401  (fixtures + helpers)
    Env,
    _env,
    _post,
    _sale,
    actor,
    branch,
)

LIST = "/api/v1/returns"


async def _plain_return(
    client: httpx.AsyncClient, env: Env, invoice_id: str, item_id: uuid.UUID, qty: str = "1"
) -> dict:
    rep = await client.post(
        LIST,
        headers={"X-CSRF-Token": env.csrf},
        json={
            "original_invoice_id": invoice_id,
            "lines": [{"invoice_item_id": str(item_id), "quantity": qty, "condition": "sound"}],
            "refund_method": "cash",
            "idempotency_key": f"ret-{uuid.uuid4().hex[:10]}",
        },
    )
    assert rep.status_code == 200, rep.text
    return rep.json()["data"]


async def _history(
    client: httpx.AsyncClient,
    env: Env,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    **params: object,  # noqa: F811 - parameter shadows the pytest fixture Env (from tests.test_receivables_w2), branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    dict
):  # noqa: F811 - parameter shadows the pytest fixture Env (from tests.test_receivables_w2), branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    rep = await client.get(
        LIST, params={"branch_id": str(branch.id), **params}, headers={"X-CSRF-Token": env.csrf}
    )
    assert rep.status_code == 200, rep.text
    return rep.json()


@pytest.fixture
async def world(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> (
    dict
):  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
    """One plain return and one exchange, in the same branch, from two sales."""
    env = await _env(client, db_session, branch)

    first = (
        await _post(client, env, _sale(branch, env, [{"method": "cash", "amount": "60.00"}]))
    ).json()["data"]
    await db_session.commit()
    plain = await _plain_return(
        client, env, first["invoice_id"], await _item_id(db_session, first["invoice_id"])
    )

    second = (
        await _post(client, env, _sale(branch, env, [{"method": "cash", "amount": "60.00"}]))
    ).json()["data"]
    await db_session.commit()
    item = await _item_id(db_session, second["invoice_id"])
    rep = await _exchange(
        client,
        env,
        _exchange_body(branch, env, second["invoice_id"], item, return_qty="2", new_qty="2"),
    )
    assert rep.status_code == 200, rep.text
    return {"env": env, "plain": plain, "exchange": rep.json()["data"]}


async def test_a_return_only_says_so_and_an_exchange_says_what_it_became(
    client: httpx.AsyncClient,
    world: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The kind is on the row, and an exchange carries the invoice it was exchanged into."""
    body = await _history(client, world["env"], branch, limit=50)
    rows = {row["id"]: row for row in body["data"]}

    plain = rows[world["plain"]["id"]]
    assert plain["kind"] == "return_only", plain
    assert plain["exchange"] is None, plain
    assert Decimal(plain["exchange_credit"]) == Decimal("0.00")

    exchange = rows[world["exchange"]["return_id"]]
    assert exchange["kind"] == "exchange", exchange
    assert exchange["exchange"] is not None, exchange
    assert exchange["exchange"]["new_invoice_id"], exchange["exchange"]
    # The replacement's PRINTED number, not a UUID: a pharmacist reads numbers.
    assert exchange["exchange"]["new_invoice_number"], exchange["exchange"]
    assert exchange["exchange"]["settlement_method"], exchange["exchange"]
    assert exchange["exchange"]["new_invoice_number"] == world["exchange"]["new_invoice_number"], (
        exchange["exchange"],
        world["exchange"],
    )
    assert Decimal(exchange["exchange_credit"]) > 0

    # The detail read carries the same answer, so a screen showing one row cannot disagree
    # with the list it came from.
    detail = await client.get(f"{LIST}/{world['exchange']['return_id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["kind"] == "exchange"


async def test_the_history_answers_the_questions_a_manager_asks(
    client: httpx.AsyncClient,
    world: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Each filter narrows to the same population the unfiltered list holds."""
    everything = await _history(client, world["env"], branch, limit=50)
    assert everything["meta"]["total"] == 2, everything["meta"]

    only_exchange = await _history(client, world["env"], branch, kind="exchange")
    assert [row["kind"] for row in only_exchange["data"]] == ["exchange"], only_exchange["data"]
    assert only_exchange["meta"]["total"] == 1, only_exchange["meta"]

    only_plain = await _history(client, world["env"], branch, kind="return_only")
    assert [row["kind"] for row in only_plain["data"]] == ["return_only"], only_plain["data"]
    assert only_plain["meta"]["total"] == 1, only_plain["meta"]

    # The credit note's own number, and the number of the invoice it was issued against.
    by_return_number = await _history(
        client, world["env"], branch, search=world["plain"]["return_number"]
    )
    assert [row["id"] for row in by_return_number["data"]] == [world["plain"]["id"]]
    by_invoice_number = await _history(
        client, world["env"], branch, search=world["plain"]["original_invoice_number"]
    )
    assert world["plain"]["id"] in {row["id"] for row in by_invoice_number["data"]}

    # A window that ends before anything happened holds nothing, and one that ends today holds both.
    empty = await _history(client, world["env"], branch, date_to="2020-01-01")
    assert empty["data"] == [] and empty["meta"]["total"] == 0, empty
    today = await _history(client, world["env"], branch, date_from="2020-01-01")
    assert today["meta"]["total"] == 2, today["meta"]

    # A refund method that was never used narrows to nothing rather than being ignored.
    none_by_method = await _history(client, world["env"], branch, refund_method="store_credit")
    assert none_by_method["data"] == [], none_by_method["data"]


async def test_an_unknown_kind_is_refused_rather_than_ignored(
    client: httpx.AsyncClient,
    world: dict,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_receivables_w2); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A filter the product does not understand must not silently return everything."""
    rep = await client.get(
        LIST,
        params={"branch_id": str(branch.id), "kind": "refund"},
        headers={"X-CSRF-Token": world["env"].csrf},
    )
    assert rep.status_code == 422, rep.text
