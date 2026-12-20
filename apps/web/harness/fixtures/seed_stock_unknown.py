#!/usr/bin/env python3
"""Scenario seed: pos.stock_unknown

A drug the branch has never stocked. The POS fetches stock for the ids in the cart; a medication with
no inventory row at all comes back absent rather than zero, and absent is not zero - it is "not
verified", and the screen has to say so rather than block the sale or stay silent. This seed creates
that drug with a packaging level and deliberately never receives it.

Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_stock_unknown.py'

Teardown: soft-delete the medication it prints, or restore the device from backup.
"""
import json
import os
import subprocess
import sys
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _api import client, rows_of  # noqa: E402

BATCH = "NEVER-STOCKED-1"
# The rehearsal PostgreSQL data directory. The default below is the sandbox path the capture
# harness has always used; on any other machine set PHARMAOS_REHEARSAL_PGDATA to that machine's
# data directory instead of editing this file.
SOCK = os.environ.get("PHARMAOS_REHEARSAL_PGDATA", "/home/sandbox/pharmaos-rehearsal/pgdata")
# A name that appears nowhere else, so the POS live search returns exactly this drug and the
# cashier's Enter picks it and nothing else.
NAME_AR = "كلاريثروميسين اختبار بلا رصيد ٢٥٠"
NAME_EN = "Clarithromycin never-stocked fixture 250"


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

    print("seed: this drug is deliberately NEVER stocked - no batch is received, so the POS")
    print("seed: cannot resolve its stock and the unknown-stock state is the only one it can draw")
    return 0


if __name__ == "__main__":
    sys.exit(main())
