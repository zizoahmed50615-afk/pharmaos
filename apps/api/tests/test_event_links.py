"""The event foundation: one operation, every record it touched, readable from every side.

WHAT THESE PROVE, and why each one exists rather than one happy-path write:

* a single event is readable from the invoice, from the customer AND from the employee — the
  three questions the later phases ask, answered by one write;
* the approver is a LINK, not a sentence in metadata: an approval has to appear on the approver's
  own page, which a free-text field cannot do;
* the reason lives inside the hashed metadata, so the chain covers it;
* the links are append-only and cannot exist without their event (the database says so, not the
  service);
* the backfill gives rows written before the link table their links, and running it twice adds
  nothing;
* the window and the page bound the read, because "the whole chain" is a lifetime on a real
  pharmacy.

Every test here runs against the real PostgreSQL the suite is pointed at: the constraint being
proved is a database constraint.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import event_log, timeline_service
from pharmaos_api.timeutil import pharmacy_today

#: An action code that exists in the registry and is used by no product path, so these tests can
#: write events without pretending a sale happened.
PROBE_ACTION = "settings.changed"


async def _person(session: AsyncSession, *, role_code: str = "cashier") -> User:
    role = await session.execute(text("SELECT id FROM roles WHERE code = :c"), {"c": role_code})
    role_id = role.scalar_one_or_none()
    user = User(
        username=f"evt_{uuid.uuid4().hex[:8]}",
        full_name="موظف الحدث",
        password_hash=hash_password("T3st!passw0rd"),
        role_id=role_id,
    )
    session.add(user)
    await session.commit()
    return user


def _new_id() -> uuid.UUID:
    """A fresh document id.

    The links carry no foreign key to the documents on purpose (the ledger records events about
    things that may live in another module, and a hard FK per entity type would put every later
    phase's tables in this migration), so a fresh id is a valid subject. It is also the only
    hermetic choice: a real invoice from the fixture database already has events of its own, and a
    test that reused one would be asserting against whatever ran before it.
    """
    return uuid.uuid4()


async def test_one_operation_is_readable_from_every_side(db_session: AsyncSession) -> None:
    actor = await _person(db_session)
    customer_id = uuid.uuid4()
    invoice_id = _new_id()
    payment_id = uuid.uuid4()

    event_id = await event_log.record(
        db_session,
        PROBE_ACTION,
        actor=actor,
        entity=("invoice", invoice_id),
        links=[
            event_log.EventLink("customer", customer_id, "counterparty"),
            event_log.EventLink("payment", payment_id, "result"),
        ],
        metadata={"invoice_number": "INV-1", "total": "120.00", "currency_code": "EGP"},
    )
    await db_session.commit()

    by_invoice = await timeline_service.for_entity(db_session, "invoice", invoice_id)
    by_customer = await timeline_service.for_entity(db_session, "customer", customer_id)
    by_employee = await timeline_service.for_employee(db_session, actor.id)

    for page in (by_invoice, by_customer, by_employee):
        assert [entry["id"] for entry in page["entries"]] == [str(event_id)]

    entry = by_invoice["entries"][0]
    assert entry["action"] == PROBE_ACTION
    assert entry["role"] == "subject"
    assert entry["actor"]["id"] == str(actor.id)
    assert entry["amount"] == "120.00"
    assert entry["currency_code"] == "EGP"
    assert {(link["entity_type"], link["relation"]) for link in entry["links"]} == {
        ("invoice", "subject"),
        ("customer", "counterparty"),
        ("payment", "result"),
        ("employee", "actor"),
    }

    # The employee's own page reads the same row as something THEY did.
    assert by_employee["entries"][0]["role"] == "actor"
    # The contract fields every later phase reads: a source, a deterministic sequence that is not
    # the clock, and the subject in a person's words rather than a UUID.
    assert entry["source"] == "audit"
    assert isinstance(entry["sequence"], int)
    assert entry["subject_label"] == "INV-1"
    assert by_customer["entries"][0]["role"] == "counterparty"


async def test_the_approver_is_a_link_and_the_reason_is_on_the_hashed_row(
    db_session: AsyncSession,
) -> None:
    seller = await _person(db_session)
    manager = await _person(db_session, role_code="branch_manager")
    invoice_id = _new_id()

    await event_log.record(
        db_session,
        PROBE_ACTION,
        actor=seller,
        approved_by=manager,
        entity=("invoice", invoice_id),
        reason="customer changed their mind",
    )
    await db_session.commit()

    approved = await timeline_service.for_employee(db_session, manager.id)
    assert len(approved["entries"]) == 1
    entry = approved["entries"][0]
    assert entry["role"] == "approver"
    assert entry["approver"]["id"] == str(manager.id)
    assert entry["approver"]["username"] == manager.username
    assert entry["reason"] == "customer changed their mind"

    # The reason and the approver are inside the hashed metadata, so the chain covers them: an
    # edit to either breaks the chain, which is the whole reason they are not columns.
    row = (
        await db_session.execute(
            text(
                "SELECT metadata FROM audit_logs WHERE action = :a AND entity_id = :e "
                "ORDER BY created_at DESC"
            ),
            {"a": PROBE_ACTION, "e": invoice_id},
        )
    ).scalar_one()
    assert row["reason"] == "customer changed their mind"
    assert row["approved_by"] == str(manager.id)


async def test_the_chain_still_verifies_with_links_written(db_session: AsyncSession) -> None:
    actor = await _person(db_session)
    await event_log.record(db_session, PROBE_ACTION, actor=actor, entity=("invoice", uuid.uuid4()))
    await db_session.commit()
    problems = (await db_session.execute(text("SELECT * FROM audit_chain_verify()"))).all()
    assert problems == []


async def test_a_link_cannot_exist_without_its_event(db_session: AsyncSession) -> None:
    with pytest.raises(DBAPIError) as exc:
        await db_session.execute(
            text(
                "INSERT INTO audit_event_links (audit_id, entity_type, entity_id, relation) "
                "VALUES (:a, 'invoice', :e, 'subject')"
            ),
            {"a": uuid.uuid4(), "e": uuid.uuid4()},
        )
    await db_session.rollback()
    assert "audit_event_links" in str(exc.value)


async def test_links_are_append_only(db_session: AsyncSession) -> None:
    actor = await _person(db_session)
    await event_log.record(db_session, PROBE_ACTION, actor=actor, entity=("invoice", uuid.uuid4()))
    await db_session.commit()

    with pytest.raises(DBAPIError) as update_exc:
        await db_session.execute(text("UPDATE audit_event_links SET relation = 'subject'"))
    await db_session.rollback()
    assert "append-only" in str(update_exc.value)

    with pytest.raises(DBAPIError) as delete_exc:
        await db_session.execute(text("DELETE FROM audit_event_links"))
    await db_session.rollback()
    assert "append-only" in str(delete_exc.value)


def test_an_unknown_relation_or_entity_type_is_refused_before_the_write() -> None:
    with pytest.raises(ValueError):
        event_log.EventLink("invoice", uuid.uuid4(), "witness")
    with pytest.raises(ValueError):
        event_log.EventLink("Invoice Type", uuid.uuid4())


async def test_every_writer_gets_its_subject_and_actor_link_from_the_database(
    db_session: AsyncSession,
) -> None:
    """A writer that has never heard of this table still produces links.

    The tree has dozens of call sites on `audit_service.record`; a foundation that only linked the
    writers migrated to the helper would answer "everything that happened to this invoice" with the
    events somebody remembered to link. `return.created` wrote no return link at all, which is not
    a defect in `return.created` — it is the shape of a system where each writer remembers. The
    trigger means nobody has to.
    """
    actor = await _person(db_session)
    invoice_id = _new_id()
    await db_session.execute(
        text(
            "INSERT INTO audit_logs (action, actor_user_id, entity_type, entity_id, metadata) "
            "VALUES (:a, :u, 'invoice', :e, '{}'::jsonb)"
        ),
        {"a": PROBE_ACTION, "u": actor.id, "e": invoice_id},
    )
    await db_session.commit()

    links = (
        await db_session.execute(
            text(
                "SELECT l.entity_type, l.relation FROM audit_event_links l "
                "JOIN audit_logs a ON a.id = l.audit_id WHERE a.entity_id = :e "
                "ORDER BY l.relation"
            ),
            {"e": invoice_id},
        )
    ).all()
    assert [(row.entity_type, row.relation) for row in links] == [
        ("employee", "actor"),
        ("invoice", "subject"),
    ]


async def test_the_backfill_repairs_a_row_the_trigger_did_not_see(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    """The backfill exists for the rows already in a ledger: it inserts what is missing.

    A row written before the trigger existed (an upgraded device, a ledger restored from an older
    backup) has no links. The trigger is disabled here to reproduce exactly that row — the only way
    to write one, because the link table itself is append-only and cannot be cleared.
    """
    actor = await _person(db_session)
    invoice_id = _new_id()
    await owner_session.execute(
        text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_event_links_row")
    )
    await owner_session.commit()
    try:
        await db_session.execute(
            text(
                "INSERT INTO audit_logs (action, actor_user_id, entity_type, entity_id, metadata) "
                "VALUES (:a, :u, 'invoice', :e, '{}'::jsonb)"
            ),
            {"a": PROBE_ACTION, "u": actor.id, "e": invoice_id},
        )
        await db_session.commit()
        unlinked = (
            await db_session.execute(
                text(
                    "SELECT count(*) FROM audit_event_links l "
                    "JOIN audit_logs a ON a.id = l.audit_id WHERE a.entity_id = :e"
                ),
                {"e": invoice_id},
            )
        ).scalar_one()
        assert unlinked == 0
    finally:
        await owner_session.execute(
            text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_event_links_row")
        )
        await owner_session.commit()

    added = (await db_session.execute(text("SELECT audit_event_links_backfill()"))).scalar_one()
    assert added >= 2
    links = (
        await db_session.execute(
            text(
                "SELECT l.entity_type, l.relation FROM audit_event_links l "
                "JOIN audit_logs a ON a.id = l.audit_id WHERE a.entity_id = :e "
                "ORDER BY l.relation"
            ),
            {"e": invoice_id},
        )
    ).all()
    assert [(row.entity_type, row.relation) for row in links] == [
        ("employee", "actor"),
        ("invoice", "subject"),
    ]

    # Idempotent: the second call adds nothing, on any row.
    assert (await db_session.execute(text("SELECT audit_event_links_backfill()"))).scalar_one() == 0


async def test_events_written_in_one_transaction_keep_their_order(
    db_session: AsyncSession,
) -> None:
    """The ordering key is the sequence, not the timestamp.

    NOW() is the TRANSACTION clock, so rows written in one transaction share created_at to the
    microsecond; an order that leans on it is decided by a random UUID tiebreak, and a person's
    history comes back shuffled. This writes four events in one transaction and reads them back:
    newest first, in exactly the reverse of the order they were written.
    """
    actor = await _person(db_session)
    invoice_id = _new_id()
    written = []
    for _ in range(4):
        written.append(
            await event_log.record(
                db_session, PROBE_ACTION, actor=actor, entity=("invoice", invoice_id)
            )
        )
    await db_session.commit()

    page = await timeline_service.for_entity(db_session, "invoice", invoice_id)
    assert [entry["id"] for entry in page["entries"]] == [str(i) for i in reversed(written)]
    sequences = [entry["sequence"] for entry in page["entries"]]
    assert sequences == sorted(sequences, reverse=True)
    # One transaction, one clock reading: the timestamps do not decide this order.
    stamps = {entry["at"] for entry in page["entries"]}
    assert len(stamps) == 1


async def test_the_window_and_the_page_bound_the_read(db_session: AsyncSession) -> None:
    actor = await _person(db_session)
    invoice_id = _new_id()
    for _ in range(3):
        await event_log.record(
            db_session, PROBE_ACTION, actor=actor, entity=("invoice", invoice_id)
        )
    await db_session.commit()

    first = await timeline_service.for_entity(db_session, "invoice", invoice_id, limit=2)
    assert len(first["entries"]) == 2
    assert first["total"] == 3
    assert first["next_offset"] == 2

    second = await timeline_service.for_entity(
        db_session, "invoice", invoice_id, limit=2, offset=first["next_offset"]
    )
    assert len(second["entries"]) == 1
    assert second["next_offset"] is None
    assert {e["id"] for e in first["entries"]} & {e["id"] for e in second["entries"]} == set()

    # A window that ends before these rows were written contains none of them.
    #
    # TWO DAYS BACK, NOT ONE, and the reason is the defect this test was silently resting on: the
    # pharmacy's day and the UTC day disagree between 22:00 and 24:00 UTC, and in those two hours
    # "yesterday" in Cairo still contains the present moment - so a row written now is inside
    # yesterday's window and this assertion failed for the right reason at the wrong hour. Two days
    # back is before any row written now at every hour, which is what the sentence above claims.
    two_days_back = pharmacy_today() - dt.timedelta(days=2)
    empty = await timeline_service.for_entity(
        db_session, "invoice", invoice_id, date_from=two_days_back, date_to=two_days_back
    )
    assert empty["entries"] == []
    assert empty["total"] == 0
