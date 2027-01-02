"""F-004: gap-free serialised numbering + idempotent sale retries."""

import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.timeutil import pharmacy_today
from tests.drawer_support import open_drawer_for_username
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_pos_api import _make_pos_med, _stock_tablets, branch, cashier  # noqa: F401


async def test_retry_with_same_key_returns_original_invoice(
    client: httpx.AsyncClient, db_session: AsyncSession, branch, cashier  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api), cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    # A sale belongs to an open drawer (17 Dec): the seller's, before they sell.
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "5"}
        ],
        "idempotency_key": f"idem-{uuid.uuid4().hex}",
    }
    first = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=body)
    second = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=body)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["data"]["invoice_id"] == second.json()["data"]["invoice_id"]
    sold = (
        await db_session.execute(
            text("SELECT count(*) FROM invoices WHERE branch_id=:b"), {"b": branch.id}
        )
    ).scalar_one()
    assert sold == 1
    stock = (
        await db_session.execute(
            text("SELECT sum(quantity) FROM medication_batches WHERE branch_id=:b"),
            {"b": branch.id},
        )
    ).scalar_one()
    assert stock == 95  # deducted once, not twice


async def test_sales_without_a_key_are_refused_and_with_one_are_numbered(
    client: httpx.AsyncClient, db_session: AsyncSession, branch, cashier  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api), cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The contract changed on 2026-12-11: a sale must carry a key.

    Without one there is no invoice and no number to compare, so the old
    "distinct numbers without a key" check becomes "refused without a key" plus
    "distinct numbers with three different keys".
    """
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    # A sale belongs to an open drawer (17 Dec): the seller's, before they sell.
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "1"}
        ],
    }
    refused = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=body)
    assert refused.status_code == 400, refused.text
    assert refused.json()["error"]["code"] == "E-IDM-001"
    sold = (
        await db_session.execute(
            text("SELECT count(*) FROM invoices WHERE branch_id=:b"), {"b": branch.id}
        )
    ).scalar_one()
    assert sold == 0

    nums = []
    for _ in range(3):
        r = await client.post(
            "/api/v1/pos/sale",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"num-{uuid.uuid4().hex}"},
            json=body,
        )
        assert r.status_code == 200, r.text
        nums.append(r.json()["data"]["invoice_number"])
    assert len(set(nums)) == 3
    assert nums == sorted(nums)


async def test_same_key_with_different_sale_is_rejected(
    client: httpx.AsyncClient, db_session: AsyncSession, branch, cashier  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api), cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    # A sale belongs to an open drawer (17 Dec): the seller's, before they sell.
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    key = f"idem-{uuid.uuid4().hex}"
    base = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "5"}
        ],
        "idempotency_key": key,
    }
    first = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=base)
    assert first.status_code == 200, first.text
    changed = {**base, "lines": [{**base["lines"][0], "quantity": "6"}]}
    second = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": csrf}, json=changed)
    assert second.status_code == 409, second.text


async def test_same_key_is_scoped_to_cashier(
    client: httpx.AsyncClient, db_session: AsyncSession, branch, cashier  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api), cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    first_user = await _seed_role_user(db_session, "cashier", branch.id)
    second_user = await _seed_role_user(db_session, "cashier", branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "5"}
        ],
        "idempotency_key": f"idem-{uuid.uuid4().hex}",
    }

    # Each seller rings on their own drawer: two cashiers, two sessions, which is
    # what makes this test about the KEY being scoped and not about the drawer.
    await open_drawer_for_username(db_session, first_user, branch.id)
    await open_drawer_for_username(db_session, second_user, branch.id)
    first_csrf = await _login(client, first_user)
    first = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": first_csrf}, json=body)
    assert first.status_code == 200, first.text
    second_csrf = await _login(client, second_user)
    second = await client.post("/api/v1/pos/sale", headers={"X-CSRF-Token": second_csrf}, json=body)
    assert second.status_code == 200, second.text
    assert first.json()["data"]["invoice_id"] != second.json()["data"]["invoice_id"]


async def test_every_document_kind_can_be_allocated_by_the_one_numbering_function(
    db_session: AsyncSession, branch, monkeypatch: pytest.MonkeyPatch  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """Every KIND can be allocated by the one function - and nothing mints a number by hand.

    THE NAME THIS TEST USED TO CARRY CLAIMED MORE THAN IT PROVED: "every document number IS
    allocated" is an invariant, while the body showed that every kind CAN be, and that three
    helpers delegate. A service minting its own EXPENSE or SUPPLIER_PAYMENT number would have
    passed it. The invariant is now its own test, immediately below, as a static scan.

    This replaces a test that asserted each helper's SOURCE contained
    `pg_advisory_xact_lock`. That was a claim about one implementation's
    mechanism: it passed for three copies that each counted rows — which is the
    defect — and it would fail for a helper that delegated correctly. Behaviour is
    what matters: every document number is allocated by services/numbering.py,
    for the branch it belongs to, from that branch-day counter.
    """
    from pharmaos_api.services import (
        numbering,
        purchase_service,
        return_service,
        sales_service,
    )

    calls: list[tuple[str, uuid.UUID]] = []
    real = numbering.next_number

    async def recorder(session, *, branch_id, doc_type, day=None):  # type: ignore[no-untyped-def]
        calls.append((doc_type, branch_id))
        return await real(session, branch_id=branch_id, doc_type=doc_type, day=day)

    monkeypatch.setattr(numbering, "next_number", recorder)
    numbers = [
        await return_service._next_return_number(db_session, branch.id),
        await purchase_service._next_po_number(db_session, branch.id),
        # The invoice number's day is the invoice's recorded day, so the sale path
        # passes it in; the other two still read it from the clock.
        await sales_service._next_invoice_number(db_session, branch.id, pharmacy_today()),
    ]
    await db_session.commit()

    helper_calls = list(calls)

    # EVERY KIND THE MAP DECLARES, not the three that happened to have helpers. The test said
    # "every document number" and checked three, which is the defect it exists to catch: EXPENSE,
    # CASH_MOVEMENT and SUPPLIER_PAYMENT - the three Part 5's own row 5.2 names - were never
    # allocated by a proof at all.
    allocated: dict[str, str] = {}
    for doc_type in sorted(numbering._SOURCES):
        allocated[doc_type] = await numbering.next_number(
            db_session, branch_id=branch.id, doc_type=doc_type
        )
    await db_session.commit()
    today = pharmacy_today().strftime("%Y%m%d")
    for doc_type, number in allocated.items():
        prefix = numbering._SOURCES[doc_type][0]
        assert number.startswith(f"{prefix}-{today}-"), (doc_type, number)
    assert set(allocated) == set(numbering._SOURCES)
    assert [doc_type for doc_type, _ in helper_calls] == [
        numbering.RETURN,
        numbering.PURCHASE_ORDER,
        numbering.INVOICE,
    ]
    assert all(branch_id == branch.id for _, branch_id in calls)
    today = pharmacy_today().strftime("%Y%m%d")
    assert numbers == [
        f"RET-{today}-0001",
        f"PO-{today}-0001",
        f"INV-{today}-0001",
    ]


async def test_a_deleted_invoice_never_reissues_its_number(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    owner_session: AsyncSession,
    branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
    cashier,  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The 409 loop, at the level that caused it.

    count(*)+1 measured the table, so a hard delete of a MIDDLE invoice left the
    numbers 0001 and 0003 with a count of 2 — the next sale computed 0003, the
    unique index refused it, and the retry computed 0003 again for the rest of the
    day. The counter does not go backwards, so the number after a delete is the
    number after the last one issued.
    """
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "1"}
        ],
    }
    issued = []
    for _ in range(3):
        r = await client.post(
            "/api/v1/pos/sale",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"del-{uuid.uuid4().hex}"},
            json=body,
        )
        assert r.status_code == 200, r.text
        issued.append(r.json()["data"]["invoice_number"])
    today = issued[0].rsplit("-", 1)[0]
    assert issued == [f"{today}-0001", f"{today}-0002", f"{today}-0003"]

    # The MIDDLE one: a hard delete (restore, support fix, a device rebuild that
    # drops the tail of a day) — the case count(*)+1 could not survive.
    middle = (
        await db_session.execute(
            text("SELECT id FROM invoices WHERE branch_id=:b AND invoice_number=:n"),
            {"b": branch.id, "n": f"{today}-0002"},
        )
    ).scalar_one()
    # A completed invoice's lines are immutable by trigger (20261212000400), which
    # is right — so the row cannot be deleted the ordinary way. A restore CAN drop
    # it: pg_restore --disable-triggers is what "a restore that drops an invoice"
    # actually is. This is that, narrowed to one row.
    # OWNER CONNECTION, deliberately (2026-12-21): this block IS a restore that
    # drops an invoice - SET session_replication_role is superuser-only and the
    # deletes need the owner's rights, which is the situation being modelled. The
    # product's own sales and reads stay on db_session (app_user).
    await owner_session.execute(text("SET session_replication_role = replica"))
    # Every row that names this invoice, found through the FK catalog rather than
    # from a list in this test: a table added later is covered without an edit
    # here, and a child row left behind would be an orphan that breaks the next
    # pg_dump/pg_restore of this database (it did, once: 33 orphan payments).
    referencing = (
        await owner_session.execute(
            text(
                "SELECT c.conrelid::regclass::text AS tbl, a.attname AS col "
                "FROM pg_constraint c "
                "JOIN LATERAL unnest(c.conkey) AS k(attnum) ON true "
                "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum "
                "WHERE c.confrelid = 'invoices'::regclass AND c.contype = 'f'"
            )
        )
    ).all()
    for table, column in referencing:
        # The noqa sits on the line carrying the f-string, which is the line ruff flags. black split
        # this call and left the suppression on the closing paren, where it suppressed nothing.
        stmt = f"DELETE FROM {table} WHERE {column} = :i"  # noqa: S608 - probe SQL, fixed tables
        await owner_session.execute(text(stmt), {"i": middle})
    await owner_session.execute(text("DELETE FROM invoices WHERE id=:i"), {"i": middle})
    await owner_session.execute(text("SET session_replication_role = origin"))
    await owner_session.commit()

    fourth = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"del-{uuid.uuid4().hex}"},
        json=body,
    )
    assert fourth.status_code == 200, fourth.text
    assert fourth.json()["data"]["invoice_number"] == f"{today}-0004"


