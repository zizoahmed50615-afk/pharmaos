# PharmaOS

Offline-first pharmacy management system: one local branch, no cloud dependency. **Egypt (EGP)** is the primary market. Built by a single developer. (Cloud sync and multi-branch are deferred by owner decision, 2026-10-05 — see `docs/phase5-execution-plan-offline.md`.)

> **On any conflict about scope, naming, release order or gates, `docs/SCOPE.md` governs** - it names the
> roadmap that wins and the ground it wins on. `CLAUDE.md` is the build handbook, not the authority on
> scope, and this README is a convenience entry point. The earlier line here named `CLAUDE.md` and
> `pharmaos.md` as authoritative, with `CLAUDE.md` winning; both claims are superseded, and `pharmaos.md`
> is **not in this tree** - naming a missing authoritative file is worse than naming none.

**Licence:** proprietary; see [LICENSE](LICENSE). The source is published for review only; it is not open source, and it may not be copied, modified, distributed or used inside another product.

## Monorepo layout

```
PharmaOS/
├── apps/
│   ├── desktop/   # Electron + Next.js (local device app)
│   ├── web/       # Next.js web dashboard (local)
│   └── api/       # FastAPI backend (local + cloud)
├── packages/
│   ├── ui/        # Shared UI components (shadcn/ui + Tailwind 4, RTL-first)
│   ├── db/        # Migration helpers & schema utilities
│   └── shared/    # Shared types, permission matrix, error-code registry
├── supabase/      # Migrations only — do NOT edit directly
└── docs/          # versions.md and project docs
```

## Toolchain (targets)

| Tool       | Target      |
| ---------- | ----------- |
| Node.js    | 22 LTS      |
| pnpm       | 10.x        |
| Python     | 3.12        |
| PostgreSQL | 17 (Docker) |
| Redis      | 7 (Docker)  |

Exact pins live in `docs/versions.md` and in the lockfiles. See the version policy in `CLAUDE.md`.

## Local development — quickstart

```bash
# 1) Toolchain + infrastructure
pnpm install
cp .env.example .env            # set POSTGRES_PASSWORD (and DATABASE_URL to match)
docker compose up -d            # PostgreSQL 17 + Redis 7 (localhost-only)

# 2) Schema + seeds + device roles. Use the PYTHON runner: it applies the same
#    migrations and then provisions the runtime roles (app_user, chain_writer)
#    with their device passwords from the keystore. packages/db/scripts/
#    apply-migrations.sh runs SQL only, so it cannot provision them, and a device
#    migrated that way cannot append to its clock chain - activation fails later.
cd apps/api
DATABASE_URL=postgresql://pharmaos:<password>@localhost:5432/pharmaos \
  python -m pharmaos_api.cli migrate

# 2b) The API connects as `app_user`, the least-privilege role step 2 provisioned,
#     never as the owner: readiness reports "degraded: runtime_role_owner" on an
#     owner connection, and an owner connection can edit the audit ledger the
#     triggers exist to protect. The password is the one the migrate step stored
#     in the keystore (DB_APP_PASSWORD).
#     DATABASE_URL=postgresql://app_user:<DB_APP_PASSWORD>@localhost:5432/pharmaos

# 3) Backend (Python 3.12)
python3.12 -m pip install -e "apps/api[dev]"
python3.12 -m pharmaos_api.cli bootstrap-admin --username admin --full-name "مالك النظام"
python3.12 -m uvicorn pharmaos_api.main:app --host 127.0.0.1 --port 8000

# 4) Web login shell
pnpm --filter @pharmaos/web dev   # http://localhost:3000 → RTL login
```

### Walking-skeleton hardware test (M12)

Scan → FEFO sale → ESC/POS receipt (+ cash-drawer pulse), fully offline:

