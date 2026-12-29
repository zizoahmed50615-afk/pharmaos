#!/usr/bin/env python3
"""Scenario seed: returns.not_exchangeable

E-EXC-001 is raised for two reasons and this seed produces the first: the invoice was paid with a
credit tender, so an exchange has no settled money to work with (exchange_service.py:170-172).

Nothing is faked in the database. The sale is created through POST /pos/sales with
`payments: [{method: 'credit'}]`, which is the same call the counter makes, so the refusal the screen
shows is the refusal a pharmacy would meet.

Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_credit_sale.py 2>&1 | tail -8'

It writes the invoice number to /tmp/credit_invoice.txt so the next shoot can look it up in the
returns screen. Teardown: the invoice and its payment are ordinary rows; soft-delete the invoice or
restore the device from backup.
"""
import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api import client, rows_of  # noqa: E402

OUT = "/tmp/credit_invoice.txt"


def main():
    api = client()
    if not api.ok:
        print("seed: no usable session - see the CSRF note in CAPTURE-PLAN.md")
        return 1

    branches = rows_of(api.call("GET", "/inventory/branches")[1])
    if not branches:
        print("seed: no branch")
        return 1
    branch = branches[0]["id"]

    # A line that can actually be sold: stock on hand in this branch.
    status, inv = api.call("GET", f"/inventory?branch_id={branch}&limit=50")
    rows = rows_of(inv)
    pick = None
    for row in rows:
        # The row shape is InventoryRowData: cached_quantity, not on_hand. Reading a field that
        # is not there made every row look empty and the seed stopped with "nothing is in
        # stock" while the device had stock - a fixture bug that reads like a device fact.
        on_hand = row.get("cached_quantity") or 0
        if float(on_hand) > 0 and row.get("medication_id"):
            pick = row
            break
    if pick is None:
        print("seed: nothing is in stock, so there is nothing to sell")
        return 1

    med_id = pick["medication_id"]
    detail = api.call("GET", f"/medications/{med_id}")[1]
    data = detail.get("data") if isinstance(detail.get("data"), dict) else detail
    levels = (data or {}).get("packaging") or []
    sellable = [p for p in levels if p.get("is_sellable")] or levels
    if not sellable:
        print("seed: that medication has no packaging level")
        return 1
    packaging = sellable[0]["id"]

    # A credit sale belongs to a customer: the debt has to have a name on it.
    status, custs = api.call("GET", "/customers?limit=5")
    customers = rows_of(custs)
    customer_id = customers[0]["id"] if customers else None
    if customer_id is None:
        status, made = api.call(
            "POST", "/customers", {"name": "عميل آجل للاختبار", "phone": "01099990001"}
        )
        customer_id = ((made.get("data") or {}) if isinstance(made, dict) else {}).get("id")
        print(f"seed: customer -> HTTP {status} {customer_id}")
        if customer_id is None:
            print(json.dumps(made)[:300])
            return 1

    # Credit is refused for a customer with no agreed limit (E-CRD-002, receivables_service.py:
    # 117 - credit_limit NULL means credit is not allowed), so the limit is set through the
    # product's own endpoint before the sale.
    status, limit_out = api.call(
        "PUT", f"/customers/{customer_id}/credit-limit", {"credit_limit": "500.00"}
    )
    print(f"seed: credit limit -> HTTP {status}")
    if status not in (200, 201):
        print("seed: refusal ->", json.dumps(limit_out)[:400])
        return 1

    body = {
        "branch_id": branch,
        "lines": [
            {
                "medication_id": med_id,
                "packaging_id": packaging,
                "quantity": "1",
            }
        ],
        "payments": [{"method": "credit"}],
        "customer_id": customer_id,
        "idempotency_key": f"credit-fixture-{uuid.uuid4()}",
    }
    status, out = api.call("POST", "/pos/sale", body)
    payload = (out.get("data") or {}) if isinstance(out, dict) else {}
    number = payload.get("invoice_number")
    print(f"seed: credit sale -> HTTP {status} {number}")
    if status not in (200, 201) or not number:
        print("seed: refusal ->", json.dumps(out)[:500])
        return 1
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(number)
    print(f"seed: invoice written to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
