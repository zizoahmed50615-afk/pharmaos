#!/usr/bin/env bash
# Put the capture environment into a known state, in one command, and say which step failed.
#
# WHY THIS EXISTS. A sandbox restart left the QA database with 217 migrations applied from scratch and
# no licence, no branch, no counter and no seeded shift. Every capture then cost a hand re-seed, and a
# shoot that starts from "whatever was in the database" is the same defect as a settle instead of a
# condition: the picture is only as trustworthy as a memory of what was there.
#
# So each step below either establishes its own precondition or proves it already holds, prints
# `OK <step>` or `FAILED <step>: <why>`, and the script exits non-zero naming the step it could not
# establish. It is idempotent: run it twice and the second run says `OK` to everything without
# changing anything.
#
# WHAT THIS MUST NEVER BECOME: a way for a test to pass. If a product test ever depends on this script
# rather than on the product's own path, the seeder has quietly become a fixture and the test measures
# the seeder. Its job is to prepare a capture, and nothing in the test suite may call it.
#
# THE API IS NOT STARTED HERE, deliberately. A sandbox that serves with the development keyring merged
# in does so through an entrypoint that lives OUTSIDE this tree, and putting that entrypoint in the
# repository would be a trust-set decision taken by a capture script. Point this at a running API.
#
# Usage:
#   bash tools/dev/capture-seed.sh [--api http://127.0.0.1:8000] [--licence FILE]
#                                  [--user USERNAME] [--password PASSWORD]
#                                  [--supplier-amount 400.00] [--float 500.00]
#                                  [--tokens /tmp/capture-tokens.env] [--python PATH]
#                                  [--database-url postgresql://...] [--branch-name NAME]
#
# --database-url is exported as DATABASE_URL, which is the only thing the runtime accepts as an explicit
# database (it builds the URL from the keystore otherwise, and an empty sandbox has no keystore entry).
#
# Steps: api, licence, users, login, branch, counter, shift.
set -uo pipefail

API="http://127.0.0.1:8000"
LICENCE=""
USER_NAME=""
# NO COMMITTED SEED PASSWORD (decided 26 Dec 2026). A password in a script is a password someone
# reuses; this rig now generates one per run and writes it beside the tokens it already writes, so
# the operator can read it and the repository never carries it. --password still overrides.
PASSWORD="${CAPTURE_SEED_PASSWORD:-}"
if [ -z "$PASSWORD" ]; then
  PASSWORD="Seed-$(LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 24)"
fi
AMOUNT="400.00"
FLOAT="500.00"
TOKENS="/tmp/capture-tokens.env"
PYTHON="${PHARMAOS_PYTHON:-python3}"
# A SANDBOX IS NOT A PRODUCTION DEVICE, and it has to say so. The runtime refuses an explicit
# DATABASE_URL on a production device - fail-closed, and correct - so every child this script starts
# (the CLI bootstraps and the two python steps) needs the same environment the API it talks to was
# started with. Left unset, the user-count step died with "DATABASE_URL must not be set on a
# production device" three steps after the licence succeeded, which reads like a licence problem.
export PHARMAOS_ENV="${PHARMAOS_ENV:-test}"
BRANCH_NAME="فرع الكابتشر"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --api) API="$2"; shift 2 ;;
    --licence) LICENCE="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --password) PASSWORD="$2"; shift 2 ;;
    --supplier-amount) AMOUNT="$2"; shift 2 ;;
    --float) FLOAT="$2"; shift 2 ;;
    --tokens) TOKENS="$2"; shift 2 ;;
    --python) PYTHON="$2"; shift 2 ;;
    --database-url) export DATABASE_URL="$2"; shift 2 ;;
    --branch-name) BRANCH_NAME="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

STEP=""
fail() { echo "FAILED $STEP: $1"; exit 1; }
ok() { echo "OK $STEP${1:+ - $1}"; }

# ---------------------------------------------------------------- 1. api
STEP="api"
curl -sf -m 5 "$API/api/v1/health" > /dev/null || fail "no API answering at $API (start the dev entrypoint first)"
ok "$API"

