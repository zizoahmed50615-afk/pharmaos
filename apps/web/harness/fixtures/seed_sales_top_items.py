#!/usr/bin/env python3
"""Scenario seed: sales.top_items

Creates exactly the world the reports sales-by-item table needs and nothing else: two medications
with stock and different prices, and one completed invoice that sells both, so the top-items table
has rows with values that cannot be confused with the total.

Why this exists: on every device we have, the period had no sales, so the table sat behind its
empty branch and had never drawn. A component that has never drawn has never been wrong yet.

Seeding goes through the API, never the UI, so the state is real rather than staged by clicking.
Run inside the shoot (REAL_PRE) where the API is up and REAL_ACCESS_TOKEN / REAL_CSRF are exported:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_sales_top_items.py'

Teardown: the invoice is a real sale and cannot be un-sold through the API; a scenario that posts
money is torn down by restoring the device from its backup, which the shoot script does on start.
"""
import json
import os
import sys
import urllib.request
import urllib.error
import http.cookiejar

BASE = os.environ.get("PHARMAOS_API", "http://127.0.0.1:8000/api/v1")
# The CSRF token is a cookie, not a field: the browser reads pharmaos_csrf and echoes it in
# X-CSRF-Token. A fixture that skips the cookie jar gets E-AUTH-004 on every write, which looks
# exactly like a permission problem and is not one.
JAR = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(JAR))
TOKEN = os.environ.get("REAL_ACCESS_TOKEN", "")
CSRF = os.environ.get("REAL_CSRF", "")
COOKIE = ""


def cookie_header():
    """The double-submit pair: the header must match the cookie the server set at login. Sending
    only the JSON token passes on some routes and is refused on others, which reads like a
    permission bug in the product and is a bug in the fixture."""
    global CSRF, COOKIE
    path = "/tmp/real-cookies.txt"
    if not os.path.exists(path):
        return
    parts = []
    for line in open(path, encoding="utf-8"):
        if line.startswith("#") and not line.startswith("#HttpOnly_"):
            continue
        fields = line.replace("#HttpOnly_", "").split("\t")
        if len(fields) < 7:
            continue
        parts.append(f"{fields[5]}={fields[6].strip()}")
        if fields[5] == "pharmaos_csrf":
            CSRF = fields[6].strip()
    COOKIE = "; ".join(parts)


