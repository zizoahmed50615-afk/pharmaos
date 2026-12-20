#!/usr/bin/env python3
"""Scenario seed: purchases.with_rows

The purchases list has only ever drawn empty on this device. This creates exactly the world it
needs: one supplier, one order left in draft and one order taken all the way to received, so the
list carries two different statuses and the table can be read.

Seeded through the API, never the UI. Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_purchases_with_rows.py'

A drug created straight through POST /medications has no packaging level and cannot be ordered, so
this seed walks the medication list and takes the first one that can actually be ordered. If none
can, it says so and stops rather than ordering a drug the product cannot use.

Teardown: the received order cannot be un-received through the API (it moved stock and posted a
bill). The draft can be cancelled. The script prints the ids it made.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api import client, rows_of  # noqa: E402


def main():
    api = client()
    if not api.ok:
        print("seed: no usable session - see the CSRF note in CAPTURE-PLAN.md")
        return 1

    status, branches = api.call("GET", "/inventory/branches")
    branches = rows_of(branches)
    if not branches:
        print("seed: no branch on this device")
        return 1
    branch = branches[0]["id"]

    status, meds = api.call("GET", "/medications?limit=5")
    meds = rows_of(meds)
    if not meds:
        print("seed: no medication to order")
        return 1
    # A drug is only orderable once it has a packaging level, and not every row on this device
    # has one (a medication created straight through the API has none). Take the first drug that
    # can actually be ordered rather than the first drug in the list.
    med = None
    packaging = None
    for candidate in meds:
        status, detail = api.call("GET", f"/medications/{candidate['id']}")
        data = detail.get("data") if isinstance(detail.get("data"), dict) else detail
        levels = (data or {}).get("packaging") or []
        sellable = [p for p in levels if p.get("is_sellable")] or levels
        if sellable:
            med, packaging = candidate, sellable[0]["id"]
            break
    if med is None:
        print("seed: no medication on this device has a packaging level - nothing can be ordered")
        return 1

    status, supplier = api.call(
        "POST",
        "/purchases/suppliers",
        {"name": "شركة النيل للأدوية", "phone": "0223456789", "payment_terms": "30 يوم"},
    )
    sup = (supplier.get("data") if isinstance(supplier.get("data"), dict) else supplier) or {}
    if status not in (200, 201) or not sup.get("id"):
        print(f"seed: supplier -> HTTP {status} {json.dumps(supplier)[:300]}")
        return 1

    made = []
    for label, qty in (("draft", "12"), ("received", "24")):
        status, order = api.call(
            "POST",
            "/purchases/orders",
            {
                "branch_id": branch,
                "supplier_id": sup["id"],
                "notes": f"طلب تجريبي - {label}",
                "lines": [
                    {
                        "medication_id": med["id"],
                        "packaging_id": packaging,
                        "qty_ordered": qty,
                        "unit_cost": "10.5000",
                    }
                ],
            },
        )
        body = (order.get("data") if isinstance(order.get("data"), dict) else order) or {}
        if status not in (200, 201) or not body.get("id"):
            print(f"seed: order {label} -> HTTP {status} {json.dumps(order)[:300]}")
            continue
        po = body["id"]
        made.append((label, po))
        print(f"seed: order {label} {body.get('po_number') or po}")
        if label != "received":
            continue
        # Take it all the way: submit, approve, receive - the only way to reach the received state.
        for step, payload in (("submit", None), ("approve", None)):
            status, out = api.call("POST", f"/purchases/orders/{po}/{step}", payload)
            if status not in (200, 201):
                print(f"seed: {step} {po} -> HTTP {status} {json.dumps(out)[:200]}")
        items = body.get("items") or (out.get("data") or {}).get("items") or []
        if not items:
            status, fresh = api.call("GET", f"/purchases/orders/{po}")
            fresh_body = (fresh.get("data") if isinstance(fresh.get("data"), dict) else fresh) or {}
            items = fresh_body.get("items") or []
        if not items:
            print(f"seed: received order {po} has no items to receive")
            continue
        status, out = api.call(
            "POST",
            f"/purchases/orders/{po}/receive",
            {
                "receipts": [
                    {
                        "purchase_item_id": items[0]["id"],
                        "batch_number": "PO-FIX-1",
                        "expiry_date": "2028-09-30",
                        "quantity": "24",
                    }
                ],
                "idempotency_key": "fixture-purchases-receive-v1",
            },
        )
        if status not in (200, 201):
            print(f"seed: receive {po} -> HTTP {status} {json.dumps(out)[:300]}")

    print("seed: created " + json.dumps(made))
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
