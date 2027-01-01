"""The manager override, against a real database and a real sale.

The unit tests in `test_ddi_override.py` pin the three refusals. What they cannot pin is the
ordering the feature exists for: the audit row that names the failed check is written **before**
the sale completes, and the sale cannot complete without the grant. So this file drives the whole
thing through the API:

1. a sale with no grant is refused (`E-DDI-001`) - the control, not a bypass;
2. a manager's own credentials mint a grant, and the audit row exists at that moment, while no
   sale exists yet;
3. that grant buys exactly one sale, on the basket it named;
4. a grant minted for one basket cannot be spent on another;
5. the cashier who needs the override cannot grant it to themselves.

A test that grants, sells, and then checks that both rows exist proves the happy path. The claims
here are about ordering and binding, which is why steps 2 and 4 read the database between the two
requests rather than at the end.
"""

import hashlib
import uuid

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import tests.test_ddi_flow as ddi_flow
from pharmaos_api.config import get_settings
from pharmaos_api.models import Branch, Invoice
from tests.test_ddi_flow import (  # the seeding helpers, so the two files cannot drift apart
    _login,
    _seed_med_with_ingredient,
    _seed_user,
    branch,  # noqa: F401 - imported so pytest can resolve the fixture by name
)


@pytest.mark.asyncio
async def test_the_audit_row_lands_before_the_sale_and_the_sale_needs_it(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_ddi_flow); the import is how pytest gets it, the name here is how the test asks for it
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "ddi_dataset_dir", ddi_flow.DATASET_DIR)
    monkeypatch.setattr(get_settings(), "ddi_test_mode", False)

    cashier, cashier_pw = await _seed_user(db_session, "cashier", branch.id)
    manager, manager_pw = await _seed_user(db_session, "branch_manager", branch.id)
    csrf = await _login(client, cashier.username, cashier_pw)

    from tests.drawer_support import open_drawer

    await open_drawer(db_session, cashier, branch.id)
    headers = {"X-CSRF-Token": csrf}

    med1, pkg1 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Glucophage",
        ingredient_id="ing_rxcui_6809",
        ingredient_name="metformin",
    )
    med2, pkg2 = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Topamax",
        ingredient_id="ing_rxcui_38404",
        ingredient_name="topiramate",
    )
    basket = [
        {"medication_id": str(med1.id), "packaging_id": str(pkg1.id), "quantity": "1"},
        {"medication_id": str(med2.id), "packaging_id": str(pkg2.id), "quantity": "1"},
    ]
    sale_body = {
        "branch_id": str(branch.id),
        "lines": basket,
        "payment_method": "cash",
        "tendered": "200",
    }
    failure = "E-SYS-001: the interaction service did not answer"

    async def _sales() -> int:
        return int(
            (
                await db_session.execute(
                    select(func.count()).select_from(Invoice).where(Invoice.branch_id == branch.id)
                )
            ).scalar_one()
        )

    # 1. NO GRANT, NO SALE. The whole feature is this line: a failed check that cannot run leaves
    # the till with no route forward except a person.
    r_no_grant = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json=sale_body,
    )
    assert r_no_grant.status_code == 409, r_no_grant.text
    assert r_no_grant.json()["error"]["code"] == "E-DDI-001"
    assert await _sales() == 0

    # 2. A manager's credentials mint the grant. The cashier is the session user; the manager is
    # the approver, and the server is the only thing that checks the password.
    r_grant = await client.post(
        "/api/v1/pos/ddi-override",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "basket_items": basket,
            "failure": failure,
            "approver_username": manager.username,
            "approver_password": manager_pw,
        },
    )
    assert r_grant.status_code == 200, r_grant.text
    grant = r_grant.json()["data"]
    token = grant["token"]
    assert grant["failure"] == failure

    # 3. THE AUDIT ROW IS ALREADY THERE, AND THE SALE IS NOT. This is the ordering claim: read the
    # database between the two requests, in a fresh transaction, so what is asserted is committed
    # state and not a pending write in the test's own session.
    # Raw rows, not ORM objects: after a commit every mapped instance is expired, and reading an
    # expired attribute is a lazy load, which is IO in a place an async test cannot await.
    await db_session.commit()
    audit = (
        (
            await db_session.execute(
                text(
                    "select id, event_type, actor_id, delegate_id, payload, fingerprint, invoice_id, "  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
                    "created_at from ddi_audit_log "
                    "where event_type = 'DDI_OVERRIDE_GRANTED' and branch_id = :branch"
                ),
                {"branch": branch.id},
            )
        )
        .mappings()
        .all()
    )
    assert len(audit) == 1, [r["event_type"] for r in audit]
    row = audit[0]
    assert (
        row["actor_id"] == cashier.id
    ), "the row names the cashier who could not complete the sale"
    assert row["delegate_id"] == manager.id, "and the manager who granted it"
    assert row["payload"]["failure"] == failure, "the row names the check that failed"
    assert row["payload"]["granted_by"] == manager.username
    assert row[
        "fingerprint"
    ], "the row is bound to a basket, or the token could be spent on another"
    assert row["invoice_id"] is None, "the grant was recorded before any sale existed"
    assert await _sales() == 0, "no sale completed before the grant was recorded"

    # 4. THE GRANT BUYS ONE SALE, ON THE BASKET IT NAMED. A different quantity is a different
    # basket, and the token must not stretch to cover it.
    mutated = [
        {"medication_id": str(med1.id), "packaging_id": str(pkg1.id), "quantity": "2"},
        {"medication_id": str(med2.id), "packaging_id": str(pkg2.id), "quantity": "1"},
    ]
    r_mutated = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={**sale_body, "lines": mutated, "ddi_ack_token": token},
    )
    assert r_mutated.status_code == 409, r_mutated.text
    assert r_mutated.json()["error"]["code"] == "E-DDI-002"
    assert await _sales() == 0

    r_sale = await client.post(
        "/api/v1/pos/sale",
        headers={**headers, "Idempotency-Key": f"test-{uuid.uuid4().hex}"},
        json={**sale_body, "ddi_ack_token": token},
    )
    assert r_sale.status_code == 200, r_sale.text
    assert await _sales() == 1

    # 5. THE ROW NOW POINTS AT THE SALE IT ALLOWED, AND ITS TIME PRECEDES IT. `invoice_id` is set
    # when the token is spent, so the row written at step 2 is the same row that now names the sale.
    # 5. THE GRANT WAS SPENT, NOT DUPLICATED. `ddi_audit_log` is append-only, so the grant row can
    # never be updated with the invoice it allowed - the link lives on the token, which is the row
    # the sale consumed. A second grant row would mean the sale minted its own permission.
    await db_session.commit()
    rows = (
        (
            await db_session.execute(
                text(
                    "select id, invoice_id from ddi_audit_log "
                    "where event_type = 'DDI_OVERRIDE_GRANTED' and branch_id = :branch"
                ),
                {"branch": branch.id},
            )
        )
        .mappings()
        .all()
    )
    assert len(rows) == 1, "the sale wrote a second grant row"
    assert rows[0]["id"] == row["id"]
    spent_token = (
        (
            await db_session.execute(
                text(
                    "select consumed_invoice_id, consumed_at, issued_by, kind from ddi_ack_tokens "
                    "where token_hash = :h"
                ),
                {"h": hashlib.sha256(token.encode("utf-8")).hexdigest()},
            )
        )
        .mappings()
        .one()
    )
    assert spent_token["kind"] == "check_skipped"
    assert spent_token["issued_by"] == manager.id
    assert spent_token["consumed_invoice_id"] is not None, "the grant was not the one the sale used"
    invoice = (
        (
            await db_session.execute(
                text("select created_at from invoices where id = :id"),
                {"id": spent_token["consumed_invoice_id"]},
            )
        )
        .mappings()
        .one()
    )
    assert invoice["created_at"] >= row["created_at"], "the sale precedes the grant it spent"