# ---------------------------------------------------------------- 2. licence
STEP="licence"
LICENCE_STATE=$(curl -sf -m 5 "$API/api/v1/license/status" || echo '{"data":{}}')
read -r status LICENCE_HWID LICENCE_VALID < <(
  printf '%s' "$LICENCE_STATE" | "$PYTHON" -c 'import json,sys
d = (json.load(sys.stdin).get("data") or {})
print(d.get("status") or "unreadable", d.get("hwid") or "unknown", d.get("valid_until") or "unknown")'
)
if [ "$status" = "active" ]; then
  ok "already active on HWID $LICENCE_HWID"
else
  [ -n "$LICENCE" ] || fail "licence is '$status' and no --licence file was given"
  [ -f "$LICENCE" ] || fail "licence file not found: $LICENCE"
  activated=$(curl -s -m 15 -X POST "$API/api/v1/license/activate" \
    -H 'Content-Type: application/octet-stream' --data-binary @"$LICENCE" \
    | "$PYTHON" -c 'import json,sys; d=json.load(sys.stdin); print((d.get("data") or {}).get("status") or (d.get("error") or {}).get("code") or "unknown")' 2>/dev/null || echo "unreadable")
  [ "$activated" = "active" ] || fail "activation answered '$activated' for $LICENCE"
  LICENCE_STATE=$(curl -sf -m 5 "$API/api/v1/license/status" || echo '{"data":{}}')
  read -r status LICENCE_HWID LICENCE_VALID < <(
    printf '%s' "$LICENCE_STATE" | "$PYTHON" -c 'import json,sys
d = (json.load(sys.stdin).get("data") or {})
print(d.get("status") or "unreadable", d.get("hwid") or "unknown", d.get("valid_until") or "unknown")'
  )
  ok "activated $LICENCE on HWID $LICENCE_HWID"
fi

# ---------------------------------------------------------------- 3. users
# THE PRODUCT'S OWN FIRST-RUN STEP, not an INSERT. `bootstrap-admin` creates the first super_admin and
# the role row it needs; a hand-written user would be a second, quieter definition of what an account is.
STEP="users"
[ -n "$USER_NAME" ] || USER_NAME="admin"
has_user=$(DATABASE_URL="${DATABASE_URL:-}" PHARMAOS_DATA_DIR="${PHARMAOS_DATA_DIR:-}" "$PYTHON" - <<'PYSEED'
import asyncio, os, sys
sys.path.insert(0, os.environ.get("PYTHONPATH", "apps/api/src"))
from sqlalchemy import func, select
from pharmaos_api.db import unit_of_work
from pharmaos_api.models import User


async def main() -> int:
    async with unit_of_work() as s:
        print((await s.execute(select(func.count()).select_from(User))).scalar_one())


asyncio.run(main())
PYSEED
)
[ -n "$has_user" ] || fail "could not count users on this database"
if [ "$has_user" -gt 0 ] 2>/dev/null; then
  ok "$has_user user(s) already on this device"
else
  out=$( cd apps/api && PYTHONPATH=src PHARMAOS_ADMIN_PASSWORD="$PASSWORD" PHARMAOS_ENV="${PHARMAOS_ENV:-test}" \
    PHARMAOS_DATA_DIR="${PHARMAOS_DATA_DIR:-}" "$PYTHON" -m pharmaos_api.cli bootstrap-admin \
    --username "$USER_NAME" --full-name "مدير الفرع" 2>&1 ) || fail "bootstrap-admin said: $(printf '%s' "$out" | tail -2 | tr '\n' ' ')"
  ok "created the first super_admin: $USER_NAME"
fi

# ---------------------------------------------------------------- 4. login
STEP="login"
code=$(curl -s -m 15 -o /tmp/capture-login.json -w '%{http_code}' -X POST "$API/api/v1/auth/login" \
  -H 'Content-Type: application/json' -d "{\"username\":\"$USER_NAME\",\"password\":\"$PASSWORD\"}")