```bash
python3.12 -m pharmaos_api.cli bootstrap-branch --name "الفرع الرئيسي"
python3.12 -m pharmaos_api.cli skeleton-demo-data
# with a network thermal printer (port 9100):
python3.12 -m pharmaos_api.cli skeleton-sale --barcode 6224000000017 --qty 2 --print-host <PRINTER_IP>
# without a printer (writes raw ESC/POS bytes for inspection):
python3.12 -m pharmaos_api.cli skeleton-sale --barcode 6224000000017 --qty 2
```

### Verification gates (same as CI)

```bash
DATABASE_URL=... packages/db/scripts/verify-up-down.sh     # migrations up/down/re-up
cd apps/api && python3.12 -m pytest tests -q               # full suite (needs TEST_DATABASE_URL; PostgreSQL 17)
python3.12 -m ruff check src tests && python3.12 -m black --check src tests && python3.12 -m mypy src
```

Root scripts: `pnpm build`, `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm format`.

## Status

**Phase 0 (Foundations) complete** — 12/12 milestones including the walking skeleton.
**Phase 1 (Core MVP) code-complete** — M1..M11: auth/RBAC/users, branch settings,
medication catalog (Arabic full-text search), a 27,618-row Egyptian catalogue seed whose
redistribution rights are NOT proven (see docs/catalogue-provenance.md - it is not CC0 and
the repository does not claim a licence for it), inventory (FEFO batches +
derived cache + drift self-heal + expiry sweep), full POS (unit switching,
mouse-free flow), ESC/POS receipt printing + cash drawer, and cash sessions with
the end-of-day Z-report.

**Phase 2 (Business + Egyptian compliance) code-complete** — M1..M12: full
supplier management and purchase orders; 2D pack serials (captured on receive,
batch-matched at dispense); deep batch tracking (expiry alerts, auto-quarantine,
reports); customers and loyalty (earn and redeem); VAT per tax profile; returns
as credit notes (quarantine-by-default returned stock) with a payments ledger;
prescriptions and an append-only controlled-substance register; expenses
(reconciled with the cashier Z-report); and the ETA e-receipt and EDA
track-and-trace outbox modules (Port/Adapter with a local simulator; real
acceptance **pending credentials**). See **`docs/phase2-acceptance.md`** for the
acceptance-criteria harvest.

**Phase 3 (Analytics) code-complete** — P3-M1..M8: the /reports dashboard
(sales, inventory, expiry & waste, P&L with COGS frozen on each sale line, supplier
performance, customer RFM analytics — Recharts, CSV export, permission-tiered
tabs), the smart alerts engine (12 rules per `ALERT_RULES`, dedup + lifecycle,
boot/CLI/on-demand evaluation), and the notifications system (in-app bell +
center, desktop toasts, email queued behind a provider gate). The acceptance
criteria are harvested in **`docs/phase3-acceptance.md`** — including the
"< 3s daily report" performance guard (42 ms measured at pilot scale) and the
automated OWASP gate.

Remaining before pilot sign-off: the on-device hardware pass —
follow **`docs/pilot-checklist.md`** on the pharmacy machine.
See `docs/versions.md` for the pinned version matrix and upgrade log.

## First run: known gaps (as of 2026-12-20, branch `firstrun/login-branch-path`)

- **No receipt frame in the journey evidence.** The sale is recorded and `POST
/api/v1/pos/invoices/{id}/print` renders through `printing/escpos.render_receipt`
  and then `send_raw` to a printer host. This sandbox has no printer, so the
  rendered ESC/POS bytes and the 80 mm output have not been captured. Capturing
  them needs `render_receipt` called for a real invoice with the send step stubbed,
  plus whatever `harness/check-receipt-print.mjs` uses to lay the sheet out.
- **No 390 frame of the wizard's till step.** The 390 pass ran after the branch
  already existed, so the step it lands on is the printer step.
- **`setup_complete` is not reachable here.** Its printer test needs paper and a
  person to confirm it, so the home strip's "setup finished, drawer closed" arm is
  proved by `first-run-strip.test.tsx`, not by a frame.
