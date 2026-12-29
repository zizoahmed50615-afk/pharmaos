"""A03 from the other side: the queries whose SQL is composed, proved by behaviour.

`test_hardening_m8.py::test_no_sql_is_built_by_interpolating_runtime_values` is a static
scan. It is a good gate and it is not a proof: a scan that refuses a value interpolated
into `text()` can be satisfied by moving the same value one name to the left, so the
question "does caller input reach SQL as text?" has to be answered by running the query.

These tests answer it for every site in this package that composes SQL and takes caller
input:

* **Values bind.** The same call with an honest value and with a hostile one produces the
  SAME statement text — the hostile string appears only in the bind parameters — and the
  honest value still selects its rows while the hostile one selects none.
* **Identifiers are refused.** A table alias or a column reaches SQL as an identifier,
  which cannot be a bind parameter, so `services/stock_rules.py` checks it where it is
  interpolated and raises on anything that is not a plain identifier. The audit screen's
  sort key is a closed allowlist and refuses a key it does not know instead of ignoring it.
* **The fragments the queries interpolate are constants.** The stock predicates are module
  constants and the functions that also build them return those same strings, so the two
  cannot drift and nothing in the text depends on a runtime answer.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import audit_query_service, audit_service, inventory_service, stock_rules
from pharmaos_api.timeutil import pharmacy_today

#: A string that means "end the literal, ignore the rest of the condition" to a query
#: built by concatenation, and means nothing at all to a query that binds it.
HOSTILE = "' OR 1=1 --"


# ============================ constants, not calls ============================


def test_the_stock_fragments_are_constants_and_the_functions_return_them() -> None:
    """One definition, reachable two ways: the constant a query interpolates and the
    function a Python caller calls must be the same text, or a screen and an alert
    eventually disagree about what "low stock" is."""
    assert stock_rules.is_low_stock_sql() == stock_rules.IS_LOW_STOCK_SQL
    assert stock_rules.is_out_of_stock_sql() == stock_rules.IS_OUT_OF_STOCK_SQL
    assert stock_rules.tracked_sql() == stock_rules.TRACKED_SQL
    # A fragment that carries no quote and no comment can only ever be SQL structure.
    for fragment in (
        stock_rules.IS_LOW_STOCK_SQL,
        stock_rules.IS_OUT_OF_STOCK_SQL,
        stock_rules.TRACKED_SQL,
        stock_rules.LOW_STOCK_THRESHOLD_SQL,
    ):
        assert "'" not in fragment and "--" not in fragment and ";" not in fragment


@pytest.mark.parametrize(
    "hostile",
    [
        "bi; DROP TABLE branch_inventory; --",
        "bi'",
        '"bi"',
        "bi\n",
        "",
        "bi.cached_quantity; --",
        "bi) OR (1=1",
    ],
)
def test_an_identifier_that_is_not_plain_is_refused(hostile: str) -> None:
    """The alias and the column are the only things here that cannot be bound, so they
    are checked at the point of interpolation and refused loudly — not quoted, not
    escaped, and never silently substituted."""
    with pytest.raises(ValueError):
        stock_rules.is_low_stock_sql(alias=hostile)
    with pytest.raises(ValueError):
        stock_rules.is_out_of_stock_sql(alias=hostile)
    with pytest.raises(ValueError):
        stock_rules.tracked_sql(hostile)
    with pytest.raises(ValueError):
        stock_rules.low_stock_threshold_sql(hostile)
    with pytest.raises(ValueError):
        stock_rules.expiry_bucket_sql("critical", column=hostile)
    with pytest.raises(ValueError):
        stock_rules.expiring_soon_sql(alias=hostile)


def test_the_plain_aliases_the_product_uses_still_work() -> None:
    """The guard refuses everything that is not an identifier — and nothing the callers
    actually pass. The default and a caller's own alias both still build their SQL."""
    assert stock_rules.tracked_sql("mb") == "mb.is_tracked"
    assert stock_rules.is_out_of_stock_sql(alias="mb") == "mb.cached_quantity <= 0"
    assert "mb.cached_quantity" in stock_rules.is_low_stock_sql(alias="mb")
    assert "mb.expiry_date" in stock_rules.expiry_bucket_sql("critical", column="mb.expiry_date")


# ===================== the audit screen: filter and sort =====================


def _audit_filters(search: str | None) -> tuple[str, dict[str, object]]:
    return audit_query_service._filters(  # noqa: SLF001 - the builder the query is made of
        date_from=dt.date(2026, 1, 1),
        date_to=dt.date(2026, 1, 7),
        branch_id=None,
        actor=None,
        family=None,
        search=search,
        allowed=None,
    )


def test_a_hostile_search_cannot_change_the_audit_statement() -> None:
    """Same WHERE text for an honest value and a hostile one, and the hostile string
    reaches the database only as a bind parameter."""
    honest_where, honest_params = _audit_filters("invoice")
    hostile_where, hostile_params = _audit_filters(HOSTILE)

    assert honest_where == hostile_where, "the statement's shape changed with the value"
    assert HOSTILE not in hostile_where
    assert "1=1" not in hostile_where
    assert hostile_params["q"] == f"%{HOSTILE}%"
    assert honest_params["q"] == "%invoice%"


