"""The employee page cannot cross a branch boundary.

WHAT THIS FILE PROVES, and why each case exists rather than one happy path:

* a manager reads a person who works in their own branch, and sees that person's sales - the page
  is reachable for the role it exists for, which it was not while the route was gated on
  settings.users;
* a person who works only in another branch is NOT FOUND - 404, the same answer branch_access gives
  an out-of-scope entity, so another branch's staff id is never confirmed to exist;
* a person who works in two branches shows the manager only the branch they share, in the figures
  and in the rows;
* a person in none of the caller's branches is refused rather than answered with an empty history,
  which would confirm the id exists and say that nothing happened.

WHY THE ROUTE CARRIES ITS OWN PREDICATE RATHER THAN A MAP ENTRY. `user_id` cannot be an entry in
branch_access.ENTITY_PATH_PARAMS: a person's branch is not a column on `users` but membership in
`user_branches`, and that map's shape is "a table with a branch_id column". So the boundary lives in
the service, and this file is what keeps it there.
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Invoice, InvoiceItem, Role, User, UserBranch
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import return_service, sales_service
from tests.drawer_support import open_drawer
from tests.test_pos_api import _make_pos_med, _stock_tablets

STAFF_URL = "/api/v1/staff"
PASSWORD = "T3st!passw0rd"


async def _role(session: AsyncSession, code: str) -> Role:
    return (await session.execute(select(Role).where(Role.code == code))).scalar_one()


async def _person(session: AsyncSession, role_code: str, branches: list[uuid.UUID]) -> User:
    user = User(
        username=f"scope_{uuid.uuid4().hex[:8]}",
        full_name="موظف الفرع",
        password_hash=hash_password(PASSWORD),
        role_id=(await _role(session, role_code)).id,
    )
    session.add(user)
    await session.flush()
    for branch_id in branches:
        session.add(UserBranch(user_id=user.id, branch_id=branch_id))
    await session.commit()
    return user


async def _branch(session: AsyncSession, tag: str) -> Branch:
    branch = Branch(name=f"{tag} {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    session.add(branch)
    await session.commit()
    return branch


async def _sale(session: AsyncSession, *, branch: Branch, seller: User, barcode: str) -> Invoice:
    invoice = await sales_service.create_sale(
        session,
        branch_id=branch.id,
        lines=[sales_service.SaleLine(barcode=barcode, quantity=Decimal("1"))],
        cashier=seller,
    )
    await session.commit()
    return invoice


async def _login(client: httpx.AsyncClient, user: User) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": user.username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text


@pytest.fixture
async def scope_world(db_session: AsyncSession) -> dict:
    """Two branches, a manager of the first, and four people to try to read."""
    branch_a = await _branch(db_session, "A")
    branch_b = await _branch(db_session, "B")
    manager = await _person(db_session, "branch_manager", [branch_a.id])
    cashier_a = await _person(db_session, "cashier", [branch_a.id])
    cashier_b = await _person(db_session, "cashier", [branch_b.id])
    cashier_both = await _person(db_session, "cashier", [branch_a.id, branch_b.id])
    loner = await _person(db_session, "cashier", [])

    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch_a.id, ids["med_id"], 500)
    await _stock_tablets(db_session, branch_b.id, ids["med_id"], 500)
    for person, branch in (
        (cashier_a, branch_a),
        (cashier_b, branch_b),
        (cashier_both, branch_a),
        (cashier_both, branch_b),
    ):
        await open_drawer(db_session, person, branch.id)

    a_sale = await _sale(db_session, branch=branch_a, seller=cashier_a, barcode=ids["barcode"])
    b_sale = await _sale(db_session, branch=branch_b, seller=cashier_b, barcode=ids["barcode"])
    both_in_a = await _sale(
        db_session, branch=branch_a, seller=cashier_both, barcode=ids["barcode"]
    )
    both_in_b = await _sale(
        db_session, branch=branch_b, seller=cashier_both, barcode=ids["barcode"]
    )
    return {
        "branch_a": branch_a,
        "branch_b": branch_b,
        "manager": manager,
        "cashier_a": cashier_a,
        "cashier_b": cashier_b,
        "cashier_both": cashier_both,
        "loner": loner,
        "a_sale": a_sale,
        "b_sale": b_sale,
        "both_in_a": both_in_a,
        "both_in_b": both_in_b,
    }


async def test_a_manager_reads_a_person_in_their_own_branch(
    client: httpx.AsyncClient, scope_world: dict
) -> None:
    """The page is reachable for the role it exists for: branch_manager holds reports.sales."""
    await _login(client, scope_world["manager"])
    response = await client.get(f"{STAFF_URL}/{scope_world['cashier_a'].id}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["sales"]["count"] == 1, data["sales"]
    assert data["sales_history"]["count"] == 1, data["sales_history"]


async def test_another_branchs_person_is_not_found(
    client: httpx.AsyncClient, scope_world: dict
) -> None:
    """404, not 403: the refusal must not confirm that another branch's staff id exists."""
    await _login(client, scope_world["manager"])
    response = await client.get(f"{STAFF_URL}/{scope_world['cashier_b'].id}")
    assert response.status_code == 404, response.text
    missing = await client.get(f"{STAFF_URL}/{uuid.uuid4()}")
    assert missing.status_code == 404
    # The same sentence for a real person out of scope and for an id that does not exist.
    assert response.json()["error"]["code"] == missing.json()["error"]["code"], (
        response.json(),
        missing.json(),
    )


