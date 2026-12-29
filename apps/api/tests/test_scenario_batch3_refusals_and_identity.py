"""Four more rows where the existing test proves less than the scenario claims.

Chosen by the 22 Dec ranking (rows whose test would pass on an empty result, a wrong row
count or a swallowed exception; money first), plus the two licence rows the owner called
out: a licence check that quietly passes is a licence that can be bypassed, so those two
also prove the POSITIVE path with a key that should work. A licence test that only proves
refusals passes trivially when the trust set is empty, which is the dev-key shape.

  D10 one till, one open drawer, and the refusal names the drawer in the way
  M15 a return cannot exceed what was sold, and the failed attempt consumes nothing
  L4  the rotation ring trusts exactly the kids it names, and both of them work
  L11 the device identity follows the hardware, not the MachineGuid, and is not a constant

The fifth row of this batch (T10, the switch-over import) is appended to
tests/test_cutover_import.py, where its workbook fixture lives.
"""

import uuid
from decimal import Decimal

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.licensing.errors import LicensingError
from pharmaos_api.licensing.hwid import hwid_from_sources
from pharmaos_api.licensing.payload import parse_license_file
from pharmaos_api.models import InvoiceItem, Till, User
from pharmaos_api.services import cashier_service, return_service, sales_service
from pharmaos_api.services.sales_service import SaleLine
from tests.drawer_support import open_drawer
from tests.licensing.helpers import make_license
from tests.licensing.test_license_rotation import (
    NEW_KID,
    OLD_KID,
    _pair,
    _rotating_ring,
)
from tests.scenario_support import make_med, new_branch, stock, user_with_role

# -------------------------------------------------------------------------- D10


async def _till(db_session: AsyncSession, branch_id: uuid.UUID) -> Till:
    octets = uuid.uuid4().int
    till = Till(
        branch_id=branch_id,
        code=f"T{uuid.uuid4().hex[:6]}",
        label="كاشير اختبار",
        client_address=f"10.{(octets >> 16) % 256}.{(octets >> 8) % 256}.{octets % 254 + 1}",
    )
    db_session.add(till)
    await db_session.commit()
    return till


async def test_a_second_drawer_on_the_same_till_is_refused_and_names_the_open_one(
    db_session: AsyncSession,
) -> None:
    """D10. The existing test (test_drawer_one_till_and_close_retry.py ::
    test_the_database_refuses_two_open_sessions_on_one_till) proves the DATABASE refuses a
    second row. The scenario is about the till: the refusal has to name the drawer already
    in the way, and the second cashier has to be able to work on another till."""
    branch = await new_branch(db_session)
    till = await _till(db_session, branch.id)
    other_till = await _till(db_session, branch.id)
    # Plain values from here on: the refusal rolls the session back, and an expired ORM
    # instance cannot be read from inside the next call.
    branch_id, till_id, other_till_id = branch.id, till.id, other_till.id
    first_id = (await user_with_role(db_session, "cashier", branch_id)).id
    second_id = (await user_with_role(db_session, "cashier", branch_id)).id
    first = (await db_session.execute(select(User).where(User.id == first_id))).scalar_one()
    second = (await db_session.execute(select(User).where(User.id == second_id))).scalar_one()

    opened = await cashier_service.open_session(
        db_session, actor=first, branch_id=branch_id, opening_float=Decimal("0"), till_id=till_id
    )
    opened_id = opened.id
    await db_session.commit()

    with pytest.raises(ApiError) as refused:
        await cashier_service.open_session(
            db_session,
            actor=second,
            branch_id=branch_id,
            opening_float=Decimal("0"),
            till_id=till_id,
        )
    assert refused.value.code == ErrorCode.SESSION_ALREADY_OPEN, refused.value.code
    # The answer a cashier needs is WHICH drawer, not "no".
    details = refused.value.details
    assert details, "the refusal did not name the drawer in the way"
    assert str(opened_id) in str(details), f"the refusal named {details}, not {opened_id}"
    await db_session.rollback()

    open_on_till = (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM cash_sessions"
                " WHERE till_id = :t AND status = 'open' AND is_deleted = FALSE"
            ).bindparams(t=till_id)
        )
    ).scalar_one()
    assert open_on_till == 1, f"{open_on_till} drawers open on one till"

    # The one condition changed: the same cashier, a free till. The refusal was about the
    # till, not about the person.
    second = (await db_session.execute(select(User).where(User.id == second_id))).scalar_one()
    await cashier_service.open_session(
        db_session,
        actor=second,
        branch_id=branch_id,
        opening_float=Decimal("0"),
        till_id=other_till_id,
    )
    await db_session.commit()
    assert (
        await db_session.execute(
            text(
                "SELECT COUNT(*) FROM cash_sessions WHERE branch_id = :b"
                " AND status = 'open' AND is_deleted = FALSE"
            ).bindparams(b=branch_id)
        )
    ).scalar_one() == 2


# -------------------------------------------------------------------------- M15


