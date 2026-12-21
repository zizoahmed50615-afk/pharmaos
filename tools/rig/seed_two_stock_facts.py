#!/usr/bin/env python3
"""Create the two catalogue rows a stock frame is about, through the product's own routes.

THE POINT. A frame of the catalogue after the `never_received` change has to show two
different facts that both print zero on hand:

  * a product this branch has NEVER received - on_hand 0, never_received true, and the
    status column must say never-received rather than out of stock;
  * a product that WAS received and then written off to nothing - on_hand 0,
    never_received false, status out of stock.

Two zeroes that came from the same absence prove nothing, so this script creates the
absence and the emptied shelf separately, and asserts on the API response that the two
rows disagree BEFORE any frame is taken. A capture whose seed did not produce two facts is
a picture of a bug, not evidence of a fix.

EVERY WRITE GOES THROUGH THE PRODUCT'S ROUTES: POST /api/v1/medications with the packaging
level and barcode in the same request (the shape the create form sends after the same
change), POST /api/v1/inventory/receive for the delivery, and
POST /api/v1/inventory/batches/{id}/write-off-damaged for the destruction. Nothing is
inserted into the database directly - a fixture written straight to the tables can produce
a state the product cannot reach, which is the difference between a seed and a fiction.

USAGE
    tools/rig/seed_two_stock_facts.py --api http://127.0.0.1:8000 --tokens /tmp/rig-tokens.json
    ... [--role owner] [--quantity 3] [--keep] (--keep skips the write-off, for debugging)

EXIT CODES: 0 both facts exist and differ; 1 a step failed (the failing call is printed
with its status and body); 2 the two rows did not differ, which is the condition the whole
script exists to establish.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import uuid

import httpx

NEVER_RECEIVED_NAME = "دواء لم يُستلم بعد"
SOLD_OUT_NAME = "دواء استُلم ثم أُتلف"


class Rig:
    def __init__(self, api: str, session: dict[str, str]) -> None:
        self.api = api.rstrip("/")
        self.headers = {
            "X-CSRF-Token": session.get("csrf", ""),
            "Cookie": f"pharmaos_access={session['access']}; pharmaos_csrf={session.get('csrf', '')}",
        }
        self.client = httpx.Client(base_url=self.api, timeout=30.0, headers=self.headers)

    def call(self, method: str, path: str, **kwargs: object) -> dict:
        r = self.client.request(method, path, **kwargs)  # type: ignore[arg-type]
        if r.status_code >= 400:
            print(
                f"FAILED {method} {path} -> {r.status_code}\n  {r.text[:600]}",
                file=sys.stderr,
            )
            raise SystemExit(1)
        body = r.json()
        return body.get("data", body) if isinstance(body, dict) else body


def load_session(path: str, role: str) -> dict[str, str]:
    try:
        with open(path, encoding="utf-8") as fh:
            sessions = json.load(fh)
    except OSError as exc:
        print(f"cannot read {path}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    session = sessions.get(role)
    if not isinstance(session, dict) or not session.get("access"):
        print(f"{path} has no session for {role!r} (have {sorted(sessions)})", file=sys.stderr)
        raise SystemExit(1)
    return session


def first_unit_id(rig: Rig) -> str:
    units = rig.call("GET", "/api/v1/catalog/units")
    rows = units.get("rows") if isinstance(units, dict) else units
    if not rows:
        print("no catalog units - migrations seeded none, so no packaging can be built", file=sys.stderr)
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
    """Reuse the row a previous run created, so a re-run does not litter the shelf with a
    second pair of identical products - the frame is about two rows, and four rows with two
    names reads as a seed that leaked."""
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
    return rig.call("POST", "/api/v1/medications", json=payload)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--tokens", default="/tmp/rig-tokens.json")
    ap.add_argument("--role", default="owner")
    ap.add_argument("--quantity", type=int, default=3)
    ap.add_argument("--keep", action="store_true", help="skip the write-off")
    args = ap.parse_args()

    rig = Rig(args.api, load_session(args.tokens, args.role))
    unit_id = first_unit_id(rig)
    branch_id = first_branch_id(rig)

    never = create_product(rig, NEVER_RECEIVED_NAME, unit_id, f"200{uuid.uuid4().int % 10**10:010d}")
    sold = create_product(rig, SOLD_OUT_NAME, unit_id, f"201{uuid.uuid4().int % 10**10:010d}")
    print(f"created never-received  {never.get('id')}  {never.get('trade_name')}")
    print(f"created to-be-emptied   {sold.get('id')}  {sold.get('trade_name')}")

    expiry = (dt.date.today() + dt.timedelta(days=365)).isoformat()
    batch = rig.call(
        "POST",
        "/api/v1/inventory/receive",
        json={
            "branch_id": branch_id,
            "medication_id": sold.get("id"),
            "batch_number": f"RIG-{uuid.uuid4().hex[:6]}",
            "expiry_date": expiry,
            "quantity": str(args.quantity),
            # No selling_price here: the API refuses a price without the packaging level it
            # applies to (E-VAL-001), and the create above already set the shelf price on the
            # default-sale level. Receiving is a delivery, not a price change.
            "purchase_price": "10.00",
        },
    )
    batch_id = batch.get("id") or batch.get("batch_id")
    print(f"received {args.quantity} into batch {batch_id}")

    if not args.keep:
        # AN ADJUSTMENT, not a write-off: write-off-damaged refuses units the batch has not
        # already recorded as damaged (E-VAL-001, "0.000 unit(s) of this batch are recorded as
        # damaged"), and marking them damaged first is a second state the frame is not about.
        # An adjustment is the product's own route for "the count was wrong and here is why",
        # which is exactly the story this row tells: received, then corrected to nothing.
        rig.call(
            "POST",
            f"/api/v1/inventory/batches/{batch_id}/adjust",
            json={
                "quantity_delta": f"-{args.quantity}",
                "reason": "rig: emptied so the shelf reads sold-out rather than never-received",
            },
        )
        print("adjusted the batch down to zero")

    # THE ASSERTION THAT MAKES THE FRAME WORTH TAKING: the two rows must disagree on the
    # fact the screen is about, read back from the API rather than assumed from the calls.
    rows: list[dict] = []
    for name in (NEVER_RECEIVED_NAME, SOLD_OUT_NAME):
        found = rig.call("GET", "/api/v1/medications", params={"search": name, "limit": 10})
        page = found.get("rows") if isinstance(found, dict) else found
        match = [r for r in (page or []) if str(r.get("trade_name_ar") or "").startswith(name)]
        if not match:
            print(f"the row for {name!r} is not in the catalogue response", file=sys.stderr)
            return 1
        rows.append(match[0])

    never_row, sold_row = rows
    print("\nthe two facts, as the API returns them:")
    for label, row in (("never received", never_row), ("received then emptied", sold_row)):
        print(
            f"  {label:22} on_hand={row.get('on_hand')!r} "
            f"never_received={row.get('never_received')!r} received={row.get('received')!r} "
            f"status={row.get('status')!r}"
        )

    same = never_row.get("never_received") == sold_row.get("never_received")
    if same:
        print(
            "\nTHE TWO ROWS AGREE ON never_received, so the screen would show one fact twice.\n"
            "  Nothing to capture until the seed produces two different rows.",
            file=sys.stderr,
        )
        return 2
    print("\nOK: one row is never-received, the other is a received shelf emptied to zero.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
