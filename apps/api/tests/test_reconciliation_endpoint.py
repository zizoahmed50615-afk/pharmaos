"""The reconciliation gate as the screen will call it.

Two properties matter more than the happy path: a figure the pharmacy did not
supply must block the sign-off rather than pass as zero, and our side must be
the totals the run stored rather than today's reading of a database that has
been selling since.
"""

import json
import uuid

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.anyio


async def _job(db_session, totals: dict[str, object]) -> uuid.UUID:
    row = (
        await db_session.execute(
            text(
                "INSERT INTO catalog_import_jobs"
                " (file_name, stored_path, file_sha256, status, counts, import_totals)"
                " VALUES ('open.xlsx', '/tmp/open.xlsx', :sha, 'succeeded', '{}'::jsonb,"
                " CAST(:t AS JSONB)) RETURNING id"
            ).bindparams(sha=uuid.uuid4().hex * 2, t=json.dumps(totals))
        )
    ).scalar_one()
    await db_session.commit()
    return row


async def _auth(client, seeded_user) -> dict[str, str]:
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert login.status_code == 200, login.text
    return {"x-csrf-token": login.json()["data"]["csrf_token"]}


TOTALS = {
    "rows": 100,
    "created": 90,
    "linked": 10,
    "rejected": 0,
    "without_barcode": 80,
    "stock_at_cost": "50000.00",
    "barcode_conflicts": 0,
    "shelf_dropped": 0,
    "expired_rows": 2,
    "expired_stock_at_cost": "400.00",
    "items": 90,
    "reject_reasons": {},
}


FIGURES = {
    "stock_at_cost": "50000.00",
    "customer_debt": "0",
    "supplier_debt": "0",
    "item_count": "90",
    "expired_stock_at_cost": "400.00",
}


def _snapshot() -> dict[str, object]:
    return {
        **TOTALS,
        "opening_snapshot": {
            "branch_id": str(uuid.uuid4()),
            "stock_at_cost": "50000.00",
            "customer_debt": "0.00",
            "supplier_debt": "0.00",
        },
    }


def _url(job_id: uuid.UUID) -> str:
    return f"/api/v1/catalog/workbook-imports/{job_id}/reconciliation"