async def test_a_return_cannot_exceed_what_was_sold_and_the_failed_attempt_consumes_nothing(
    db_session: AsyncSession,
) -> None:
    """M15. The existing test (test_audit_regressions.py ::
    test_return_cannot_exceed_the_sold_quantity_by_repeating_a_line) asserts only that the
    call raised. If the first line had been applied before the second was refused, the
    failed attempt would have consumed two of the three units and nothing would say so."""
    branch = await new_branch(db_session)
    ids = await make_med(db_session)
    await stock(db_session, branch.id, ids["med_id"], 30)
    actor_id = (await user_with_role(db_session, "cashier", branch.id)).id
    actor = (await db_session.execute(select(User).where(User.id == actor_id))).scalar_one()
    await open_drawer(db_session, actor, branch.id)

    invoice = await sales_service.create_sale(
        db_session,
        branch_id=branch.id,
        lines=[
            SaleLine(
                medication_id=uuid.UUID(ids["med_id"]),
                packaging_id=uuid.UUID(ids["strip_id"]),
                quantity=Decimal("3"),
            )
        ],
        cashier=actor,
    )
    await db_session.commit()
    invoice_id = invoice.id
    item_id = (
        await db_session.execute(select(InvoiceItem.id).where(InvoiceItem.invoice_id == invoice_id))
    ).scalar_one()

    repeated = [
        return_service.ReturnLine(
            invoice_item_id=item_id, quantity=Decimal("2"), condition="sound"
        ),
        return_service.ReturnLine(
            invoice_item_id=item_id, quantity=Decimal("2"), condition="sound"
        ),
    ]
    with pytest.raises(ApiError) as refused:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice_id,
            lines=repeated,
            reason="تكرار السطر",
        )
    assert refused.value.code == ErrorCode.VALIDATION_FAILED, refused.value.code
    await db_session.rollback()

    # The failed attempt consumed nothing: the whole three can still come back in one go.
    actor = (await db_session.execute(select(User).where(User.id == actor_id))).scalar_one()
    returned = await return_service.create_return(
        db_session,
        actor=actor,
        original_invoice_id=invoice_id,
        lines=[
            return_service.ReturnLine(
                invoice_item_id=item_id, quantity=Decimal("3"), condition="sound"
            )
        ],
        reason="إرجاع كامل",
    )
    await db_session.commit()
    assert returned is not None

    # And now one more unit is over the line, which is the rule the repeated-line attempt
    # was trying to get around.
    with pytest.raises(ApiError) as refused_again:
        await return_service.create_return(
            db_session,
            actor=actor,
            original_invoice_id=invoice_id,
            lines=[
                return_service.ReturnLine(
                    invoice_item_id=item_id, quantity=Decimal("1"), condition="sound"
                )
            ],
            reason="زيادة",
        )
    assert refused_again.value.code == ErrorCode.VALIDATION_FAILED


# --------------------------------------------------------------------------- L4


def test_the_rotation_ring_trusts_exactly_the_two_kids_it_names() -> None:
    """L4. The existing test proves the NEW kid verifies in a ring that trusts both. That
    passes just as well if the ring trusted nothing in particular, so this proves both
    keys work and a third does not."""
    old, new = _pair()
    ring = _rotating_ring(old, new)

    from_old = parse_license_file(
        make_license(old, license_id="LIC-2026-000010", kid=OLD_KID), keys=ring
    )
    from_new = parse_license_file(
        make_license(new, license_id="LIC-2026-000011", kid=NEW_KID), keys=ring
    )
    assert from_old.kid == OLD_KID
    assert from_new.kid == NEW_KID

    stranger = Ed25519PrivateKey.generate()
    with pytest.raises(LicensingError) as refused:
        parse_license_file(
            make_license(stranger, license_id="LIC-2026-000012", kid="thirdkid"), keys=ring
        )
    assert refused.value.code == ErrorCode.LICENSE_INVALID_SIGNATURE
    assert refused.value.reason == "unknown_kid", refused.value.reason


# -------------------------------------------------------------------------- L11


def test_the_device_identity_is_the_board_and_cpu_and_nothing_else() -> None:
    """L11. The existing test proves the identity survives a new MachineGuid, which a
    function returning a constant would also pass. This pins the documented rule instead:
    the identity is the motherboard serial corroborated by the processor, the disk and the
    MachineGuid are collected and NOT hashed, and the identity MOVES when the hardware it
    is derived from moves."""
    from pharmaos_api.licensing.hwid import IDENTITY_SOURCES

    board, cpu, disk = "CBSN1234567", "BFEBFBFF000906EA", "WD-WCC4N1234567"
    guid_a = "6f1c2a3e-9b4d-4c5a-8e7f-0123456789ab"
    guid_b = "11111111-2222-3333-4444-555555555555"

    # The population: exactly two sources are hashed, and the two excluded ones are named.
    assert IDENTITY_SOURCES == ("baseboard", "processor")

    same = hwid_from_sources(board, cpu, disk, guid_a)
    assert same, "the identity is empty"
    assert hwid_from_sources(board, cpu, disk, guid_b) == same, "a reinstall changed the identity"
    assert (
        hwid_from_sources(board, cpu, "WD-WCC4N7654321", guid_a) == same
    ), "a disk swap changed the identity, which the scheme says it must not"

    # The other direction, which a constant cannot pass: different hardware, different machine.
    assert hwid_from_sources("CBSN7654321", cpu, disk, guid_a) != same
    assert hwid_from_sources(board, "BFEBFBFF00000000", disk, guid_a) != same
