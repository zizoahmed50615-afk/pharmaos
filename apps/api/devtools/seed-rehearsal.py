#!/usr/bin/env python3
"""Seed a rehearsal dataset, by fixture name, into a freshly migrated database.

WHY THIS FILE EXISTS. A pack's fixture section used to describe a state of somebody's /tmp: rows
poked in by hand, in an order nobody recorded, that could not be reproduced on another machine or
even on the same machine the next evening. A seed that lives in the repository is a fact about the
product: a reviewer can read it, a second lane can run it, and a pack can say `fixture: home-r23`
and mean one thing.

Usage (from apps/api, with the API's own environment - see docs/runbooks/licence-recovery.md):

    PHARMAOS_DB_PORT=55440 PHARMAOS_DB_NAME=pharmaos_r23 \
    DATABASE_URL=postgresql://postgres@127.0.0.1:55440/pharmaos_r23 \
    /tmp/api-venv/bin/python devtools/seed-rehearsal.py --fixture home-r23

IDEMPOTENT: every step checks first and says what it skipped. Running it twice changes nothing, and
that is a property the pack depends on - a fixture that doubles when you run it twice is a fixture
nobody can trust.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

API = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API / "src"))

# THE PROCESS SAYS WHICH KIND IT IS, the way scripts/dev_server.py does: config refuses an explicit
# DATABASE_URL on a device it believes is production, and seeding a rehearsal database is a
# development act.
os.environ.setdefault("PHARMAOS_ENV", "development")

BRANCH_MAIN = uuid.UUID("1573ea4e-336f-4a46-bcc8-87802db9b505")
BRANCH_EMPTY = uuid.UUID("65444aed-846d-4dfe-9ed8-3c1f7a38e1f2")

PHARMACY_NAME = "صيدلية النور"
EMPTY_BRANCH_NAME = "فرع بلا حركة"

# The alert the strip renders: a name, a quantity and the reorder point, so the sentence has all
# three parts and the phone form can put the reason on its own line.
URGENT_ALERTS = 18
PRODUCT_NAME = "ديموفلكساريل 250 مجم/مل امبولات"
UNREAD = 26
UNREAD_CAP = 102

FIXTURES = {
    "home-r23": {
        "alerts": URGENT_ALERTS,
        "unread": UNREAD,
        "empty_branch": True,
    },
}


def _dsn() -> str:
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        raise SystemExit("DATABASE_URL is not set; point it at the rehearsal database")
    return dsn.replace("postgresql+asyncpg://", "postgresql://")


async def bootstrap(dsn: str, password: str) -> None:
    """The user and the branches, through the product's own provisioning, not by hand."""
    os.environ.setdefault("PHARMAOS_SEED_PASSWORD", password)
    from pharmaos_api.cli import _bootstrap_admin, _bootstrap_branch

    code = await _bootstrap_admin("mostafa", "مصطفى", password)
    if code == 0:
        print("seeded: super_admin 'mostafa'")
    else:
        print("skipped: a user already exists (bootstrap-admin said so)")

    code = await _bootstrap_branch(PHARMACY_NAME)
    if code == 0:
        print(f"seeded: branch «{PHARMACY_NAME}»")
    else:
        print("skipped: a branch already exists (bootstrap-branch said so)")