@pytest.mark.parametrize("sort", ["amount", "-time", "seq", "-seq", "actor", "branch", "action"])
def test_every_known_sort_key_resolves_to_a_constant_expression(sort: str) -> None:
    expression, descending = audit_query_service.order_by(sort)
    assert expression in audit_query_service.SORT_COLUMNS.values()
    assert descending is sort.startswith("-")


@pytest.mark.parametrize(
    "sort",
    ["amount; DROP TABLE audit_logs; --", "a.chain_seq", "", "seq, a.id", "SÉQ", "-"],
)
def test_an_unknown_sort_key_is_refused_rather_than_ignored(sort: str) -> None:
    """A sort nobody recognises is a 422, not a list printed in some other order: an
    ignored sort looks sorted."""
    with pytest.raises(ApiError) as refused:
        audit_query_service.order_by(sort)
    assert refused.value.code == ErrorCode.VALIDATION_FAILED
    assert refused.value.http_status == 422


async def test_the_audit_search_returns_its_row_for_the_honest_value_and_none_for_the_hostile_one(
    db_session: AsyncSession, seeded_user: dict
) -> None:
    """End to end through the real query: the honest value finds the entry it names, the
    hostile value finds nothing even though the window holds entries, and neither call
    changes the statement's shape."""
    actor = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()
    marker = uuid.uuid4()
    await audit_service.record(
        db_session,
        AuditAction.USER_CREATED,
        actor=actor,
        entity_type="user",
        entity_id=marker,
        metadata={"note": f"interpolation-shape-{marker}"},
    )
    await db_session.commit()

    today = pharmacy_today()
    honest = await audit_query_service.list_entries(
        db_session, date_from=today, date_to=today, search=str(marker)
    )
    hostile = await audit_query_service.list_entries(
        db_session, date_from=today, date_to=today, search=HOSTILE
    )

    assert [row["entity_id"] for row in honest["rows"]] == [str(marker)]
    assert honest["total"] >= 1
    assert hostile["rows"] == []
    assert hostile["total"] == 0


# ============ the stock list: the fragments the query is composed of ============


async def test_the_inventory_search_binds_through_the_shared_stock_fragments(
    db_session: AsyncSession,
) -> None:
    """The stock list is the query that interpolates the low-stock fragments, so it is the
    one that has to be proved: an honest search still finds its row with the fragments
    applied, a hostile one finds nothing, and the table is still there afterwards."""
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()

    marker = f"Zed{uuid.uuid4().hex[:8]}"
    med = Medication(trade_name=marker, trade_name_ar=marker)
    db_session.add(med)
    await db_session.commit()
    await db_session.execute(
        text(
            "INSERT INTO branch_inventory (branch_id, medication_id, cached_quantity, "
            "reorder_point, min_stock_level, is_tracked) "
            "VALUES (:b, :m, :q, :r, :n, TRUE)"
        ).bindparams(
            b=branch.id,
            m=med.id,
            q=Decimal("2"),
            r=Decimal("5"),
            n=None,
        )
    )
    await db_session.commit()

    rows, total = await inventory_service.list_inventory(
        db_session, branch_id=branch.id, search=marker, low_stock_only=True
    )
    assert total == 1
    assert [row["medication_id"] for row in rows] == [str(med.id)]
    assert rows[0]["low_stock"] is True

    hostile_rows, hostile_total = await inventory_service.list_inventory(
        db_session, branch_id=branch.id, search=HOSTILE, low_stock_only=True
    )
    assert hostile_rows == []
    assert hostile_total == 0

    survived = (
        await db_session.execute(
            text("SELECT count(*) FROM branch_inventory WHERE branch_id = :b").bindparams(
                b=branch.id
            )
        )
    ).scalar_one()
    assert survived == 1


# ============ the oversell report: one statement, whatever the value ============


class _Capture:
    """Records the statement text and its bound parameters at the first execute, then
    stops the call: the point is the SQL that was built, not the rows it would find."""

    def __init__(self) -> None:
        self.statement: str | None = None
        self.params: dict[str, Any] = {}

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Any:
        self.statement = str(statement)
        # `text(...).bindparams(...)` carries its binds on the statement itself.
        self.params = {name: bind.value for name, bind in statement._bindparams.items()}
        self.params.update(params or {})
        raise _CaptureRaisedError


class _CaptureRaisedError(Exception):
    """Stops the call once its statement has been recorded."""


async def _oversell_statement(q: str) -> _Capture:
    capture = _Capture()
    with pytest.raises(_CaptureRaisedError):
        await inventory_service.oversell_variance_lines(
            capture,  # type: ignore[arg-type]
            branch_id=uuid.uuid4(),
            date_from=dt.date(2026, 1, 1),
            date_to=dt.date(2026, 1, 7),
            q=q,
        )
    return capture


async def test_the_oversell_statement_is_identical_for_an_honest_and_a_hostile_search() -> None:
    honest = await _oversell_statement("paracetamol")
    hostile = await _oversell_statement(HOSTILE)

    assert honest.statement is not None and hostile.statement is not None
    assert honest.statement == hostile.statement, "the statement's shape changed with the value"
    assert HOSTILE not in hostile.statement
    assert hostile.params["q"] == HOSTILE
    assert hostile.params["q_like"] == f"%{HOSTILE}%"
    # The filters are all still bind names in the text, not values.
    for name in (":b", ":f", ":t_excl", ":q", ":q_like", ":lim", ":off"):
        assert name in hostile.statement