async def test_a_stale_counter_recovers_instead_of_a_409_loop(
    client: httpx.AsyncClient, db_session: AsyncSession, branch, cashier  # type: ignore[no-untyped-def]  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_pos_api), cashier (from tests.test_pos_api); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """A counter behind the rows is a recoverable state, not a dead till.

    This is what a restored backup or a lost counter row looks like: the counter
    says 0001 while the table already holds 0002. The insert collides once, the
    numbering module moves the counter past what the table holds, and the sale goes
    through with 0003. Before, the answer was 409 plus "retry", and the retry
    recomputed the same number.
    """
    seller = await _seed_role_user(db_session, "cashier", branch.id)
    csrf = await _login(client, seller)
    await open_drawer_for_username(db_session, seller, branch.id)
    ids = await _make_pos_med(db_session)
    await _stock_tablets(db_session, branch.id, ids["med_id"], 100)
    body = {
        "branch_id": str(branch.id),
        "lines": [
            {"medication_id": ids["med_id"], "packaging_id": ids["tablet_id"], "quantity": "1"}
        ],
    }
    for _ in range(2):
        r = await client.post(
            "/api/v1/pos/sale",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"stale-{uuid.uuid4().hex}"},
            json=body,
        )
        assert r.status_code == 200, r.text
    today = r.json()["data"]["invoice_number"].rsplit("-", 1)[0]

    # The counter now believes only 0001 has been issued.
    await db_session.execute(
        text(
            "UPDATE document_number_counters SET last_value = 1 "
            "WHERE branch_id = :b AND doc_type = 'invoice'"
        ),
        {"b": branch.id},
    )
    await db_session.commit()

    third = await client.post(
        "/api/v1/pos/sale",
        headers={"X-CSRF-Token": csrf, "Idempotency-Key": f"stale-{uuid.uuid4().hex}"},
        json=body,
    )
    assert third.status_code == 200, third.text
    assert third.json()["data"]["invoice_number"] == f"{today}-0003"
    sold = (
        await db_session.execute(
            text("SELECT count(*) FROM invoices WHERE branch_id=:b"), {"b": branch.id}
        )
    ).scalar_one()
    assert sold == 3


def _services_that_build_a_number_by_hand() -> list[str]:
    """The source scan, in a plain function: a test coroutine must not walk the filesystem.

    ASYNC240 is right about this and the answer is not a noqa - a blocking directory walk inside a
    coroutine blocks the loop the rest of the suite is sharing. The scan itself is synchronous work
    and belongs outside the async boundary.
    """
    import re
    from pathlib import Path

    services = Path(__file__).resolve().parents[1] / "src" / "pharmaos_api" / "services"
    prefixes = ("INV", "RET", "PO", "RX", "TRF", "RCP", "EXP", "CM", "SP", "CXL")
    pattern = re.compile(r'f"\s*(?:' + "|".join(prefixes) + r")-\{")
    return [
        f"{path.name}:{i}"
        for path in sorted(services.glob("*.py"))
        if path.name != "numbering.py"
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]


async def test_no_service_builds_a_document_number_by_hand() -> None:
    """The invariant the previous test's old name claimed: one allocator, and only one.

    A document number is `PREFIX-YYYYMMDD-NNNN` and it comes from `numbering.next_number`, which
    is what makes it unique per branch-day under concurrency. A service that formatted its own
    would look right in every single-threaded test and collide in a pharmacy with two tills.
    """
    offenders = _services_that_build_a_number_by_hand()
    assert offenders == [], f"a document number is built by hand in {offenders}"
