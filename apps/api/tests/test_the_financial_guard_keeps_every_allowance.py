"""The update guard has two allowances, and one of them was silently dropped.

`forbid_financial_update()` freezes a money row and then reopens exactly two
doors: the bookkeeping columns, and - on a purchase line - the bonus, discount
and freight a delivery brings in the same statement that raises `qty_received`.
The second door was added by 20261225000100 and its field-presence fix by
20261226000200. Then 20261226000600 replaced the whole body to give `expenses`
its own row in the mutable CASE, and said in its own comment that the rest of
the text was "20261212001700 unchanged". It was not: 20261212001700 had already
been superseded, so the goods-in allowance disappeared.

Nothing noticed for a day. The behavioural proof lives in
`test_purchases_supply_terms.py` and `test_expenses_ledger.py`, and CI does not
run the first of them - the red surfaced only when the API gate ran its chunks
inside the image, on 585e4308, as eleven failures in two files about a write the
product is supposed to allow.

So this test reads the body that is INSTALLED and asks it for both doors by
name. A body replaced from an older text fails here in one second instead of
eleven failures later, and it fails whether or not the suites that exercise the
doors happen to run.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.asyncio


async def _body(db_session: AsyncSession) -> str:
    row = await db_session.execute(
        text("SELECT pg_get_functiondef('forbid_financial_update'::regproc) AS body")
    )
    return row.scalar_one()


async def test_the_guard_still_lets_a_goods_in_record_what_the_delivery_brought(
    db_session: AsyncSession,
) -> None:
    body = await _body(db_session)
    for column in ("qty_received", "bonus_quantity", "discount_amount", "freight_amount"):
        assert column in body, (
            f"forbid_financial_update() no longer names {column}: a goods-in cannot "
            "record what the delivery brought, and test_purchases_supply_terms.py "
            "will fail in the gate"
        )
    assert "? 'qty_received'" in body, (
        "the goods-in branch reads NEW.qty_received without asking the record whether "
        "it has the column: every guarded table without it raises instead of the "
        "guard's own sentence (the defect 20261226000200 exists to fix)"
    )


async def test_the_guard_still_gives_an_expense_only_its_description(
    db_session: AsyncSession,
) -> None:
    body = await _body(db_session)
    assert "WHEN 'expenses' THEN bookkeeping || ARRAY['description']" in body, (
        "the expenses row left the mutable CASE: an expense description is not money "
        "and must stay editable, while every column that can move a total stays frozen"
    )


async def test_the_guard_is_attached_to_both_tables(db_session: AsyncSession) -> None:
    rows = await db_session.execute(
        text(
            "SELECT c.relname FROM pg_trigger t "
            "JOIN pg_class c ON c.oid = t.tgrelid "
            "WHERE t.tgfoid = 'forbid_financial_update'::regproc AND NOT t.tgisinternal"
        )
    )
    attached = {r[0] for r in rows}
    assert {
        "purchase_items",
        "expenses",
    } <= attached, (
        f"the update guard is not attached to every ledger that needs it: {sorted(attached)}"
    )
