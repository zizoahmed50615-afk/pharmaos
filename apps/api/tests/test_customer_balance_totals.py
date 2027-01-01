"""The balance on a customer's page is the whole ledger, not the page of it that is shown.

The profile answers two different questions with two different limits, and it used to answer
both with one: the LISTS are capped at PROFILE_SECTION_LIMIT so the page stays a glance at a
counter, and the BALANCE was computed by adding up that same capped list. A customer with 130
ledger entries therefore had a balance made of 100 of them - and because the newest rows come
first, the entries it dropped were the OLDEST, which is exactly the debt a pharmacy chases.

The number is load-bearing: `available_credit` is the credit limit minus it, the credit-limit
check on a new credit sale reads the ledger's own sum, and the statement screen shows that
sum. Two figures for one fact, disagreeing by however much history the customer has.

These tests assert the two facts separately - the list is still a page, the total is still the
total - because a fix that uncapped the list would pass the first assertion and break the
reason the cap exists.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# THE SLOTS ARE 41-43, NOT 31-33. _p() draws from one per-process _RUN shared by every
# module that imports it, so a slot is a global name: test_customer_profile already uses
# slots 31 and 32, and two files asking for slot 32 build the SAME phone number. The second
# customer is then refused with E-CUS-001 "a customer with this phone or national ID already
# exists", which reads like a product
# duplicate check firing and is one module colliding with another (24 Dec 2026, two red tests).
from tests.test_customer_profile import (  # noqa: F401  (fixtures)
    _branch_id,
    _h,
    _make_customer,
    _p,
    _seller_id,
    admin,
)

#: More than PROFILE_SECTION_LIMIT (100), so the page and the total cannot be the same number.
ENTRIES = 130


async def _ledger_entries(
    db_session: AsyncSession,
    *,
    branch: uuid.UUID,
    customer_id: uuid.UUID,
    count: int,
    amount: str,
) -> None:
    """`count` collections of `amount`, written straight into the append-only ledger.

    A collection needs no document: it is money taken against the account. That is what makes
    it the right shape for a test about the SUM - the rows are real ledger rows, not a fixture
    that bypasses the table's own constraints (chk_ledger_entry_sign still applies, and every
    amount here is negative because a collection is money arriving).
    """
    await db_session.execute(
        text(
            "INSERT INTO customer_ledger_entries "
            "(branch_id, customer_id, entry_type, business_day, amount, method, note) "
            "SELECT :branch, :customer, 'collection', CURRENT_DATE, :amount, 'cash', 'test' "
            "FROM generate_series(1, :n)"
        ),
        {
            "branch": branch,
            "customer": customer_id,
            "amount": amount,
            "n": count,
        },
    )
    await db_session.commit()


async def test_the_balance_is_the_whole_ledger_while_the_list_stays_a_page(
    admin,  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_customer_profile); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """130 collections of 1.00 is a balance of -130.00, not the -100.00 the page adds up."""
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(41))
    branch = await _branch_id(db_session)
    await _ledger_entries(
        db_session,
        branch=branch,
        customer_id=uuid.UUID(customer["id"]),
        count=ENTRIES,
        amount="-1.00",
    )

    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert profile["account"]["balance"] == "-130.00"
    # The list is still capped: a page that grows with a ten-year customer is the thing the
    # cap exists to prevent, and it is not what this fix changes.
    assert len(profile["ledger"]) == 100


async def test_the_store_credit_balance_is_the_whole_ledger_too(
    admin,  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_customer_profile); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """Store credit is money the pharmacy holds: a balance of the newest 100 rows spends wrong."""
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(42))
    branch = await _branch_id(db_session)
    seller = await _seller_id(db_session)
    invoice_id = uuid.uuid4()
    await db_session.execute(
        text(
            "INSERT INTO invoices (id, branch_id, invoice_number, business_day, currency_code, "
            "subtotal, total, payment_method, customer_id, created_at, created_by) "
            "VALUES (:id, :branch, :number, CURRENT_DATE, 'EGP', 0.00, 0.00, 'store_credit', "
            "        :customer, NOW(), :seller)"
        ),
        {
            "id": invoice_id,
            "branch": branch,
            "number": f"INV-SC-{uuid.uuid4().hex[:8]}",
            "customer": uuid.UUID(customer["id"]),
            "seller": seller,
        },
    )
    await db_session.execute(
        text(
            "INSERT INTO customer_store_credit_entries "
            "(branch_id, customer_id, entry_type, amount, invoice_id) "
            "SELECT :branch, :customer, 'spend', -1.00, :invoice "
            "FROM generate_series(1, :n)"
        ),
        {
            "branch": branch,
            "customer": uuid.UUID(customer["id"]),
            "invoice": invoice_id,
            "n": ENTRIES,
        },
    )
    await db_session.commit()

    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert profile["account"]["store_credit_balance"] == "-130.00"
    assert len(profile["store_credit"]) == 100


async def test_an_erased_customer_still_owes_what_they_owed(
    admin,  # noqa: F811 - parameter shadows the pytest fixture admin (from tests.test_customer_profile); the import is how pytest gets it, the name here is how the test asks for it
    db_session: AsyncSession,
) -> None:
    """Erasing a person removes who they are, not the money on their account.

    The erased branch of the profile answered 0.00 for every account, which reads as "owes
    nothing" on the one page a manager would open to check. The ledger sum is not an
    identifier, so it survives the erasure like the invoices do.
    """
    client, csrf = admin
    customer = await _make_customer(client, csrf, phone=_p(43))
    branch = await _branch_id(db_session)
    await _ledger_entries(
        db_session, branch=branch, customer_id=uuid.UUID(customer["id"]), count=1, amount="-120.00"
    )
    erased = await client.post(
        f"/api/v1/subjects/{customer['subject_id']}/erasure",
        json={"channel": "in_person"},
        headers=_h(csrf),
    )
    assert erased.status_code == 200, erased.text

    profile = (await client.get(f"/api/v1/customers/{customer['id']}/profile")).json()["data"]
    assert profile["is_anonymised"] is True
    assert profile["account"]["balance"] == "-120.00"
