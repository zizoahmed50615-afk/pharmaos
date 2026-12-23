"""Who approved a return: a separate approval, recorded as one.

WHAT THESE PROVE:

* a return performed under the performer's own sales.return records NO separate approval — the
  normal case, and the row says so rather than inventing an approver;
* when a second person authorized it, the credit note carries them, the ledger carries them in
  the hashed metadata, and the approver's own timeline shows the return as something they
  authorized;
* an approver without sales.return is refused, and a return cannot approve itself;
* the database refuses `approved_by = created_by`, so a future caller cannot claim a separation of
  duties that did not happen.

Every test runs against the real PostgreSQL the suite is pointed at.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Invoice, Return, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import return_service, sales_service, timeline_service
from tests.drawer_support import open_drawer
from tests.test_pos_api import _make_pos_med, _stock_tablets


async def _role_id(session: AsyncSession, code: str) -> uuid.UUID:
    return (await session.execute(select(Role.id).where(Role.code == code))).scalar_one()


async def _person(session: AsyncSession, *, role_code: str) -> User:
    user = User(
        username=f"apr_{uuid.uuid4().hex[:8]}",
        full_name="موظف الموافقة",
        password_hash=hash_password("T3st!passw0rd"),
        role_id=await _role_id(session, role_code),
    )
    session.add(user)
    await session.commit()
    return (await session.execute(select(User).where(User.id == user.id))).scalar_one()


async def _join(session: AsyncSession, user: User, branch: Branch) -> None:
    await session.execute(
        text(
            "INSERT INTO user_branches (user_id, branch_id) VALUES (:u, :b) "
            "ON CONFLICT (user_id, branch_id) DO NOTHING"
        ),
        {"u": user.id, "b": branch.id},
    )
    await session.commit()


async def _branch(session: AsyncSession) -> Branch:
    found = (
        (await session.execute(select(Branch).where(Branch.is_deleted.is_(False))))
        .scalars()
        .first()
    )
    if found is not None:
        return found
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:4]}", country_code="EG", currency_code="EGP")
    session.add(branch)
    await session.commit()
    return branch


@pytest.fixture
async def shop(db_session: AsyncSession) -> dict:
    branch = await _branch(db_session)
    seller = await _person(db_session, role_code="pharmacist")
    approver = await _person(db_session, role_code="branch_manager")
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 50)
    await db_session.commit()
    await _join(db_session, seller, branch)
    await _join(db_session, approver, branch)
    await open_drawer(db_session, seller, branch.id)
    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[sales_service.SaleLine(barcode=ids["barcode"], quantity=Decimal("2"))],
        cashier=seller,
    )
    await db_session.commit()
    item = (
        await db_session.execute(
            text("SELECT id FROM invoice_items WHERE invoice_id = :i LIMIT 1"),
            {"i": invoice.id},
        )
    ).scalar_one()
    return {
        "branch": branch,
        "seller": seller,
        "approver": approver,
        "invoice": invoice,
        "item": item,
    }


async def _return(session: AsyncSession, shop: dict, **kwargs) -> Return:
    credit_note = await return_service.create_return(
        session,
        actor=shop["seller"],
        original_invoice_id=shop["invoice"].id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=shop["item"], quantity=Decimal("1"), condition="sound"
            )
        ],
        reason="العميل رجع الشريط",
        **kwargs,
    )
    await session.commit()
    return credit_note


async def test_a_return_under_the_performers_own_permission_records_no_separate_approval(
    db_session: AsyncSession, shop: dict
) -> None:
    credit_note = await _return(db_session, shop)
    stored = (
        await db_session.execute(select(Return).where(Return.id == credit_note.id))
    ).scalar_one()
    assert stored.created_by == shop["seller"].id
    assert stored.approved_by is None
    assert stored.approved_at is None


async def test_a_named_approver_is_on_the_credit_note_and_in_the_ledger(
    db_session: AsyncSession, shop: dict
) -> None:
    credit_note = await _return(db_session, shop, approved_by_username=shop["approver"].username)
    stored = (
        await db_session.execute(select(Return).where(Return.id == credit_note.id))
    ).scalar_one()
    assert stored.approved_by == shop["approver"].id
    assert stored.approved_at is not None

    history = await timeline_service.for_entity(db_session, "return", credit_note.id)
    entry = next(e for e in history["entries"] if e["action"] == "return.created")
    assert entry["approver"]["username"] == shop["approver"].username

    approver_page = await timeline_service.for_employee(db_session, shop["approver"].id)
    assert any(
        e["action"] == "return.created" and e["role"] == "approver"
        for e in approver_page["entries"]
    )


async def test_an_approver_without_the_permission_is_refused(
    db_session: AsyncSession, shop: dict
) -> None:
    cashier = await _person(db_session, role_code="cashier")
    await _join(db_session, cashier, shop["branch"])
    with pytest.raises(Exception) as exc:
        await _return(db_session, shop, approved_by_username=cashier.username)
    assert "sales.return" in str(exc.value)


async def test_a_return_cannot_approve_itself(db_session: AsyncSession, shop: dict) -> None:
    with pytest.raises(Exception) as exc:
        await _return(db_session, shop, approved_by_username=shop["seller"].username)
    assert "cannot approve itself" in str(exc.value)


async def test_the_database_refuses_an_approval_by_the_performer(
    db_session: AsyncSession, shop: dict
) -> None:
    credit_note = await _return(db_session, shop)
    with pytest.raises(Exception) as exc:
        await db_session.execute(
            text(
                "UPDATE returns SET approved_by = created_by, approved_at = NOW() WHERE id = :i"
            ),
            {"i": credit_note.id},
        )
    await db_session.rollback()
    assert "ck_return_approval_is_separate" in str(exc.value) or "check" in str(exc.value).lower()
