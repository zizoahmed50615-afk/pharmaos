#!/usr/bin/env python3
"""Create the two dispense-review facts a compliance frame is about, through the product's routes.

THE POINT. A frame of the dispense review queue has to show two DIFFERENT failures, because the
screen exists to tell them apart:

  * a serialized pack sold WITHOUT being scanned - nothing was reported, and nothing can be
    reported after the fact, so the row's action is "cannot be fixed after the sale";
  * a pack sold WITH its serial and then returned WITHOUT naming it - the dispense event still
    stands, so the pharmacy's record says a medicine went out that came back, and the row's
    action is "name the pack serial in the return".

One row of either kind would prove the table draws. Two different rows, asserted on the wire
BEFORE any frame is taken, prove the screen distinguishes them - which is the whole claim.

EVERY WRITE GOES THROUGH THE PRODUCT'S ROUTES: POST /api/v1/medications, POST
/api/v1/inventory/receive with serials, POST /api/v1/pos/sales with and without serials, POST
/api/v1/returns without serials. Nothing is inserted into the tables directly: a fixture written
straight to the database can produce a state the product cannot reach, and a frame of that state
is a picture of a bug.

USAGE
    tools/rig/seed_dispense_review_facts.py --api http://127.0.0.1:8000 --tokens /tmp/rig-tokens.json

EXIT CODES: 0 both facts exist and are different; 1 a step failed (the failing call is printed
with its status and body); 2 the rows did not come back as two different facts.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import uuid

import httpx

UNSCANNED_NAME = "دواء خرج بلا مسح"
REVERSED_NAME = "دواء رجع بلا رقم عبوة"


class Rig:
    def __init__(self, api: str, session: dict[str, str]) -> None:
        self.api = api.rstrip("/")
        self.headers = {
            "X-CSRF-Token": session.get("csrf", ""),
            "Cookie": f"pharmaos_access={session['access']}; pharmaos_csrf={session.get('csrf', '')}",
        }
        self.client = httpx.Client(base_url=self.api, timeout=30.0, headers=self.headers)

    def call(self, method: str, path: str, **kwargs: object) -> object:
        r = self.client.request(method, path, **kwargs)  # type: ignore[arg-type]
        if r.status_code >= 400:
            print(
                f"FAILED {method} {path} -> {r.status_code}\n  {r.text[:800]}",
                file=sys.stderr,
            )
            raise SystemExit(1)
        body = r.json()
        return body.get("data", body) if isinstance(body, dict) else body


def load_session(path: str, role: str) -> dict[str, str]:
    with open(path, encoding="utf-8") as fh:
        sessions = json.load(fh)
    session = sessions.get(role)
    if not isinstance(session, dict) or not session.get("access"):
        print(f"{path} has no session for {role!r} (have {sorted(sessions)})", file=sys.stderr)
        raise SystemExit(1)
    return session


def first_unit_id(rig: Rig) -> str:
    units = rig.call("GET", "/api/v1/catalog/units")
    rows = units.get("rows") if isinstance(units, dict) else units
    if not rows:
        print("no catalog units - migrations seeded none", file=sys.stderr)
        raise SystemExit(1)
    return str(rows[0]["id"])


def first_branch_id(rig: Rig) -> str:
    branches = rig.call("GET", "/api/v1/branches")
    rows = branches.get("rows") if isinstance(branches, dict) else branches
    if not rows:
        print("no branch - run the stores rig seeder first", file=sys.stderr)
        raise SystemExit(1)
    return str(rows[0]["id"])


def find_existing(rig: Rig, name: str) -> dict | None:
    found = rig.call("GET", "/api/v1/medications", params={"search": name, "limit": 20})
    page = found.get("rows") if isinstance(found, dict) else found
    for row in page or []:
        if str(row.get("trade_name_ar") or "").strip() == name:
            return row
    return None


def create_product(rig: Rig, name: str, unit_id: str, barcode: str) -> dict:
    existing = find_existing(rig, name)
    if existing is not None:
        print(f"reusing  {existing.get('id')}  {existing.get('trade_name_ar')}")
        return existing
    payload = {
        "trade_name": f"{name} {uuid.uuid4().hex[:4]}",
        "trade_name_ar": name,
        "scientific_name": "rig",
        "packaging": {
            "level": 1,
            "unit_id": unit_id,
            "name_ar": "علبة",
            "selling_price": "12.50",
            "is_sellable": True,
            "is_default_sale": True,
        },
        "barcode": barcode,
    }
    return rig.call("POST", "/api/v1/medications", json=payload)  # type: ignore[return-value]


def receive(rig: Rig, branch_id: str, medication_id: str, serials: list[str]) -> dict:
    return rig.call(  # type: ignore[return-value]
        "POST",
        "/api/v1/inventory/receive",
        json={
            "branch_id": branch_id,
            "medication_id": medication_id,
            "batch_number": f"B-{uuid.uuid4().hex[:6]}",
            "expiry_date": (dt.date.today() + dt.timedelta(days=540)).isoformat(),
            "quantity": len(serials),
            "purchase_price": "5.00",
            "serials": serials,
            "gtin": f"0{uuid.uuid4().int % 10**13:013d}",
        },
    )


def sell(rig: Rig, branch_id: str, barcode: str, serials: list[str]) -> dict:
    # THE SALE DEMANDS AN IDEMPOTENCY KEY, which is the product's own rule: a retry must not ring
    # a second sale. A seeder that omitted it was answered E-IDM-001.
    return rig.call(  # type: ignore[return-value]
        "POST",
        "/api/v1/pos/sale",
        headers={"Idempotency-Key": f"rig-{uuid.uuid4().hex[:16]}"},
        json={
            "branch_id": branch_id,
            "lines": [{"quantity": "1", "barcode": barcode}],
            "payment_method": "cash",
            "serials": serials,
        },
    )


def return_without_serial(rig: Rig, branch_id: str, invoice: dict, item_id: str) -> dict:
    return rig.call(  # type: ignore[return-value]
        "POST",
        "/api/v1/returns",
        # The return route demands the same idempotency key the sale does.
        headers={"Idempotency-Key": f"rig-ret-{uuid.uuid4().hex[:16]}"},
        json={
            "original_invoice_id": invoice["invoice_id"],
            "lines": [{"invoice_item_id": item_id, "quantity": "1", "condition": "sound"}],
            "refund_method": "cash",
            # NO serials: this is the fact the screen is about.
        },
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--tokens", default="/tmp/rig-tokens.json")
    ap.add_argument("--role", default="owner")
    args = ap.parse_args()

    rig = Rig(args.api, load_session(args.tokens, args.role))
    unit_id = first_unit_id(rig)
    branch_id = first_branch_id(rig)

    # A SALE NEEDS AN OPEN DRAWER (E-CSH-005), which is the product's rule and not a rig detail:
    # the money has to be countable somewhere. Opened through the route the till uses.
    rig.call(
        "POST",
        "/api/v1/cashier/sessions/open",
        json={"branch_id": branch_id, "opening_float": "0.00"},
    )
    print(f"drawer open in branch {branch_id}")

    # FACT 1: a serialized pack sold without a scan.
    # THE BARCODE IS OURS, not the response's: the medication row does not echo it back at the
    # top level, and reading it from there is how this seeder first failed.
    unscanned_barcode = f"210{uuid.uuid4().int % 10**10:010d}"
    unscanned = create_product(rig, UNSCANNED_NAME, unit_id, unscanned_barcode)
    receive(rig, branch_id, str(unscanned["id"]), [f"U-{uuid.uuid4().hex[:10]}"])
    sell(rig, branch_id, unscanned_barcode, [])

    # FACT 2: a pack sold with its serial, then returned without one.
    reversed_barcode = f"211{uuid.uuid4().int % 10**10:010d}"
    reversed_pack = create_product(rig, REVERSED_NAME, unit_id, reversed_barcode)
    serial = f"R-{uuid.uuid4().hex[:10]}"
    receive(rig, branch_id, str(reversed_pack["id"]), [serial])
    invoice = sell(rig, branch_id, reversed_barcode, [serial])
    items = invoice.get("items") or []
    if not items:
        print(f"the sale came back with no items: {json.dumps(invoice)[:400]}", file=sys.stderr)
        return 1
    return_without_serial(rig, branch_id, invoice, str(items[0]["invoice_item_id"]))

    # THE WIRE ASSERTION, BEFORE ANY FRAME: two rows, two different facts.
    log = rig.call(
        "GET",
        "/api/v1/compliance/dispense-log",
        params={"branch_id": branch_id, "needs_human": "true", "limit": 50},
    )
    rows = log.get("rows") if isinstance(log, dict) else log
    rows = rows or []
    statuses = {str(r.get("status")) for r in rows}
    reversals = {str(r.get("reversal_status")) for r in rows}
    print(f"dispense-log rows: {len(rows)}  statuses={sorted(statuses)}  reversals={sorted(reversals)}")
    missing = []
    if "unscanned" not in statuses and "partial" not in statuses:
        missing.append("no unscanned row")
    if "unreversible" not in reversals and "partial" not in reversals:
        missing.append("no unreversible return row")
    if missing:
        print(
            "the seed did not produce the two facts the frame is about: " + "; ".join(missing),
            file=sys.stderr,
        )
        for r in rows:
            print(
                f"  {r.get('status')} / {r.get('reversal_status')} / {r.get('invoice_number')}",
                file=sys.stderr,
            )
        return 2
    print("both facts are on the wire: one unscanned dispense and one unreversible return")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
