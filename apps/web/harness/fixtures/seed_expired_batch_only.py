#!/usr/bin/env python3
"""Scenario seed: pos.expired_batch_only

The other half of the expiry rule. seed_expired_batch.py gives a drug an expired batch AND a valid
one, so FEFO passes the expired batch over and the line sells - the rule working. This seed gives a
drug ONE batch, expired, with stock on hand, so the refusal is the only outcome the counter can
produce. A rule with only its failure case captured is half a rule, and so is one with only its
happy path.

The drug is created here rather than picked off the shelf, because "its only batch is expired"
cannot be true of a drug that already has stock in the rehearsal device.

Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_expired_batch_only.py'

Teardown: soft-delete the medication it prints, or restore the device from backup.
"""
import json
import os
import subprocess
import sys
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api import client, rows_of  # noqa: E402

BATCH = "ONLY-EXP-1"
# The rehearsal PostgreSQL data directory. The default below is the sandbox path the capture
# harness has always used; on any other machine set PHARMAOS_REHEARSAL_PGDATA to that machine's
# data directory instead of editing this file.
SOCK = os.environ.get("PHARMAOS_REHEARSAL_PGDATA", "/home/sandbox/pharmaos-rehearsal/pgdata")
# A name that appears nowhere else, so the POS live search returns exactly this drug and the
# cashier's Enter picks it and nothing else.
NAME_AR = "كلاريثروميسين اختبار الانتهاء فقط ٢٥٠"
NAME_EN = "Clarithromycin expiry-only fixture 250"


def psql(statement):
    return subprocess.run(
        ["psql", "-h", SOCK, "-U", "postgres", "-d", "pharmaos", "-At", "-c", statement],
        capture_output=True,
        text=True,
    ).stdout.strip()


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

    # A drug already made by an earlier run is reused, so re-shooting does not pile up copies.
    # The term is Arabic: a raw non-ASCII string in a request line raises before it is sent.
    status, found = api.call("GET", "/medications?search=" + quote(NAME_AR.split()[0]) + "&limit=20")
    med = None
    for row in rows_of(found):
        if (row.get("trade_name_ar") or "") == NAME_AR:
            med = row
            break
    if med is None:
        status, out = api.call(
            "POST",
            "/medications",
            {
                "trade_name": NAME_EN,
                "trade_name_ar": NAME_AR,
                "scientific_name": "Clarithromycin",
                "manufacturer": "Expiry Fixture Labs",
            },
        )
        med = (out.get("data") or {}) if isinstance(out, dict) else {}
        print(f"seed: medication -> HTTP {status} {(med or {}).get('id')}")
        if status not in (200, 201):
            print(json.dumps(out)[:300])
            return 1
    else:
        print(f"seed: medication reused {med['id']}")

    # A drug is only receivable once it has a packaging level.
    status, units = api.call("GET", "/catalog/units")
    unit_rows = rows_of(units)
    unit_id = unit_rows[0]["id"] if unit_rows else None
    if unit_id is None:
        print("seed: no unit of measure on this device")
        return 1

    detail = api.call("GET", f"/medications/{med['id']}")[1]
    data = detail.get("data") if isinstance(detail.get("data"), dict) else detail
    levels = (data or {}).get("packaging") or []
    if not levels:
        status, out = api.call(
            "PUT",
            f"/medications/{med['id']}/packaging",
            {
                "price_source": "manual",
                "levels": [
                    {
                        "level": 1,
                        "unit_id": unit_id,
                        "name_ar": "علبة",
                        "qty_in_parent": None,
                        "selling_price": "42.00",
                        "is_sellable": True,
                        "is_default_sale": True,
                    }
                ],
            },
        )
        print(f"seed: packaging -> HTTP {status}")
        if status not in (200, 201):
            print(json.dumps(out)[:300])
            return 1
        levels = rows_of(out)

    packaging = levels[0]["id"]
    status, out = api.call(
        "POST",
        "/inventory/receive",
        {
            "branch_id": branch,
            "medication_id": med["id"],
            "packaging_id": packaging,
            "batch_number": BATCH,
            "expiry_date": "2028-12-31",
            "quantity": 12,
            "purchase_price": "20.0000",
            "selling_price": "42.00",
        },
    )
    print(f"seed: receive {BATCH} -> HTTP {status}")
    if status not in (200, 201):
        print(json.dumps(out)[:300])
        return 1

    # Date it back AFTER receiving: the API refuses a batch that arrives already expired, which is
    # the rule working. The state a pharmacy meets is a batch that was fine when it came in.
    moved = psql(
        "UPDATE medication_batches SET expiry_date = current_date - 45 "
        f"WHERE batch_number = '{BATCH}' RETURNING id, expiry_date, quantity"
    )
    print("seed: dated back ->", moved)
    # Nothing else may be on hand for this drug, or the seed has not produced its own state.
    others = psql(
        "SELECT count(*) FROM medication_batches b JOIN medications m ON m.id = b.medication_id "
        f"WHERE m.trade_name_ar = '{NAME_AR}' AND b.batch_number <> '{BATCH}' AND b.quantity > 0"
    )
    print("seed: other batches with stock for this drug ->", others)
    print(f"seed: search '{NAME_AR}' at the counter to meet the refusal")
    return 0


if __name__ == "__main__":
    sys.exit(main())