async def _preview(client, url, headers, theirs):
    response = await client.post(url, json={"preview": True, "theirs": theirs}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_a_required_export_figure_cannot_be_waived(client, db_session, seeded_user):
    url = _url(await _job(db_session, _snapshot()))
    headers = await _auth(client, seeded_user)
    figures = {key: value for key, value in FIGURES.items() if key != "stock_at_cost"}
    data = await _preview(client, url, headers, figures)
    stock = next(line for line in data["lines"] if line["key"] == "stock_at_cost")
    assert stock["ours"] == "50000.00"
    assert stock["theirs"] is None and stock["difference"] is None
    assert stock["declaration_status"] == "missing_from_export"
    refused = await client.post(
        url,
        json={
            "theirs": figures,
            "snapshot_revision": data["snapshot_revision"],
            "acknowledged_unanswered": ["stock_at_cost"],
        },
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {
        "reason": "figures_unanswered",
        "categories": ["stock_at_cost"],
        "lines": [stock],
    }
    assert (await client.get(url, headers=headers)).json()["data"]["signed_off_at"] is None


@pytest.mark.parametrize(
    ("category", "figure", "difference"),
    [("stock_at_cost", "49950.00", "50.00"), ("customer_debt", "0.01", "-0.01")],
)
async def test_required_mismatch_is_shown_and_refuses_sign_off(
    client, db_session, seeded_user, category, figure, difference
):
    url = _url(await _job(db_session, _snapshot()))
    headers = await _auth(client, seeded_user)
    figures = {**FIGURES, category: figure}
    data = await _preview(client, url, headers, figures)
    line = next(line for line in data["lines"] if line["key"] == category)
    assert line["difference"] == difference and line["balanced"] is False
    assert data["signed_off_at"] is None
    refused = await client.post(
        url,
        json={"theirs": figures, "snapshot_revision": data["snapshot_revision"]},
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {
        "reason": "required_figures_mismatch",
        "categories": [category],
        "lines": [line],
    }
    saved = (await client.get(url, headers=headers)).json()["data"]
    assert saved["signed_off_at"] is None and not any(line["theirs"] for line in saved["lines"])


@pytest.mark.parametrize("figure", ["NaN", "Infinity", "صفر", "0.001"])
async def test_invalid_customer_figure_is_not_zero_and_cannot_be_waived(
    client, db_session, seeded_user, figure
):
    url = _url(await _job(db_session, _snapshot()))
    headers = await _auth(client, seeded_user)
    figures = {**FIGURES, "customer_debt": figure}
    data = await _preview(client, url, headers, figures)
    line = next(line for line in data["lines"] if line["key"] == "customer_debt")
    assert line["declaration_status"] == "unreadable" and line["difference"] is None
    refused = await client.post(
        url,
        json={
            "theirs": figures,
            "snapshot_revision": data["snapshot_revision"],
            "acknowledged_unanswered": ["customer_debt"],
        },
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["categories"] == ["customer_debt"]


async def test_exact_zero_is_a_figure_and_optional_waiver_remains(client, db_session, seeded_user):
    url = _url(await _job(db_session, _snapshot()))
    headers = await _auth(client, seeded_user)
    figures = {key: value for key, value in FIGURES.items() if key != "expired_stock_at_cost"}
    data = await _preview(client, url, headers, figures)
    customer = next(line for line in data["lines"] if line["key"] == "customer_debt")
    assert customer["declaration_status"] == "provided" and customer["balanced"] is True
    signed = await client.post(
        url,
        json={
            "theirs": figures,
            "snapshot_revision": data["snapshot_revision"],
            "acknowledged_unanswered": ["expired_stock_at_cost"],
        },
        headers=headers,
    )
    assert signed.status_code == 200, signed.text
    body = signed.json()["data"]
    assert body["signed_off_at"] and body["acknowledged_unanswered"] == ["expired_stock_at_cost"]
    assert (await client.get(url, headers=headers)).json()["data"] == body


async def test_catalogue_only_upload_cannot_sign_off(client, db_session, seeded_user):
    url = _url(await _job(db_session, TOTALS))
    headers = await _auth(client, seeded_user)
    data = await _preview(client, url, headers, FIGURES)
    assert data["snapshot_revision"] is None
    assert set(data["opening_figures_missing"]) == {"stock_at_cost", "customer_debt"}
    assert next(line for line in data["lines"] if line["key"] == "stock_at_cost")["ours"] is None
    response = await client.post(url, json={"theirs": FIGURES}, headers=headers)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "opening_snapshot_missing"


async def test_changed_snapshot_requires_a_new_preview_even_if_amounts_match(
    client, db_session, seeded_user
):
    totals = _snapshot()
    job_id = await _job(db_session, totals)
    url = _url(job_id)
    headers = await _auth(client, seeded_user)
    data = await _preview(client, url, headers, FIGURES)
    totals["rows"] = 101
    await db_session.execute(
        text(
            "UPDATE catalog_import_jobs SET import_totals = CAST(:t AS JSONB) WHERE id = :j"
        ).bindparams(t=json.dumps(totals), j=job_id)
    )
    await db_session.commit()
    refused = await client.post(
        url,
        json={"theirs": FIGURES, "snapshot_revision": data["snapshot_revision"]},
        headers=headers,
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["reason"] == "opening_snapshot_changed"
    current = await _preview(client, url, headers, FIGURES)
    assert current["snapshot_revision"] != data["snapshot_revision"]
    signed = await client.post(
        url,
        json={"theirs": FIGURES, "snapshot_revision": current["snapshot_revision"]},
        headers=headers,
    )
    assert signed.status_code == 200, signed.text
