#!/usr/bin/env python3
"""Put the opening-balances screen into the states the round-4 frames have to show.

WHY THIS FILE EXISTS. tools/preflight/shoot-opening.sh's seed phase calls it and it was not in the
tree, so the frame round stopped one file short of a shoot. It is the second half of the seed: the
stores rig gives a branch, an owner and three roles; this gives the OPENING SIDES, in the states a
screen has to be judged in.

EVERY STATE IS MADE THROUGH THE PRODUCT'S OWN ENDPOINTS, never with INSERTs. A frame is evidence
about what the service can produce, so a fixture written straight into the tables would be evidence
about the fixture. Drafting is POST /inventory/opening/draft, approving is
POST /inventory/opening/{id}/approve, and the capital side is deliberately NOT approved: the card's
"counted" state is the four operational/party sides signed with the identity computable and not yet
recorded, which is the state the three judges have never seen.

IDEMPOTENT BY READING FIRST. It asks the API what is already approved and only drafts what is
missing, so a second run after a partial one does not replace an approved row with a new draft.

    cd apps/api
    PHARMAOS_ENV=development PYTHONPATH=src .venv/bin/python \
      scripts/shoot_opening_states.py --api http://127.0.0.1:8000 --tokens /tmp/rig-tokens.json
"""

# ruff: noqa: S108
# The rig's cookie file lives under /tmp by design: it is the handover from dev_seed_stores_rig.py
# to this script, and this file sits outside the `pharmaos_api` package, so no wheel and no frozen
# build can contain it.
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import httpx

# The figures the owner's own pack used, so the frames are comparable with round 3: cash in the
# safe, stock on the shelves at cost, what customers owe, and what the pharmacy owes suppliers.
FIGURES: dict[str, str] = {
    "cash": "25000.00",
    # THE SHELF FIGURE IS THE ONE THE SERVICE ACCEPTS: stock is compared with what the batches
    # are worth at cost on the switch date (1,500.00 on the rig's three medicines), and approve()
    # refuses any other number with E-VAL-001. Stating a stock figure the shelves do not support is
    # the error state, not the counted one, so it is set here to the figure the tree can prove.
    "stock": "1500.00",
    "customer": "12500.00",
    "supplier": "12000.00",
}
CURRENCY = "EGP"
CUSTOMER_NAME = "عميل الأرصدة الافتتاحية"
SUPPLIER_NAME = "مورد الأرصدة الافتتاحية"


def _session(tokens: Path, role: str, api: str) -> httpx.Client:
    sessions = json.loads(tokens.read_text(encoding="utf-8"))
    pair = sessions[role]
    client = httpx.Client(timeout=20.0, base_url=api)
    client.cookies.set("pharmaos_access", pair["access"])
    client.cookies.set("pharmaos_csrf", pair["csrf"])
    client.headers["X-CSRF-Token"] = pair["csrf"]
    return client


def _data(response: httpx.Response) -> object:
    body = response.json()
    if not response.is_success:
        raise SystemExit(f"{response.request.method} {response.request.url}: {body}")
    return body.get("data")


def _branch(client: httpx.Client) -> str:
    rows = _data(client.get("/api/v1/branches"))
    if not isinstance(rows, list) or not rows:
        raise SystemExit(f"no branch: GET /api/v1/branches answered {rows!r}")
    return str(rows[0]["id"])


def _party_by_name(
    client: httpx.Client, path: str, name: str, create: dict[str, object] | None = None
) -> str:
    """The party THIS script owns, found by the name it writes.

    NEVER "the first row that came back". `?limit=1` answers an arbitrary existing party on a
    database that already has some, and an opening balance attached to the wrong customer is a
    fixture that lies about the screen it is meant to prove. So: search for the name, match it
    exactly, and create it only when it is absent.
    """
    listed = _data(client.get(path, params={"search": name, "limit": 50}))
    rows = listed.get("customers") if isinstance(listed, dict) else listed
    if isinstance(rows, dict):
        rows = rows.get("customers") or rows.get("suppliers") or []
    for row in rows or []:
        if str(row.get("name", "")).strip() == name:
            return str(row["id"])
    created = _data(client.post(path, json=create or {"name": name}))
    if not isinstance(created, dict) or "id" not in created:
        raise SystemExit(f"creating {name!r} answered {created!r}")
    return str(created["id"])


def _customer(client: httpx.Client) -> str:
    return _party_by_name(
        client,
        "/api/v1/customers",
        CUSTOMER_NAME,
        {"name": CUSTOMER_NAME, "phone": "01000000001"},
    )


def _supplier(client: httpx.Client) -> str:
    return _party_by_name(client, "/api/v1/purchases/suppliers", SUPPLIER_NAME)


def _state(client: httpx.Client, branch_id: str) -> dict[str, dict[str, object]]:
    state = _data(client.get("/api/v1/inventory/opening", params={"branch_id": branch_id}))
    if not isinstance(state, dict) or not isinstance(state.get("sides"), list):
        raise SystemExit(f"opening state is not the shape this script reads: {state!r}")
    return {str(side["side"]): side for side in state["sides"]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--tokens", default="/tmp/rig-tokens.json")
    parser.add_argument("--role", default="owner")
    parser.add_argument(
        "--only",
        default="",
        help="comma-separated sides to touch; default is all four terms of the identity",
    )
    args = parser.parse_args()

    client = _session(Path(args.tokens), args.role, args.api)
    branch_id = _branch(client)
    party = {"customer": _customer(client), "supplier": _supplier(client)}
    today = dt.date.today().isoformat()

    wanted = [s for s in args.only.split(",") if s] or list(FIGURES)
    state = _state(client, branch_id)

    for side in wanted:
        current = state.get(side, {})
        if current.get("state") in ("approved", "locked"):
            print(f"{side}: already {current['state']} ({current.get('total_amount')}) - skipped")
            continue
        payload = {
            "branch_id": branch_id,
            "side": side,
            "switch_date": today,
            "currency_code": CURRENCY,
            "note": "رصيد افتتاحي - تصوير الجولة الرابعة",
            "lines": [{"party_id": party.get(side), "amount": FIGURES[side]}],
        }
        drafted = _data(client.post("/api/v1/inventory/opening/draft", json=payload))
        print(f"{side}: draft {drafted['state']} {drafted['total_amount']}")  # type: ignore[index]
        state = _state(client, branch_id)

    # APPROVE THE FOUR TERMS, IN THE ORDER THE IDENTITY READS THEM. Capital is never approved here:
    # the card offers the computed sum and the record action, which is the state under test.
    for side in wanted:
        current = state.get(side, {})
        if current.get("state") != "draft":
            continue
        approved = _data(client.post(f"/api/v1/inventory/opening/{current['id']}/approve", json={}))
        print(f"{side}: approved {approved['state']} {approved['total_amount']}")  # type: ignore[index]
        state = _state(client, branch_id)

    print("--- final state")
    for side in ("customer", "supplier", "cash", "stock", "capital"):
        row = state.get(side, {})
        print(
            f"{side:9s} state={row.get('state')!s:9s} total={row.get('total_amount')!s:>12s} "
            f"operational={row.get('operational_total')!s:>12s} diff={row.get('difference')!s:>12s}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