def login():
    """Log in with the device's own admin account when the shoot did not hand us a token."""
    global TOKEN, CSRF
    # Reuse the shoot's session when it handed us both halves. Logging in again per shoot trips the
    # API's login rate limit (429) after a handful of captures, and a fixture that gets the device
    # throttled is a fixture that breaks the next capture.
    if TOKEN and CSRF:
        return
    if True:
        body = json.dumps(
            {
                "username": os.environ["PHARMAOS_ADMIN_USER"],
                "password": os.environ["PHARMAOS_ADMIN_PASSWORD"],
            }
        ).encode()
        req = urllib.request.Request(BASE + "/auth/login", data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        with OPENER.open(req, timeout=30) as r:
            data = json.loads(r.read())
        TOKEN = (data.get("data") or data)["access_token"]
    for cookie in JAR:
        if cookie.name == "pharmaos_csrf":
            CSRF = cookie.value
KEY = "fixture-sales-top-items-v1"


def call(method, path, body=None, ok=(200, 201)):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + TOKEN)
    if COOKIE:
        req.add_header("Cookie", COOKIE)
    req.add_header("Content-Type", "application/json")
    if CSRF:
        req.add_header("X-CSRF-Token", CSRF)
    try:
        with OPENER.open(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def rows_of(payload):
    """The envelope has changed shape more than once; a fixture must not care."""
    if isinstance(payload, list):
        return payload
    for key in ("data", "items", "rows"):
        value = payload.get(key) if isinstance(payload, dict) else None
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for inner in ("items", "rows", "branches", "medications"):
                if isinstance(value.get(inner), list):
                    return value[inner]
    return []


def main():
    cookie_header()
    login()
    if not CSRF:
        print("seed: no pharmaos_csrf cookie and none in the environment - writes will be refused")
        return 1
    status, branches = call("GET", "/inventory/branches")
    rows = rows_of(branches)
    if not rows:
        print("seed: no branch - the device has nothing to sell from")
        return 1
    branch = rows[0]["id"]

    status, meds = call("GET", "/medications?limit=50")
    existing = rows_of(meds)
    if len(existing) >= 2:
        ids = [m["id"] for m in existing[:2]]
    else:
        status, created = call(
            "POST",
            "/medications",
            {
                "trade_name": "Cefixime Trihydrate 200mg Capsules",
                "trade_name_ar": "سيفيكسيم تجريبي ٢٠٠",
                "scientific_name": "Cefixime trihydrate",
                "manufacturer": "Fixture Manufacturer",
            },
        )
        new_id = (created.get("data") or {}).get("id")
        if not new_id:
            print(f"seed: could not create the second medication - HTTP {status} {created}")
            return 1
        ids = [existing[0]["id"] if existing else new_id, new_id]

    # A drug is not sellable until it has a packaging level: receive and sale both price a unit.
    # A fresh medication therefore needs its default sale level created before it can be stocked.
    for med in ids:
        status, detail = call("GET", f"/medications/{med}")
        data = detail.get("data") if isinstance(detail.get("data"), dict) else detail
        if ((data or {}).get("packaging") or []):
            continue
        status, units = call("GET", "/catalog/units")
        unit_rows = rows_of(units)
        if not unit_rows:
            print("seed: no unit catalogue - cannot price a new medication")
            return 1
        unit = unit_rows[0]["id"]
        status, made = call(
            "PUT",
            f"/medications/{med}/packaging",
            {
                "levels": [
                    {
                        "level": 1,
                        "unit_id": unit,
                        "name_ar": "علبة",
                        "qty_in_parent": None,
                        "selling_price": "61.50",
                        "is_sellable": True,
                        "is_default_sale": True,
                    }
                ]
            },
        )
        if status not in (200, 201):
            print(f"seed: packaging {med} -> HTTP {status} {json.dumps(made)[:300]}")
            return 1

    # A price belongs to a packaging level, not to a drug: receive and sale both refuse a
    # selling_price without the unit it applies to. Take each medication's default sale unit.
    packs = {}
    for med in ids:
        status, detail = call("GET", f"/medications/{med}")
        data = detail.get("data") if isinstance(detail.get("data"), dict) else detail
        levels = (data or {}).get("packaging") or []
        sellable = [p for p in levels if p.get("is_sellable")] or levels
        if not sellable:
            print(f"seed: {med} has no packaging level - cannot price or sell it")
            return 1
        packs[med] = sellable[0]["id"]

    for i, med in enumerate(ids):
        status, got = call(
            "POST",
            "/inventory/receive",
            {
                "branch_id": branch,
                "medication_id": med,
                "packaging_id": packs[med],
                "batch_number": f"FIX-{i + 1}",
                "expiry_date": "2028-06-30",
                "quantity": 40,
                "purchase_price": "10.00",
                "selling_price": "25.00" if i == 0 else "61.50",
            },
        )
        if status not in (200, 201):
            print(f"seed: receive {med} -> HTTP {status} {got}")

    status, sale = call(
        "POST",
        "/pos/sale",
        {
            "branch_id": branch,
            "lines": [
                {"medication_id": ids[0], "packaging_id": packs[ids[0]], "quantity": 2},
                {"medication_id": ids[1], "packaging_id": packs[ids[1]], "quantity": 1},
            ],
            "payment_method": "cash",
            "tendered": "500.00",
            "idempotency_key": KEY,
        },
    )
    data = sale if isinstance(sale, dict) else {}
    data = data.get("data") if isinstance(data.get("data"), dict) else data
    if status in (200, 201):
        print(
            "seed: sale %s total %s on %s"
            % (data.get("invoice_number") or data.get("id"), data.get("total"), branch)
        )
        return 0
    print(f"seed: sale -> HTTP {status} {json.dumps(sale)[:400]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