@pytest.mark.asyncio
async def test_a_cashier_cannot_grant_their_own_override_through_the_api(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    branch: Branch,  # noqa: F811 - parameter shadows the pytest fixture branch (from tests.test_ddi_flow); the import is how pytest gets it, the name here is how the test asks for it
) -> None:
    cashier, cashier_pw = await _seed_user(db_session, "cashier", branch.id)
    csrf = await _login(client, cashier.username, cashier_pw)
    headers = {"X-CSRF-Token": csrf}

    med, pkg = await _seed_med_with_ingredient(
        db_session,
        branch_id=branch.id,
        name="Glucophage",
        ingredient_id="ing_rxcui_6809",
        ingredient_name="metformin",
    )
    r = await client.post(
        "/api/v1/pos/ddi-override",
        headers=headers,
        json={
            "branch_id": str(branch.id),
            "basket_items": [
                {"medication_id": str(med.id), "packaging_id": str(pkg.id), "quantity": "1"}
            ],
            "failure": "the interaction service did not answer",
            "approver_username": cashier.username,
            "approver_password": cashier_pw,
        },
    )
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "E-DDI-003"
    await db_session.commit()
    rows = (
        await db_session.execute(
            text(
                "select 1 from ddi_audit_log "
                "where event_type = 'DDI_OVERRIDE_GRANTED' and branch_id = :branch"
            ),
            {"branch": branch.id},
        )
    ).all()
    assert rows == [], "a refused grant must not leave an audit row claiming one was made"
