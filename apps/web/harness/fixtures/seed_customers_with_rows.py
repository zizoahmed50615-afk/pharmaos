#!/usr/bin/env python3
"""Scenario seed: customers.with_rows

The customers list had only ever drawn empty on this device, which makes the two empty states
indistinguishable: "no customers yet" and "this search matched nobody" both show zero rows, so a
frame proves nothing about which branch ran. This creates the smallest world where the difference
is visible - one customer whose name matches a search and one whose name does not - so the
filtered state and the cleared state can each be read from pixels.

Seeded through the API, never the UI. Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_customers_with_rows.py'

Teardown: DELETE /customers/<id> for each printed id.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api import client  # noqa: E402

KEY = "fixture-customers-with-rows"

# One name that the search term "سيف" matches and one that it does not, so the filter has
# something to keep and something to drop.
WANTED = [
    {"name": "سيف الدين محمود", "phone": "01012345678"},
    {"name": "منى عبد الرحمن", "phone": "01198765432"},
]


def main():
    api = client()
    if not api.ok:
        print("seed: no usable session - see the CSRF note in CAPTURE-PLAN.md")
        return 1

    made = []
    for body in WANTED:
        status, out = api.call("POST", "/customers", body)
        data = out.get("data") if isinstance(out, dict) else None
        if status in (200, 201):
            made.append((data or {}).get("id"))
            print(f"seed: customer {(data or {}).get('id')} {body['name']}")
        else:
            print(f"seed: customer {body['name']} HTTP {status} {out}")
    print(f"seed: {KEY} made {len(made)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