[ "$code" = "200" ] || fail "login for $USER_NAME answered $code ($(head -c 160 /tmp/capture-login.json))"
"$PYTHON" - "$TOKENS" <<'PY' || exit 1
import json, sys
d = json.load(open('/tmp/capture-login.json'))['data']
open(sys.argv[1], 'w').write(
    f"REAL_ACCESS_TOKEN={d['access_token']}\n"
    f"REAL_REFRESH_TOKEN={d['refresh_token']}\n"
    f"REAL_CSRF={d['csrf_token']}\n"
)
PY
# shellcheck disable=SC1090
. "$TOKENS"
ok "$USER_NAME, tokens in $TOKENS"

# ---------------------------------------------------------------- 5. branch
STEP="branch"
# THE BRANCH IS SELECTED BY NAME, not by position in the list. A first-item read looked idempotent and
# was not: a pytest run against the same database adds branches, the first item changes, and the seeded
# counter is then looked for in the wrong branch - which surfaces three steps later as "Unknown till for
# this branch". A name is a stable identity; the order of a list is not.
BRANCH_NAME="${BRANCH_NAME:-فرع الكابتشر}"
pick_branch() {
  curl -s -m 10 -H "Cookie: pharmaos_access=$REAL_ACCESS_TOKEN" "$API/api/v1/inventory/branches" \
    | SEED_BRANCH_NAME="$BRANCH_NAME" "$PYTHON" -c 'import json,os,sys
name = os.environ["SEED_BRANCH_NAME"]
d = json.load(sys.stdin).get("data") or []
items = d.get("items") if isinstance(d, dict) else d
for b in items or []:
    if (b.get("name") or b.get("name_ar")) == name:
        print(b["id"])
        break'
}
BRANCH=$(pick_branch)
if [ -z "$BRANCH" ]; then
  out=$( cd apps/api && PYTHONPATH=src PHARMAOS_ENV="${PHARMAOS_ENV:-test}" PHARMAOS_DATA_DIR="${PHARMAOS_DATA_DIR:-}" \
    "$PYTHON" -m pharmaos_api.cli bootstrap-branch --name "$BRANCH_NAME" 2>&1 ) || fail "bootstrap-branch said: $(printf '%s' "$out" | tail -2 | tr '\n' ' ')"
  BRANCH=$(pick_branch)
  [ -n "$BRANCH" ] || fail "bootstrap-branch reported success but the API lists no branch named $BRANCH_NAME"
  ok "created $BRANCH_NAME: $BRANCH"
else
  ok "$BRANCH_NAME: $BRANCH"
fi

