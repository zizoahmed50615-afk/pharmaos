"""2.9: a device is not ready until every branch can print a receipt that names the seller.

THE ROW: "pharmacy identity on first run - name, address, tax number, receipt header, users and
roles, tills, price list, tax settings, opening float", done when "a receipt printed by the
pharmacy carries its name and tax number".

The receipt half already worked: `receipt_service` puts the settings row's `pharmacy_name`,
`address` and `tax_registration_no` on the header and `printing/escpos.py` prints the registration
line (pinned in tests/test_printing_m9.py). What was missing is the gate in front of it - the
readiness panel counted users, branches, tills and a printer and never asked whether the branch
that will print has a seller's name, an address and a tax registration number at all. A pharmacy
could finish the wizard, be told it was ready, and print its first legal document with a blank
header.

Settings are PER BRANCH, so the check is per branch: one complete row and one incomplete row is a
device that prints a legal receipt in one branch and a blank one in the other.

RED BEFORE GREEN: on the tree before this change there is no `pharmacy_identity` check, so
`_check(report, "pharmacy_identity")` raises StopIteration.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from pharmaos_api.services import first_run_readiness
from tests.test_printing_m9 import _full_settings
from tests.test_printing_m9 import branch as _printing_branch  # the fixture, registered as "branch"

branch = _printing_branch  # noqa: F811 - parameter shadows the pytest fixture _printing_branch (from tests.test_printing_m9); the import is how pytest gets it, the name here is how the test asks for it


@pytest.fixture(autouse=True)
async def _settings_are_device_state(db_session: AsyncSession):
    """Settings is device state on a shared database: reset it around each test.

    Without this the check is measured against whatever another file's branch left behind, which
    is how a test starts failing for a reason that is not in the code it is testing.
    """
    await db_session.execute(text("DELETE FROM settings"))
    await db_session.commit()
    yield
    await db_session.execute(text("DELETE FROM settings"))
    await db_session.commit()


def _check(report: dict, key: str) -> dict:
    return next(c for c in report["checks"] if c["key"] == key)


async def _a_branch(db_session: AsyncSession) -> Branch:
    row = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(row)
    await db_session.flush()
    return row


async def test_a_branch_without_a_tax_number_is_not_ready(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The fields that make the paper legal, and the action that fills them in."""
    db_session.add(_full_settings(branch.id, tax_registration_no=None))
    await db_session.commit()

    report = await first_run_readiness.build(db_session)
    identity = _check(report, "pharmacy_identity")
    assert identity["status"] == "pending", identity
    assert identity["blocking"] is True, identity
    assert identity["action"] == first_run_readiness.ACTION_SET_IDENTITY, identity
    assert identity["facts"]["missing_tax_number"] >= 1, identity
    assert "pharmacy_identity" in report["open_blocking"], report["open_blocking"]
    assert report["overall"] == "not_ready", report["overall"]


async def test_one_incomplete_branch_keeps_the_whole_device_unready(
    db_session: AsyncSession, branch: Branch
) -> None:
    """Every counter, not the first one somebody happened to fill in."""
    db_session.add(_full_settings(branch.id))
    second = await _a_branch(db_session)
    db_session.add(_full_settings(second.id, address=None))
    await db_session.commit()

    identity = _check(await first_run_readiness.build(db_session), "pharmacy_identity")
    assert identity["status"] == "pending", identity
    assert identity["facts"]["complete_branches"] == 1, identity
    assert identity["facts"]["branches"] >= 2, identity
    assert identity["facts"]["missing_address"] >= 1, identity


async def test_a_complete_identity_is_verified(db_session: AsyncSession, branch: Branch) -> None:
    """A branch that has all three is green, so this is a check and not a permanent complaint."""
    db_session.add(_full_settings(branch.id))
    await db_session.commit()

    identity = _check(await first_run_readiness.build(db_session), "pharmacy_identity")
    assert identity["status"] == "verified", identity
    assert identity["action"] is None, identity


async def test_a_tax_number_typed_in_arabic_digits_counts(
    db_session: AsyncSession, branch: Branch
) -> None:
    """The number a manager types on an Arabic keyboard is the number ETA issued.

    The same normalisation the settings route and the e-receipt path use, so a device cannot be
    told its own tax number is missing while the receipt prints it.
    """
    db_session.add(_full_settings(branch.id, tax_registration_no="١٢٣٤٥٦٧٨٩"))
    await db_session.commit()

    identity = _check(await first_run_readiness.build(db_session), "pharmacy_identity")
    assert identity["status"] == "verified", identity
