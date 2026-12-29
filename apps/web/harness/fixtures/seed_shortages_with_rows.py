#!/usr/bin/env python3
"""Scenario seed: shortages.with_rows

The shortages list has only ever drawn empty on this device. This creates exactly the world it
needs: two shortage requests, one a walk-in asking for a drug the branch does not stock, one a
request tied to a catalogue item, so the list has a row of each kind and the table can be read.

Seeded through the API, never the UI. Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_shortages_with_rows.py'

Teardown: PATCH each created shortage to status 'cancelled' - the row stays, as the product
intends, but it leaves the open list. The script prints the ids it made so a teardown can name them.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api import client, rows_of  # noqa: E402

KEY = "fixture-shortages-with-rows"


def main():
    api = client()
    if not api.ok:
        print("seed: no usable session - see the CSRF note in CAPTURE-PLAN.md")
        return 1

    status, branches = api.call("GET", "/inventory/branches")
    rows = rows_of(branches)
    if not rows:
        print("seed: no branch on this device")
        return 1
    branch = rows[0]["id"]

    status, meds = api.call("GET", "/medications?limit=5")
    med = rows_of(meds)
    med_id = med[0]["id"] if med else None

    made = []
    wanted = [
        {
            "kind": "market",
            "source": "customer_request",
            "medication_id": None,
            "name_text": "أوجمنتين ١ غرام أقراص",
            "qty_needed": "2",
            "customer_name": "عميل نقدي",
            "customer_phone": "01000000001",
            "notes": "طلب من العميل عند الزيارة",
        },
        {
            "kind": "pharmacy",
            "source": "manual",
            "medication_id": med_id,
            "name_text": None,
            "qty_needed": "10",
            "customer_name": None,
            "customer_phone": None,
            "notes": None,
        },
    ]
    for body in wanted:
        status, out = api.call("POST", "/shortages", {"branch_id": branch, **body})
        data = out.get("data") if isinstance(out, dict) else None
        if status in (200, 201):
            made.append((data or {}).get("id"))
            print(f"seed: shortage {(data or {}).get('id')} {body['kind']}/{body['source']}")
        else:
            print(f"seed: shortage {body['kind']} -> HTTP {status} {json.dumps(out)[:300]}")
    print("seed: created " + json.dumps(made))
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
