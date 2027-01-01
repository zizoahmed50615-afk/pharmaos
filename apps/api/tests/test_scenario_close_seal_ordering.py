"""The seal written at drawer close, through the route, in the order it has to happen.

The trail meets the money at exactly one seam: the moment a drawer closes. Three things
have to be true there, and none of them was pinned through HTTP before:

1. The seal the Z report prints COVERS THE CLOSE'S OWN ENTRY. Chain positions are
   assigned at commit (20261217001200), so a seal taken after the close's audit row is
   enqueued would otherwise cover the chain WITHOUT it — the close itself would sit
   outside its own seal, and deleting that row would be invisible. The anchor forces the
   pending appends first for exactly this reason; this test reads the position back.
2. The seal that prints is the seal the ledger holds. A seal computed at read time could
   agree with the screen and disagree with the anchor row.
3. The seal is written INSIDE the close's transaction. If the close fails after the seal
   is taken, there must be no seal and no entry: an anchor for a drawer that never closed
   is a statement about a day that did not happen, and it is exactly the statement a
   truncated ledger would later be measured against.
"""

import contextlib
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch
from tests.test_alerts_m6 import _login, _seed_role_user
from tests.test_cashier_m10 import branch  # noqa: F401
from tests.test_pos_draft_api import _till

OPEN_URL = "/api/v1/cashier/sessions/open"


def _close_url(session_id: str) -> str:
    return f"/api/v1/cashier/sessions/{session_id}/close"


def _report_url(session_id: str) -> str:
    return f"/api/v1/cashier/sessions/{session_id}/report"


@pytest.fixture(autouse=True)
def _memberships_are_explicit(strict_branches: None) -> None:
    """Run under the REAL branch rule, and state the memberships each test needs.

    Under the compatibility shim every new user holds every branch, so the cashier's own
    drawer and a stranger's drawer are indistinguishable. Same fixture as
    `test_cashier_m10.py`, for the same reason.
    """


@contextlib.asynccontextmanager
async def _client_that_reports_500():
    """A client that turns an unhandled exception into the 500 the device sees."""
    from pharmaos_api.main import create_app

    app = create_app(license_scheduler=False)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def _close_row(db: AsyncSession, session_id: str) -> tuple | None:
    return (
        await db.execute(
            text(
                "SELECT chain_seq, row_hash FROM audit_logs "
                "WHERE action = 'cash_session.closed' AND entity_id = CAST(:s AS uuid) "
                "ORDER BY chain_seq DESC"
            ).bindparams(s=session_id)
        )
    ).first()


async def _anchor_count(db: AsyncSession, session_id: str) -> int:
    return (
        await db.execute(
            text(
                "SELECT count(*) FROM audit_chain_anchors WHERE cash_session_id = CAST(:s AS uuid)"
            ).bindparams(s=session_id)
        )
    ).scalar_one()


async def _open_drawer(client: httpx.AsyncClient, db_session: AsyncSession, branch_id) -> tuple:
    # THE COUNTER THIS REQUEST COMES FROM HAS TO BELONG TO THE BRANCH IT NAMES.
    #
    # The till is resolved from the request's own address, never from the body, so a drawer is
    # opened on whatever counter is registered at this address. In a suite that shares one
    # database, that row may have been left pointing at another test's branch - and then the open
    # is refused with "Unknown till for this branch", which is the PRODUCT being right: a till
    # belongs to one branch. The test owns its counter here rather than inheriting one.
    await _till(db_session, await db_session.get(Branch, branch_id))
    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch_id))
    opened = await client.post(
        OPEN_URL,
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(branch_id), "opening_float": "75.00"},
    )
    assert opened.status_code == 200, opened.text
    return csrf, opened.json()["data"]["id"]