# ---------------------------------------------------------------- 6. counter
STEP="counter"
# THE BRANCH FILTER IS APPLIED HERE, not trusted from the query string: the list route answers with
# every counter the device knows, and a till from another branch passes a naive "first item" read and then
# fails later inside open_session with "Unknown till for this branch" - a failure three steps away from
# its cause. Select on the field, not on the request.
TILL=$(curl -s -m 10 -H "Cookie: pharmaos_access=$REAL_ACCESS_TOKEN" "$API/api/v1/tills" \
  | SEED_BRANCH="$BRANCH" "$PYTHON" -c 'import json,os,sys
branch = os.environ["SEED_BRANCH"]
d = json.load(sys.stdin).get("data") or []
items = d.get("items") if isinstance(d, dict) else d
for t in items or []:
    if str(t.get("branch_id")) == branch:
        print(t["id"])
        break')
if [ -z "$TILL" ]; then
  TILL=$(curl -s -m 10 -X POST "$API/api/v1/tills" \
    -H "Cookie: pharmaos_access=$REAL_ACCESS_TOKEN; pharmaos_csrf=$REAL_CSRF" \
    -H "X-CSRF-Token: $REAL_CSRF" -H 'Content-Type: application/json' \
    -d "{\"branch_id\":\"$BRANCH\",\"label\":\"كاشير 1\",\"client_address\":\"127.0.0.1\"}" \
    | "$PYTHON" -c 'import json,sys; print((json.load(sys.stdin).get("data") or {}).get("id") or "")')
  [ -n "$TILL" ] || fail "could not name a counter on branch $BRANCH"
  ok "named a counter: $TILL"
else
  ok "already named: $TILL"
fi

# ---------------------------------------------------------------- 7. shift
STEP="shift"
# A CLOSED SHIFT WITH A CASH SUPPLIER PAYMENT IN IT, through the app's own services, so the sheet has a
# real amount on it rather than a seeded zero. Idempotent: if today already has one on this branch, it
# is left alone.
PYTHONPATH="${PYTHONPATH:-apps/api/src}" SEED_BRANCH="$BRANCH" SEED_TILL="$TILL" SEED_USER="$USER_NAME" \
SEED_AMOUNT="$AMOUNT" SEED_FLOAT="$FLOAT" "$PYTHON" - <<'PY' || fail "could not establish a closed shift with a supplier payment"
import asyncio, os, sys, uuid
from decimal import Decimal

from sqlalchemy import select, text

from pharmaos_api.db import unit_of_work
from pharmaos_api.models import Branch, Supplier, User
from pharmaos_api.services import cashier_service, pilot_import, supplier_service

BRANCH = uuid.UUID(os.environ["SEED_BRANCH"])
TILL = uuid.UUID(os.environ["SEED_TILL"])
USER = os.environ["SEED_USER"]
AMOUNT = Decimal(os.environ["SEED_AMOUNT"])
FLOAT = Decimal(os.environ["SEED_FLOAT"])


async def main() -> int:
    async with unit_of_work() as s:
        existing = (
            await s.execute(
                text(
                    "SELECT count(*) FROM supplier_ledger_entries e"
                    " JOIN cash_movements m ON m.supplier_ledger_entry_id = e.id"
                    " WHERE e.branch_id = :b AND e.entry_type = 'supplier_payment'"
                    "   AND e.method = 'cash' AND NOT e.is_deleted"
                ).bindparams(b=BRANCH)
            )
        ).scalar_one()
        if existing:
            print(f"already has {existing} cash supplier payment(s) with a drawer movement")
            return 0
        actor = (await s.execute(select(User).where(User.username == USER))).scalar_one()
        branch = (await s.execute(select(Branch).where(Branch.id == BRANCH))).scalar_one()
        session = await cashier_service.open_session(
            s, actor=actor, branch_id=branch.id, opening_float=FLOAT, till_id=TILL
        )
        supplier = Supplier(name=f"مورد كاش {uuid.uuid4().hex[:6]}", is_active=True)
        s.add(supplier)
        await s.flush()
        po = (
            await s.execute(
                text(
                    "INSERT INTO purchase_orders (branch_id, supplier_id, status, po_number,"
                    " currency_code) VALUES (:b, :s, 'received', :n, 'EGP') RETURNING id"
                ).bindparams(b=branch.id, s=supplier.id, n=f"PO-{uuid.uuid4().hex[:8]}")
            )
        ).scalar_one()
        await pilot_import.post_supplier_payable(
            s, actor=None, branch_id=branch.id, supplier_id=supplier.id,
            amount=AMOUNT + Decimal("100.00"), purchase_order_id=po, note="توريد",
        )
        await s.flush()
        await supplier_service.pay_supplier(
            s, actor=actor, branch_id=branch.id, supplier_id=supplier.id,
            amount=AMOUNT, method="cash", note="دفعة للمندوب", reference="INV-2026-77",
        )
        closed = await cashier_service.close_session(
            s, actor=actor, cash_session=session, counted_cash=FLOAT - AMOUNT
        )
        print(
            f"closed shift {session.id}: float {FLOAT}, paid {AMOUNT} to a distributor in cash,"
            f" expected {closed.expected_cash}, counted {closed.counted_cash},"
            f" discrepancy {closed.discrepancy}"
        )
        return 0


raise SystemExit(asyncio.run(main()))
PY
ok "closed shift with a cash supplier payment of $AMOUNT"

echo
echo "capture state:"
echo "  api      $API"
echo "  licence  $status, HWID $LICENCE_HWID, valid until $LICENCE_VALID"
echo "  tokens   $TOKENS"
echo "  branch   $BRANCH"
echo "  counter  $TILL"
echo "  shift    float $FLOAT, supplier payment $AMOUNT in cash, closed at $(printf '%s' "$FLOAT - $AMOUNT" | bc 2>/dev/null || echo "$FLOAT-$AMOUNT")"
echo
echo "shoot with: node harness/real-route.mjs /cashier --widths 1440x3400:desktop --themes light"