async def test_a_person_in_two_branches_shows_only_the_callers_branch(
    client: httpx.AsyncClient, scope_world: dict
) -> None:
    """The shared person's page carries the manager's branch, not both."""
    await _login(client, scope_world["manager"])
    response = await client.get(f"{STAFF_URL}/{scope_world['cashier_both'].id}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["sales_history"]["count"] == 1, data["sales_history"]
    assert data["sales"]["count"] == 1, data["sales"]
    assert [row["id"] for row in data["sales_history"]["rows"]] == [
        str(scope_world["both_in_a"].id)
    ], data["sales_history"]["rows"]
    assert str(scope_world["both_in_b"].id) not in {
        row["id"] for row in data["sales_history"]["rows"]
    }
    assert Decimal(data["sales_history"]["total"]) == Decimal(scope_world["both_in_a"].total)


async def _refund_one(db_session: AsyncSession, *, invoice: Invoice, actor: User) -> None:
    """A credit note for one line of `invoice`, so the returns section has a subject."""
    item = (
        (await db_session.execute(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id)))
        .scalars()
        .first()
    )
    assert item is not None
    await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice.id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item.id, quantity=Decimal(1), condition="sound"
            )
        ],
        refund_method="cash",
    )
    await db_session.commit()


async def test_every_section_reads_only_the_callers_branch(
    client: httpx.AsyncClient, db_session: AsyncSession, scope_world: dict
) -> None:
    """The shared person's page carries the manager's branch in every section, not just the rows.

    The person works in two branches, sold in both and holds an open drawer in both. Each figure is
    asserted to be the manager's branch FIRST, and only then asserted not to be the sum: a scoped
    figure and a summed one differ, and a test that only checked "not the sum" would pass for an
    empty page.
    """
    both = scope_world["cashier_both"]
    await _refund_one(db_session, invoice=scope_world["both_in_a"], actor=both)
    await _refund_one(db_session, invoice=scope_world["both_in_b"], actor=both)

    await _login(client, scope_world["manager"])
    response = await client.get(f"{STAFF_URL}/{both.id}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    a_total = Decimal(scope_world["both_in_a"].total)
    b_total = Decimal(scope_world["both_in_b"].total)

    # the manager's own branch, in the section that was already scoped - the count AND the money.
    # A scoped list under an unscoped sum looks correct row by row and is wrong in the number at the
    # bottom. So the total is checked against the branch's sale first, and against the sum second.
    assert data["sales"]["count"] == 1, data["sales"]
    assert Decimal(data["sales"]["total"]) == a_total, data["sales"]
    assert Decimal(data["sales"]["total"]) != a_total + b_total, data["sales"]

    # overview: one invoice, not two
    assert data["overview"]["counters"]["invoices"] == 1, data["overview"]["counters"]
    assert data["overview"]["counters"]["returns"] == 1, data["overview"]["counters"]

    # analytics: this branch's total, then not the sum
    assert data["analytics"]["sales"]["count"] == 1, data["analytics"]["sales"]
    assert Decimal(data["analytics"]["sales"]["total"]) == a_total, data["analytics"]["sales"]
    assert Decimal(data["analytics"]["sales"]["total"]) != a_total + b_total
    assert [b["id"] for b in data["analytics"]["comparison"]["branches"]] == [
        str(scope_world["branch_a"].id)
    ], data["analytics"]["comparison"]["branches"]

    # financial_activity: the money taken on this branch's sale only
    created = sum(
        Decimal(row["amount"]) for row in data["financial_activity"]["created"]["by_method"]
    )
    assert created == a_total, data["financial_activity"]["created"]
    assert created != a_total + b_total

    # returns: one credit note, the one written in this branch
    assert len(data["returns_and_cancellations"]["returns"]["rows"]) == 1, data[
        "returns_and_cancellations"
    ]

    # sessions: one open drawer, and it is this branch's
    drawers = data["sessions"]["open_drawers"]
    assert len(drawers) == 1, drawers
    assert drawers[0]["branch_name"] == scope_world["branch_a"].name, drawers


async def test_the_analytics_endpoint_carries_the_same_boundary(
    client: httpx.AsyncClient, db_session: AsyncSession, scope_world: dict
) -> None:
    """The endpoint is reachable on its own, so it carries the boundary the page carries.

    Read straight from /analytics, with no page around it: the shared person's total is the
    manager's branch and not both, and another branch's person is a 404 rather than a figure.
    """
    both = scope_world["cashier_both"]
    await _login(client, scope_world["manager"])
    response = await client.get(f"{STAFF_URL}/{both.id}/analytics")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    a_total = Decimal(scope_world["both_in_a"].total)
    assert data["sales"]["count"] == 1, data["sales"]
    assert Decimal(data["sales"]["total"]) == a_total, data["sales"]
    assert Decimal(data["sales"]["total"]) != a_total + Decimal(scope_world["both_in_b"].total)
    assert [b["id"] for b in data["comparison"]["branches"]] == [
        str(scope_world["branch_a"].id)
    ], data["comparison"]["branches"]

    other = await client.get(f"{STAFF_URL}/{scope_world['cashier_b'].id}/analytics")
    assert other.status_code == 404, other.text


async def test_the_timeline_carries_the_same_boundary(
    client: httpx.AsyncClient, db_session: AsyncSession, scope_world: dict
) -> None:
    """The chain is filtered on the branch the act happened in, not only on the person.

    The shared person sold in both branches, so the ledger has entries in both. The manager of the
    first branch reads entries, and every one of them is either their own branch or carries no
    branch at all - an account-level act belongs to the person, not to a branch.
    """
    both = scope_world["cashier_both"]
    await _login(client, scope_world["manager"])
    response = await client.get(f"{STAFF_URL}/{both.id}/timeline", params={"limit": 100})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    entries = data["entries"]
    assert entries, data  # a boundary asserted over an empty history proves nothing
    branches = {entry["branch"]["id"] for entry in entries}
    assert str(scope_world["branch_a"].id) in branches, branches
    assert str(scope_world["branch_b"].id) not in branches, [
        entry for entry in entries if entry["branch"]["id"] == str(scope_world["branch_b"].id)
    ]
    assert branches - {None} == {str(scope_world["branch_a"].id)}, branches

    other = await client.get(f"{STAFF_URL}/{scope_world['cashier_b'].id}/timeline")
    assert other.status_code == 404, other.text


async def test_a_person_in_none_of_the_callers_branches_is_refused(
    client: httpx.AsyncClient, scope_world: dict
) -> None:
    """Refused, not answered with an empty history - an empty page would say the id is real."""
    await _login(client, scope_world["manager"])
    response = await client.get(f"{STAFF_URL}/{scope_world['loner'].id}")
    assert response.status_code == 404, response.text


async def test_the_employment_routes_carry_the_same_boundary(
    client: httpx.AsyncClient, scope_world: dict
) -> None:
    """The two employment endpoints are the same page: another branch's person is not readable."""
    await _login(client, scope_world["manager"])
    own = await client.get(f"{STAFF_URL}/{scope_world['cashier_a'].id}/employment")
    assert own.status_code == 200, own.text
    other = await client.get(f"{STAFF_URL}/{scope_world['cashier_b'].id}/employment")
    assert other.status_code == 404, other.text
