#!/usr/bin/env python3
"""Scenario seed: pos.expired_batch

A batch past its expiry with stock still on hand, so scanning that drug at the counter meets the
refusal the counter is supposed to make. The copy under test is errors.E-STK-002:
'التشغيلة منتهية الصلاحية أو محجورة، فمش ممكن تستلمها ولا تبيعها.'

The API will not RECEIVE a batch dated in the past (that is the rule working), so the batch is
received legitimately and then dated back in the database. That is deliberate: the state a pharmacy
actually meets is a batch that was fine when it arrived, and is not fine now.

Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_expired_batch.py'

Teardown: the batch is a real batch; delete it by number, or restore the device from backup.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api import client, rows_of  # noqa: E402

BATCH = "EXP-FIX-1"
# The rehearsal PostgreSQL data directory. The default below is the sandbox path the capture
# harness has always used; on any other machine set PHARMAOS_REHEARSAL_PGDATA to that machine's
# data directory instead of editing this file.
SOCK = os.environ.get("PHARMAOS_REHEARSAL_PGDATA", "/home/sandbox/pharmaos-rehearsal/pgdata")


def psql(statement):
    return subprocess.run(
        ["psql", "-h", SOCK, "-U", "postgres", "-d", "pharmaos", "-At", "-c", statement],
        capture_output=True,
        text=True,
    ).stdout.strip()


def main():
    api = client()
    if not api.ok:
        print("seed: no usable session")
        return 1

    branches = rows_of(api.call("GET", "/inventory/branches")[1])
    if not branches:
        print("seed: no branch")
        return 1
    branch = branches[0]["id"]

    meds = rows_of(api.call("GET", "/medications?limit=10")[1])
    picked = None
    for candidate in meds:
        detail = api.call("GET", f"/medications/{candidate['id']}")[1]
        data = detail.get("data") if isinstance(detail.get("data"), dict) else detail
        levels = (data or {}).get("packaging") or []
        sellable = [p for p in levels if p.get("is_sellable")] or levels
        if sellable:
            picked = (candidate, sellable[0]["id"])
            break
    if picked is None:
        print("seed: no sellable medication")
        return 1
    med, packaging = picked

    status, out = api.call(
        "POST",
        "/inventory/receive",
        {
            "branch_id": branch,
            "medication_id": med["id"],
            "packaging_id": packaging,
            "batch_number": BATCH,
            "expiry_date": "2028-12-31",
            "quantity": 25,
            "purchase_price": "9.0000",
            "selling_price": "19.50",
        },
    )
    print(f"seed: receive {BATCH} -> HTTP {status}")
    if status not in (200, 201):
        print(json.dumps(out)[:300])
        return 1

    # Date it back so the batch is expired with stock on hand - the state a pharmacy actually meets.
    moved = psql(
        "UPDATE medication_batches SET expiry_date = current_date - 30 "
        f"WHERE batch_number = '{BATCH}' RETURNING id, expiry_date, quantity"
    )
    print("seed: dated back ->", moved)
    print(f"seed: scan '{med['trade_name_ar']}' at the counter to meet the refusal")
    return 0


if __name__ == "__main__":
    sys.exit(main())