async def test_the_seal_covers_the_close_it_was_taken_for(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_cashier_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The position on the Z report is the close's own entry, not the one before it."""
    csrf, session_id = await _open_drawer(client, db_session, branch.id)
    closed = await client.post(
        _close_url(session_id),
        headers={"X-CSRF-Token": csrf},
        json={"counted_cash": "75.00"},
    )
    assert closed.status_code == 200, closed.text

    # The report carries the seal and is gated on `cashier.view_cash`, which the cashier
    # does not hold: the person who counts the drawer is not the person who reads the Z.
    await _login(client, await _seed_role_user(db_session, "branch_manager", branch.id))
    report = await client.get(_report_url(session_id))
    assert report.status_code == 200, report.text
    seal = report.json()["data"]["audit_seal"]
    assert seal is not None, "a closed drawer must print a seal"

    row = await _close_row(db_session, session_id)
    assert row is not None, "the close wrote no audit entry"
    chain_seq, row_hash = int(row[0]), str(row[1])

    # (1) THE SEAL COVERS THE CLOSE. If the anchor had been taken before the close's own
    # append got its position, this would be one lower and the entry above would sit
    # outside the seal - deletable without the anchor noticing.
    assert seal["chain_seq"] == chain_seq, (
        "the seal does not cover the close's own entry:"
        f" sealed {seal['chain_seq']}, close at {chain_seq}"
    )
    # (2) The seal that prints is the seal the ledger holds.
    assert seal["row_hash"] == row_hash

    # And the anchor row in the database is the one the report printed.
    anchor = (
        await db_session.execute(
            text(
                "SELECT chain_seq, row_hash, reason FROM audit_chain_anchors "
                "WHERE cash_session_id = CAST(:s AS uuid)"
            ).bindparams(s=session_id)
        )
    ).all()
    assert [(int(a[0]), str(a[1])) for a in anchor] == [(chain_seq, row_hash)]
    assert str(anchor[0][2]) == "session_close"


async def test_deleting_the_sealed_close_entry_is_named_by_the_anchor_check(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_cashier_m10); the import is how pytest gets it, the name here is how the test asks for it
    owner_session: AsyncSession,
) -> None:
    """The tail cut the chain alone cannot see, on a REAL close rather than a probe row.

    A shorter ledger verifies clean on its own. What contradicts it is the anchor, and the
    anchor only helps if it covers the row that was cut - which is the point of the test
    above. This one takes the newest row (the close's own entry, sealed at close time),
    deletes it the way an owner with the trigger off would, and asks the anchor check.
    """
    csrf, session_id = await _open_drawer(client, db_session, branch.id)
    closed = await client.post(
        _close_url(session_id),
        headers={"X-CSRF-Token": csrf},
        json={"counted_cash": "75.00"},
    )
    assert closed.status_code == 200, closed.text

    row = await _close_row(db_session, session_id)
    assert row is not None
    sealed_seq = int(row[0])
    head = (await owner_session.execute(text("SELECT max(chain_seq) FROM audit_logs"))).scalar_one()
    assert int(head) == sealed_seq, "another row landed after the close; the case needs the tail"

    # Rolled back: this database is shared with the rest of the suite.
    await owner_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
    await owner_session.execute(text("ALTER TABLE audit_event_links DISABLE TRIGGER USER"))
    await owner_session.execute(
        text(
            "DELETE FROM audit_event_links WHERE audit_id IN ("
            "  SELECT id FROM audit_logs WHERE chain_seq = :s)"
        ).bindparams(s=sealed_seq)
    )
    await owner_session.execute(
        text("DELETE FROM audit_logs WHERE chain_seq = :s").bindparams(s=sealed_seq)
    )
    await owner_session.execute(text("ALTER TABLE audit_event_links ENABLE TRIGGER USER"))
    await owner_session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER USER"))

    problems = (
        await owner_session.execute(
            text("SELECT chain_seq, problem FROM audit_chain_anchor_check()")
        )
    ).all()
    mine = [p for p in problems if int(p[0]) == sealed_seq]
    assert mine, f"deleting the sealed close entry was not named by the anchor check: {problems}"
    # EITHER branch may fire, and both are the finding: the ledger's head is now below a
    # sealed position ("tail truncated"), or the row at that position is gone
    # ("sealed row changed"). Measured: with the truncation branch removed, the second
    # branch still names the position - so pinning one branch's wording would pin a path
    # rather than the guarantee.
    assert "tail truncated" in str(mine[0][1]) or "sealed row changed" in str(mine[0][1])
    await owner_session.rollback()


async def test_a_close_that_fails_leaves_no_seal_and_no_entry(
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_cashier_m10); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The seal is inside the close's transaction, not a commit of its own.

    The failure is planted after the seal is taken (the anchor file append, which runs
    after the seal row and before the commit). A close that answers 500 must leave the
    drawer OPEN, with no `cash_session.closed` entry and no anchor - an anchor for a
    drawer that never closed is a claim about a day that did not happen, and it is what a
    later truncation would be measured against.

    The positive control at the end is the same drawer, the same route, no planted
    failure: the seal and the entry appear. Without it this test would also pass on a
    close path that never sealed anything.
    """
    from pharmaos_api.services import anchor_log_service

    real_append = anchor_log_service.append

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("planted failure after the seal, before the commit")

    async with _client_that_reports_500() as client:
        csrf, session_id = await _open_drawer(client, db_session, branch.id)

        monkeypatch.setattr(anchor_log_service, "append", boom)
        failed = await client.post(
            _close_url(session_id),
            headers={"X-CSRF-Token": csrf},
            json={"counted_cash": "75.00"},
        )
        assert failed.status_code >= 500, failed.text

        status = (
            await db_session.execute(
                text("SELECT status FROM cash_sessions WHERE id = CAST(:s AS uuid)").bindparams(
                    s=session_id
                )
            )
        ).scalar_one()
        assert status == "open", "a close that answered 500 left the drawer closed"
        assert (
            await _close_row(db_session, session_id) is None
        ), "a close that answered 500 left an entry saying the drawer closed"
        assert (
            await _anchor_count(db_session, session_id) == 0
        ), "a close that answered 500 left an anchor sealing a close that did not happen"

        # Positive control: the same drawer, the same route, no planted failure.
        monkeypatch.setattr(anchor_log_service, "append", real_append)
        again = await client.post(
            _close_url(session_id),
            headers={"X-CSRF-Token": csrf},
            json={"counted_cash": "75.00"},
        )
        assert again.status_code == 200, again.text

    assert await _close_row(db_session, session_id) is not None
    assert await _anchor_count(db_session, session_id) == 1


async def test_a_till_from_another_branch_cannot_open_a_drawer_here(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_cashier_m10); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    """The refusal the tests above depend on, asserted on its own.

    The drawer is opened on the counter registered at this request's address, and a till belongs
    to exactly one branch. So when that counter belongs to another branch, the open is refused
    with E-VAL-001 rather than merged into a drawer for a branch the till is not in. Without this
    test the tests above could pass for the wrong reason: a suite that happened to leave the
    address pointing at their own branch would never exercise the mismatch.
    """
    other = Branch(name=f"فرع آخر {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(other)
    await db_session.commit()
    await _till(db_session, other)

    csrf = await _login(client, await _seed_role_user(db_session, "cashier", branch.id))
    refused = await client.post(
        OPEN_URL,
        headers={"X-CSRF-Token": csrf},
        json={"branch_id": str(branch.id), "opening_float": "0.00"},
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "E-VAL-001"
    assert "Unknown till for this branch" in refused.json()["error"]["message"]