def seed_rows(dsn: str, fixture: dict[str, object]) -> None:
    import psycopg2
    from psycopg2.extras import Json

    conn = psycopg2.connect(dsn)
    conn.autocommit = False
    cur = conn.cursor()
    now = datetime.now(UTC)

    # --- the empty branch, for the zero-counts frame -------------------------------------------
    cur.execute("SELECT id FROM branches WHERE id = %s", (str(BRANCH_EMPTY),))
    if fixture.get("empty_branch") and cur.fetchone() is None:
        cur.execute(
            "INSERT INTO branches (id, name, country_code, currency_code, is_active)"
            " VALUES (%s, %s, 'EG', 'EGP', TRUE)",
            (str(BRANCH_EMPTY), EMPTY_BRANCH_NAME),
        )
        print(f"seeded: empty branch «{EMPTY_BRANCH_NAME}»")
    else:
        print("skipped: the empty branch exists")

    # THE MAIN BRANCH IS WHATEVER bootstrap-branch CREATED, not an id typed into this file: the
    # product issues its own uuid, and a seed that assumed one would pass on the machine it was
    # written on and fail on every other machine. The empty branch keeps a fixed id because this
    # script creates it and the frame spec addresses it.
    cur.execute(
        "SELECT id FROM branches WHERE is_deleted = FALSE AND id <> %s ORDER BY created_at LIMIT 1",
        (str(BRANCH_EMPTY),),
    )
    row = cur.fetchone()
    if row is None:
        raise SystemExit("no main branch: bootstrap-branch did not create one")
    main_branch = row[0]
    print(f"main branch: {main_branch}")

    # --- the urgent alerts the strip counts ----------------------------------------------------
    cur.execute(
        "SELECT count(*) FROM alerts WHERE branch_id = %s AND status = 'active'", (main_branch,)
    )
    have = cur.fetchone()[0]
    want = int(fixture["alerts"])
    if have < want:
        for n in range(want - have):
            seen = now - timedelta(minutes=n)
            cur.execute(
                # dedup_key is what makes an alert row idempotent per (branch, key) - the
                # partial unique index the rule evaluator relies on. The seed names its own.
                "INSERT INTO alerts (branch_id, dedup_key, rule_key, severity, entity_type,"
                " message_key, params, status, first_seen, last_seen)"
                " VALUES (%s, %s, 'low_stock', 'critical', 'product', 'alerts.msg.low_stock', %s,"
                " 'active', %s, %s)",
                (
                    main_branch,
                    f"seed:low_stock:{n}",
                    Json({"name": PRODUCT_NAME, "quantity": "0", "reorder_point": "10"}),
                    seen,
                    seen,
                ),
            )
        print(f"seeded: {want - have} urgent alert(s)")
    else:
        print(f"skipped: {have} urgent alert(s) already present")

    # --- unread notifications -----------------------------------------------------------------
    cur.execute(
        "SELECT count(*) FROM notifications WHERE read_at IS NULL AND channel = 'in_app'"
        " AND is_deleted = FALSE"
    )
    have = cur.fetchone()[0]
    want = int(fixture["unread"])
    if have < want:
        for n in range(want - have):
            cur.execute(
                "INSERT INTO notifications (branch_id, channel, priority, title_key, body_key,"
                " params, sent_at) VALUES (%s, 'in_app', 'critical', 'alerts.rule_expiry_critical',"
                " 'alerts.msg.low_stock', %s, %s)",
                (main_branch, Json({"name": PRODUCT_NAME}), now - timedelta(minutes=n)),
            )
        print(f"seeded: {want - have} unread notification(s)")
    else:
        print(f"skipped: {have} unread notification(s) already present")

    conn.commit()
    conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Seed a rehearsal fixture into a migrated database."
    )
    parser.add_argument("--fixture", required=True, choices=sorted(FIXTURES))
    parser.add_argument(
        "--password",
        default=os.environ.get("PHARMAOS_SEED_PASSWORD", ""),
        help="the super_admin password; defaults to PHARMAOS_SEED_PASSWORD",
    )
    parser.add_argument("--describe", action="store_true", help="print the fixture and exit")
    args = parser.parse_args()

    fixture = FIXTURES[args.fixture]
    if args.describe:
        print(json.dumps({"fixture": args.fixture, **fixture}, ensure_ascii=False, indent=1))
        return 0
    if not args.password:
        raise SystemExit("no password: pass --password or set PHARMAOS_SEED_PASSWORD")

    dsn = _dsn()
    asyncio.run(bootstrap(dsn, args.password))
    seed_rows(dsn, fixture)
    print(f"fixture {args.fixture} is in place")
    return 0


if __name__ == "__main__":
    sys.exit(main())
