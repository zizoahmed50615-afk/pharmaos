# PharmaOS Mobile — owner decisions closed (R1)

Status: **decided for execution.** Basis: the owner's authorization relayed on 2026-12-07
(9pm), which delegates every product and technical decision on this project to the assistant on
the condition that each choice is the best long-term option.

**The limit of that delegation, written beside it because this is the one place in the tree that records a
grant wide enough to be misread:** it covers executing this project's decisions. It does **not** move the
scope boundary - what 1.0 is, what is deferred, and the naming rule are `docs/SCOPE.md`'s, and a reader
looking here for permission to change them has found the wrong document. That authorization is what closes
the plan's owner-pending rows (D2, D15ب, D18, D19, D21) below. Rev 5.9 is not revised and no new
spec is written; this file is the decision log only.

Provenance: the owner decision document dated 2026-12-05 **exists**. It is the owner's
review of Rev 5.8, sent over Telegram on Dec 5 at 8:48pm and relayed here as
`message-0089ca6c.txt`. **That file is not in this tree**, so the evidence for every decision below cannot
be opened from a clone - it is named here rather than removed, because a decision log that hides its source
is worse than one that says the source is missing. It closes:

- **D1 — conditional approval.** R1 is a formal exception to Non-Goals: Android only,
  read-only, LAN only, the eleven routes of §6.2, no offline write, no remote access. The
  _start_ of R1 is deferred until the current Phase 5 core is stable and delivered, no Phase 5
  item is traded away for it, and no production execution starts before the M0 gates and the
  written owner decisions.
- **D20 — first users are inside the pharmacy:** the branch manager and the pharmacist on the
  pharmacy LAN. Remote owner access is unsupported in R1, is a later separate phase with a
  managed VPN as the first option, and must not be promised in R1.

The same document recommends **D18-B** (90-day leaf, root key under SYSTEM) pending the G1b/G1d
renewal and restore evidence, which is the shape recorded below.

Scope note: that document defers the _start_ of R1; the owner's 2026-12-07 authorization relays
full execution and supersedes the timing only. The R1 scope constraints above stand and are what
is being built. Authorship of the file is as relayed by the parent agent; it is not independently
authenticated here.

| #    | Question                                                               | Decision                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | One-line rationale                                                                                                                                                                                                                             |
| ---- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D2   | Where the mobile client connects from                                  | **LAN only in R1.** Caddy terminates TLS on `:8443` and exposes only the mobile routes; the API stays on `127.0.0.1:8000`. Remote access is a later, separate phase with a **managed VPN** as the first option, never an internet-facing gateway.                                                                                                                                                                                                                        | A public certificate (DNS-01) needs a CA, DNS and an internet-reachable name that an offline pharmacy does not have; a VPN keeps the trust anchor and the attack surface unchanged when remote access is added.                                |
| D15ب | Whether financial redaction is generalized to the web/desktop channels | **Yes — one redaction function applied at read/delivery time on every channel** (mobile, web pages, desktop delivery, email once a real provider exists), driven by the recipient's permissions. Shipped as its own change with its own snapshot tests, not folded into mobile work.                                                                                                                                                                                     | Two redaction rules that disagree are a permanent leak: the recipient's permissions must be the single input, and today the pharmacist already sees `discrepancy`, `discount` and `invoice_number` on web screens.                             |
| D18  | PKI shape                                                              | **(ب) long-lived leaf + root.** Root key under SYSTEM/Administrators only; leaf 90 days, re-issued on demand by the SYSTEM task when the address changes; no intermediate, no generations directory. Root and leaf are both P-256. Re-test the chosen shape after G1b/G1d before production.                                                                                                                                                                             | A compromised intermediate key can mint leaves for its whole 365-day life, so the intermediate adds a longer exposure window without removing a capability the operator account does not already have.                                         |
| D19  | Network client in React Native                                         | **Replace the OkHttp factory** (`OkHttpClientProvider.setOkHttpClientFactory` from `MainApplication`) with a client whose `X509TrustManager` reads the PharmaOS root at runtime; keep `expo/fetch`, `WebView` and any library carrying its own client blocked, and `cleartextTrafficPermitted=false`. If G1c shows `fetch`/`XHR` do not pass through the factory on RN 0.88, fall back to the native network module (option B) **without** redesigning the trust anchor. | One pinned client with no native module is the smallest surface that still guarantees every request is checked against the runtime root; the fallback costs 5–8 days but changes no security property.                                         |
| D21  | Device ownership                                                       | **Shared device owned by the branch.** `mobile_devices` carries no `owner_user_id`; a manager approves the device and each person signs in with their own session.                                                                                                                                                                                                                                                                                                       | A pharmacy phone is branch equipment: a shared device keeps working when a pharmacist leaves, and revoking one user's access must not take the device off the shelf. A per-user device needs a different revoke path and strands the hardware. |

Notes that travel with the decisions:

- **D19 is conditional on evidence, not on preference.** G1c is the test that decides which of the
  two implementations ships; the trust design is identical either way.
- **D18 keeps the G18 comparison on record.** The comparison is written in M0ب before the PKI is
  built, and G1b is run against both shapes so the chosen one has a measured renewal/rollback
  cycle behind it.
- **D15ب does not license touching the web in this session.** It records the decision so the
  mobile redaction (§6.3) and the web redaction converge instead of diverging; the web change
  lands as its own reviewed change with G9-Desktop evidence.
- D1 and D20 are recorded by the owner's 2026-12-05 review (quoted above) and are unchanged here;
  only its deferral of R1's start is superseded by the 2026-12-07 authorization.

## Execution findings — where Rev 5.9 meets the code at `1f2470b`

Recorded because the plan's mechanism did not survive contact with the real code. Each is a
correction of the mechanism, not of the intent, and each is covered by a test.

| #   | What the plan assumes                                                                                | What the code does                                                                                                                                                            | Decision taken                                                                                                                                                                                                                                                                                                                      |
| --- | ---------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| E1  | §5.1: each route declares `auth_mode` and the shared parser reads it (a route dependency is implied) | FastAPI 0.139 runs the app-level `branch_scope_guard` **before** any route dependency, so a dependency-based declaration is shadowed and a cookie would win on a mobile route | The declaration lives on the **route object** (`MobileRouter.add_api_route` sets `route.auth_mode`); `deps.route_auth_mode()` reads it inside `_extract_access_token`. A test fails if any `/api/v1/mobile` route is undeclared.                                                                                                    |
| E2  | §7.1: the API client is generated from OpenAPI at build time                                         | `create_app` sets `openapi_url=None` (deliberate: no self-describing surface on the device)                                                                                   | The device keeps no schema endpoint. Client generation gets its schema from an explicit **CI export step** (`python -m pharmaos_api.cli openapi-export`), never by re-enabling `openapi_url`. Until that step exists, the client is hand-typed against §6.2 and a contract test compares the client's paths with the served routes. |
| E3  | §6.2: `/mobile/shortages` filters by `severity`                                                      | `shortage_items` has **no severity column** (status + timestamps only)                                                                                                        | Severity is **derived** server-side: open for more than 7 days = `critical`, open = `warning`, otherwise `info`; the filter uses the same expression, so field and filter cannot disagree. Adding a column stays a product decision for R2.                                                                                         |
| E4  | §6.2: inventory rows are soft-deletable like the rest                                                | `branch_inventory` has no `is_deleted`; only `medications` does                                                                                                               | Queries filter `medications.is_deleted` and treat a missing `branch_inventory` row as zero stock, which is the same rule the web uses.                                                                                                                                                                                              |
| E5  | §2: `mobile.access` is a new permission added through the official path                              | The RBAC matrix test pinned 49 permissions / 129 grants                                                                                                                       | `permissions.ts` gained `mobile.access` (super_admin, branch_manager, pharmacist); the seed was regenerated (50 permissions, 132 grants) and `tests/test_rbac.py` updated to the new counts — code stays the source of truth.                                                                                                       |
| E6  | §6.3: the pharmacist must not see financial params                                                   | The mobile channel is the only one redacted today; web/desktop still show `discount`, `invoice_number`, `discrepancy`                                                         | Kept D15b as its own change: mobile redacts now (deny-by-default allowlist), web/desktop is a separate reviewed change with G9-Desktop evidence. The divergence is deliberate and tracked, not silent.                                                                                                                              |
| E7  | §6.2: a branch outside `accessible_branch_ids` returns `E-MOB-006`                                   | `branch_scope_guard` is an app-level dependency, so it refuses a foreign `branch_id` with `E-AUTH-002` before the handler runs                                                | Accepted: the guard's earlier refusal is the stronger behaviour (nothing reaches the handler). The mobile client treats `E-AUTH-002` on a mobile route that carried `branch_id` as "branch not allowed" and `E-MOB-006` as "choose a branch"; a test pins both.                                                                     |

| E8 | A mobile route is authorized by the same web Bearer token | A mobile token now carries `aud="pharmaos-mobile"`, `dsid` and `mtv`, and `decode_token` validates the audience inside the decode path. A web Bearer on a mobile route is a 401, and a mobile token on a web route is refused before the user lookup. | Mobile HTTP tests mint a real device session (device row + `device_sessions` row + token); a cookie-only request stays 401. `test_bearer_beats_cookie_on_mobile_route` proves the Bearer wins when both are present. |
| E9 | Refresh grace re-send (plan §5.5): a retried refresh inside 60s returns the same pair | Not implemented. Reuse of a rotated refresh token revokes the whole session family and audits `refresh_reuse`. | Deliberate deferral: the grace path needs an encrypted at-rest copy of the new refresh token (`grace_token_enc`), which is a separate change with its own encryption-key handling. The failure mode without it is "sign in again", never a silent second session. |
| E10 | `mobile_token_version` is read by the mobile path | `models/user.py` had no such column, only the migration's. | Column added to the ORM model so `mtv` comparison is typed; migration remains the source of truth. |
| E11 | `preauth_scope` needs an explicit allowlist in `main.create_app` | The app-level `branch_scope_guard` is already a no-op for a request that references no branch or entity id, and every preauth body is `extra="forbid"`, so a stray `branch_id` is rejected with `E-VAL-001` before any scope logic. | No new allowlist added; the seven preauth modes are named in `deps.PREAUTH_MODES` so the exception is readable and testable rather than implicit. |
| E12 | Our mobile migration keeps its original version `20261207000100` | The owner's COGS commit added `20261207000100_sale_line_unit_cost_snapshot.sql` — the same version key. The runner records one and treats the other as applied, so the mobile tables would silently never be created. | Ours renumbered to `20261208000100_mobile_devices_pairing` (down file too) and `SUPPORTED_SCHEMA_VERSION` bumped to match; verified by applying all 52 migrations to an empty database and seeing both run in order. |
| E13 | The pairing QR is produced by the desktop from the PKI store | No PKI exists in the API yet (that is M0ب), so there was nothing to build a QR from. | Two settings — `mobile_gateway_url` and `mobile_root_cert_path` — feed `pairing_qr_context()`; `pairing/start` returns `qr` (base_url, pair_code, root_pem, spki_sha256) plus `qr_ready`. With them unset the desktop shows the code and says why there is no QR, instead of drawing one that leads nowhere. |
| E14 | The phone's status token comes from the QR | The plan's QR carries the code; the status token is the phone's own 32-byte secret (`/pair/complete` stores its hash and refuses a different one for the same attempt). Our first client draft read `status_token` from the QR, and passed a timestamp as `client_attempt_id`, which the server rejects as a non-UUID. | Client corrected: it generates a 32-byte base64url status token with `expo-crypto` and a real UUID attempt id. Caught by contract reading, not by a device run — nothing has run on a phone. |
| E15 | The PKI arrives with the Windows installer (M0ب) and the QR reads it from there | Nothing in the API could produce a certificate, so `pairing/start` had nothing to put in a QR and the phone had nothing to pin. | `services/pki_service.py` + `pharmaos-api pki init \| issue-leaf \| status \| caddyfile`: P-256 root (10 years, `CA:true` pathlen 0, key written 0600) under `%ProgramData%\PharmaOS\pki` (or `PHARMAOS_PKI_DIR`), a 90-day leaf with the LAN address as a SAN and `serverAuth` EKU (D18-B), a leaf-then-root chain file, and a generated Caddyfile that serves only `/api/v1/mobile/*`, `/api/v1/auth/mobile/*` and `/api/v1/health` on `:8443` and 404s everything else. Seven tests cover the chain, the SAN, the 90-day window, key permissions, `status`, and the gateway allowlist. |
| E16 | The web typecheck was failing on 322 pre-existing errors | The errors were an artefact of a partial install in this sandbox (`packages/ui/node_modules` absent, so `react` types did not resolve inside shared components and `BadgeProps` collapsed). | Not a code problem and nothing to suppress: a full `pnpm install --frozen-lockfile` at the repo root makes `tsc --noEmit` clean for the whole web app, including the new devices page. Recorded so nobody chases a phantom type conflict. |

## E17 — Restore re-approval: code + device key, no new pairing (2026-12-08)

Plan §5.4 leaves the exact proof unspecified. Chosen: the desktop mints six
digits (hashed at rest, 10-minute TTL, single use) and the phone proves both
the digits and possession of its existing device key over a nonce with purpose
`reapprove`. Why: the device is parked because its session was revoked, so a
permission cannot be the check; a code alone would let anyone who reads the
screen take the device over, and a key alone would re-approve automatically
after a restore the manager may not have intended. Both together match how
pairing already works, so there is one proof model to reason about.

Rejected: re-running pairing (wipes app data and needs the QR again) and an
owner-level session token on the phone (it is exactly what was revoked).

## E18 — The ten error states, offline, and what a revoked device keeps (2026-12-08)

The plan names the ten `E-MOB-*` codes and their client behaviour (§5.6) and
requires a full cache wipe on logout, revocation and user switch (§5.7), but it
does not say where that lives in the client. Chosen: one table in
`apps/mobile/src/errors.ts` mapping code → screen + action, applied by a single
subscriber on the TanStack query and mutation caches. Why: per-screen error
handling is how a revoked device keeps showing pharmacy rows — one screen that
forgets to check is enough. A table plus one router means a code added to the
server registry has exactly one place to land on the phone, and
`tests/test_mobile_error_map.py` fails if the two sides drift.

Offline gets its own client-side code, `E-NET-001`, instead of reusing a server
code. Why: §9 says the app shows what is already in memory when the LAN drops;
labelling that as a server failure would either hide cached data behind an error
or mislead the user about what broke. Cached rows stay on screen with the
last-fetch time and a stale marker past 60 seconds, and the app says plainly
that it is offline.

On a wipe, the pinned root certificate is kept (it is a public certificate, not
a secret, and keeping it means re-pairing needs no new QR scan). Everything
else goes: cached rows, access and refresh tokens, the remembered username and
the chosen branch. A factory reset clears the certificate.

## E19 — Evidence in place of a device run (2026-12-08)

No Android SDK, Gradle or phone exists here, so every device-bound claim is unproven. Rather
than leave that as a footnote, the gaps are split in two. What a static check can prove is
proven automatically and re-proven on every run: routes match the server, every route is
reachable from a screen, every `E-MOB-*` has a phone behaviour, every Arabic key resolves,
the app typechecks. What only a device can prove is written as a run sheet
(`apps/mobile/modules/pharmaos-device/UNVERIFIED.md`): nine numbered checks, each with the
command, the expected result, what to record, and the fallback if it fails (D19 option B for
pinning). Why: a caveat list tells the reader the code is unfinished; a run sheet tells them
what to do on Monday, and the automated half means the run sheet cannot silently rot.

## E20 — The mobile app installs on its own, and the delivery says so (2026-12-08)

`apps/mobile` is deliberately not a member of `pnpm-workspace.yaml`. React Native needs a
hoisted `node_modules` for Metro to resolve modules, and adding an Expo app to this workspace
would mean changing the root lockfile and the resolver settings — neither of which can be
tested here without an Android toolchain. So the mobile app keeps its own install, and every
delivery instruction now installs it explicitly before typechecking it. Why it matters: the
first version of the apply steps ran `pnpm install --frozen-lockfile` at the root and then
`npx tsc` inside `apps/mobile`, which would have failed on a clean machine because the root
install never touches that package. The instructions were wrong, not the code.

The "duplicate @types/react" report was checked again on a clean install: the root store holds
a single `@types/react@19.3.3`, web and packages/ui both pin 19.3.3, mobile pins ~19.3.0
against react 19.3.0 in its own tree, and `tsc` for the web app reports 0 errors. There is no
duplicate to resolve (E16 stands).

## E21 — How a restore reaches the mobile review (2026-12-08)

The review that parks every device after a restore existed and was tested, but nothing called
it: `restore_to_cluster` never invoked it, so a real restore would have left devices approved
and sessions alive — the exact hole G13 and R1 acceptance condition 7 exist to close.

Chosen: the restore writes a marker file in the pgdata directory before the live cluster is
stopped, and the API applies the review at boot, before it serves anything, then clears the
marker. Why a file and not a database flag: a flag written into the restored database is
restored with it, and a flag written before the swap is destroyed by the swap. The marker sits
beside the data, not inside it. Why at boot rather than inside the restore function: the API
is stopped and restarted around the swap anyway, so the boot path is the one place that runs
before the first mobile request; a second implementation inside the restore would be a second
thing to keep correct. A rolled-back or aborted restore clears the marker, because the live
data came back as it was and no review is owed.

Tests: `tests/test_restore_review_wiring.py` covers the marker mechanics, the no-marker case
(a normal boot must never park devices), the parked-and-revoked outcome against a real
database, and the two orderings that make it safe — marker before the cluster goes down, and
review before the lifespan yields.

## E22 — An expired licence does not lock the staff out (G8, 2026-12-08)

`LicenseGateMiddleware` refused every POST in `STATUS_READ_ONLY` except
`/api/v1/license/activate`. That is stricter than the plan and it broke two things the plan
names: web `login`/`refresh`/`logout` were refused (plan §6.5 line 510 already calls this a
standing defect), and both device re-approval paths were refused — which would leave every
phone of a pharmacy parked in `pending_reapproval` after a restore with no way back until the
licence was fixed. That is the licence policy blocking the repair it exists to protect.

Chosen: one `READ_ONLY_CONTROL_PLANE_POSTS` set in `middleware.py`, checked in the READ_ONLY
branch **and** the dynamic-expiry branch, holding the plan's list exactly: web `login`,
`refresh`, `logout`; mobile `login`, `refresh`, `logout`, `nonce`; `mobile/barcode/lookup`;
`mobile/device/reapprove`; plus `POST /api/v1/devices/{uuid}/reapprove/start` by shape. New
pairing stays refused (`pairing/start`, `pair/complete`, `pairing/{id}/approve`), `pair/status`
is a GET the gate never touches, and in `UNLICENSED`/`TAMPER`/`KEY_LOST`/`CLOCK_ERROR` the gate
still refuses before the handler — a restore that brings back a broken licence is repaired
through the licence path, not through re-approval.

One naming difference recorded rather than papered over: G8 says `POST /pos/sales`; this
codebase's POS write is `POST /api/v1/pos/invoices`. The test asserts the real path.

Tests: `tests/test_mobile_license_modes.py` (35) — a phone signs in, refreshes and logs out in
READ_ONLY; a web session logs in and out; barcode lookup reaches its handler (404 for an
unknown code, not a licence refusal); a parked device completes the full re-approval cycle;
new pairing and a POS write are 403 `E-LIC-002`; the dynamic-expiry branch behaves the same;
and TAMPER/KEY_LOST/UNLICENSED refuse all nine probed mobile paths with the right `E-LIC-*`.

## E23 — The 60-second resend window is real, not just documented (G23, 2026-12-08)

Rev 5.9 §5.5 promises that a resent refresh inside 60 seconds returns the same successor
token, and stores the successor encrypted in `grace_token_enc` with `grace_until`. The schema
had both columns; `refresh` never wrote them and treated any reuse of a rotated token as
theft, revoking the whole family. So a phone whose T2 response arrived after a T3 response was
left with a dead token — the exact failure 5.5 was corrected to prevent.

Chosen, against the written contract in §5.6:

- new `services/mobile_grace.py`: `v1 || key_id(1) || nonce(12) || ciphertext+tag`,
  DEK = HKDF-SHA256(`ENCRYPTION_KEY`, salt `pharmaos/grace/v1`, info `session_id|family_id`),
  AAD `session_id|family_id|user_id|device_id`. A row copied to another session or user does
  not decrypt;
- rotation writes the successor into `grace_token_enc` in the same statement that supersedes
  the old row, so the token is readable for exactly the window and never after;
- a resend inside the window returns that same successor plus a fresh access token and logs
  `refresh_replay`; outside it the family is revoked and `refresh_reuse` is logged;
- a decrypt failure logs `grace_decrypt_fail` and answers `E-MOB-001` **without** touching the
  family: a missing key is a server fault, not client reuse;
- a resend never revives a successor that is revoked or expired, and never survives a bumped
  `mobile_token_version`.

Concurrency: the rotation now takes the session row `FOR UPDATE` and the supersede is a
conditional `UPDATE ... WHERE state='active' RETURNING`. Two simultaneous requests therefore
serialize: the second one sees `superseded` and answers as a resend instead of racing into a
second session or into revoking a family it mistook for reuse. The partial unique indexes on
`(family_id)` and `(device_id)` remain the backstop.

The old test that asserted immediate reuse → 401 was wrong under the corrected contract and
was replaced by three: rotation kills the old access token, a resend inside the window returns
the same token in either arrival order, and a resend after the window revokes the family.

Tests: `tests/test_mobile_session_cases.py` (16) plus the rewritten cases in
`tests/test_mobile_auth.py`.

## E24 — A retried login lands, and a password change cuts the phone (G6, G5, 2026-12-08)

Two holes the gate rows name, both found by writing the tests:

1. **Retried login.** `login` inserted a new active session for the device without retiring the
   previous one, so the second login hit `uq_device_session_active_device` and returned 500.
   The phone whose first response was lost could not sign in at all. Fixed: login revokes the
   device's existing active and superseded sessions (and their grace tokens) in the same
   transaction before opening the new one, and records how many it replaced in `login_ok`.
2. **Password change.** `reset_user_password` bumped `token_version` only, which is the web
   counter. A paired phone kept working after a password change. Fixed: it now bumps
   `mobile_token_version` too and audits `token_version_bump` with
   `reason=password_reset`, `channel=mobile`. Web logout still does **not** touch the mobile
   counter — G5 requires exactly that asymmetry.

## E25 — The paging cap says what to do, and the snapshot is the guard (G21, G9-Mobile, G10, 2026-12-08)

`paging()` refused `skip > skip_max` with a bare 422 `E-VAL-001`. G21 requires the cap to carry
the way out, so the refusal now says `أول 500 — استخدم التصفية.` and returns
`{skip, skip_max}` as details.

G21's guarantees are now tested as written, and only as written: no duplicate inside a page, at
most one duplicate when a row is inserted at the page boundary, at most one miss when a row is
deleted there, `has_more` false on the last page. "No misses in general" is not asserted,
because offset paging cannot promise it and the plan does not claim it.

For G9-Mobile/G10 the redaction gate is now measured on the wire per role, not argued from the
code: `tests/test_mobile_redaction_snapshots.py` probes nine mobile routes as a `pharmacist`
(holds `mobile.access`, not `reports.financial`) and as a `branch_manager` (holds both), and
walks each response for financial keys. The pharmacist sees none on any route; the manager sees
`cards[].key=inventory_valuation` on the dashboard and `items[].valuation` in inventory — which
is what gives the pharmacist result teeth. The observed shape per (role, route) is pinned in
`apps/api/tests/snapshots/mobile_redaction.json`, so a new field on a mobile route shows up as
a diff instead of passing quietly.

## D53 — Cost, purchase price and margin are financial data on every channel (2026-12-10)

Owner decision, relayed 2026-12-10. The rule was inconsistent: the mobile channel
already hid cost from roles without the financial permission, while the web
shipped inventory valuation and batch purchase prices to anyone holding
`reports.inventory` or `inventory.view`, and a purchase-price correction was
gated by a stock permission alone.

The rule now: **a payload field or an action that reveals cost, purchase price or
margin requires the financial permission, on every channel, and nothing else
gates it.** Concretely:

- `GET /reports/inventory/valuation` requires the financial permission itself —
  the report is entirely quantity x purchase price, so there is nothing left to
  show a role without it.
- The general inventory reads (`/inventory/batches`, `/inventory/batch-report`,
  `/inventory/expiry-alerts`, `/reports/inventory/expiry-waste`) stay open to
  `inventory.view` / `reports.inventory` and blank the money fields for a role
  without the permission, through `services/financial_redaction.redact_fields`.
  A cashier keeps stock, quantities and expiry dates; cost, value and margin
  arrive as null.
- The two writes that set a purchase price — `PATCH /inventory/batches/{id}` and
  `POST /inventory/receive` — require the financial permission on top of their
  stock permission.
- Web gates the cost columns, the batch-report capital figures, the expiry-waste
  values and the "edit purchase price" control with the shared
  `canSeeFinancial(role)` probe, so no screen offers a control the API will
  refuse.
- Mobile already read through the same probe; it needed no change and its
  redaction snapshots stay green.

Reason: purchase price is not needed at the counter, and the role that sets cost
is the role that answers for margin; one rule on every channel beats a mobile-only
exception.

No permission is added or renumbered: this reuses `reports.financial`, so the
matrix stays at 54 permissions / 144 grants.

## Drawer counter (`cash_sessions.till_id`) stays nullable — with a precondition

Decided 2026-12-12, on the owner's instruction: `till_id` stays nullable. A device
with one drawer does not have to name it, and a schema that forces a picker today
would add a step to every open for a pharmacy that has exactly one counter.

The condition attached to that: **before a branch runs more than one registered
till, opening a drawer on that branch must require choosing the counter** — no
silent default, no "first till wins". The reason is the Z report and the cash
count: they are per-till, and a drawer opened without a counter cannot be
reconciled against either, so the money trail breaks exactly where it matters.
Recorded here as a precondition on multi-branch/multi-counter rollout, not as an
open defect in the current single-counter device.

What already holds (F-06b): once a session is closed its `till_id` is frozen, so a
closed drawer cannot be moved to a different counter after the fact.

## Update packages are signed with their own vendor key (F-07b)

Decided 2026-12-12. An update package carries a signed manifest: version, build,
channel, the schema it migrates to, the oldest version that may upgrade to it,
and every file with its size and SHA-256. `pharmaos-api update verify` proves it
with the vendor's Ed25519 key before anything is stopped, and the installer's
rollback path calls the same command — a rollback to a package we cannot prove
came from us is refused, not warned about.

The update key is **not** the licence key. A licence key that leaks must never be
enough to publish an update, and retiring the update key must not invalidate
every licence on every device. Same shape, separate kid, separate bake.

Baking the owner's real key is two lines in `licensing/vendor_key.py`:
`UPDATE_PUBLIC_KEY_PEM` and `UPDATE_ACCEPTED_KIDS`. Nothing in the verification
path changes. Until they are set the value is `None`/empty and every update is
refused with `update_key_not_baked` — the pre-launch state, on purpose.

Rotation: bake the new kid alongside the old one in `UPDATE_ACCEPTED_KIDS` for
one release cycle, sign that release with the new key, and remove the old kid
once devices have taken it. Two kids accepted at once is a rotation window, not a
second trusted publisher: each still has to verify against the baked key.

## The cutover import: the format is ours, and it is unproven on a real export (2026-12-16)

The pilot pharmacy's own export came off the critical path on 2026-12-16, so the
cutover is built against a format we define, written down in
`docs/cutover-export-format.md`, and proved on a synthetic workbook
(`apps/api/tools/make_cutover_sample.py`). The services that do the writing
already existed and nothing in production called them;
`pharmaos-api import-cutover` is now the caller, and
`services/cutover_import.py` is the glue that adds a reader, the pack
conversion, per-line reporting and the re-run guard without adding a second way
to write stock, a second ledger or a second catalogue.

Four decisions inside it are worth keeping:

- **The pharmacy's pack size wins over the catalogue's**, and the disagreement is
  reported with both totals. Their shelf holds what they counted: three boxes of
  30 is 90 tablets whatever our catalogue believes a box of that name contains.
  The flag matters because the same name at a different pack size is either a
  different pack (the price per box is wrong) or a different medicine (the link
  is wrong).
- **A created item gets one sellable pack at the file's retail price**, through
  `catalog_service.upsert_packaging` (which gained `commit=False`, the flag
  `record_price` and `create_sale` already take) rather than through inserts here.
  A cutover that loads stock nobody can dispense is a data migration with a launch
  attached. One level only: the file prices the box, and splitting that price to
  invent a tablet price is how a 30-tablet box gets sold at a 20-tablet price. An
  item whose row carries no price gets no pack and is counted in the report. The
  proof is a test that imports the sample and rings up a sale of an imported item
  at the price in the file, in the file's unit.
- **A branch's opening balances post once.** A corrected file is re-uploaded to
  land the rows the operator fixed; the lots are recognised by (item, lot, expiry),
  and the customer and supplier passes are skipped and counted when the branch
  already carries opening balances. Without that guard the expected flow - import,
  fix two bad lines, re-upload - doubles every balance, and a pharmacy finds out
  when they reconcile, which is to say too late. Skipped rather than refused,
  because refusing would block the corrected stock rows the operator re-uploaded
  for.
- **Outstanding supplier invoices are one ledger entry each**, with the
  distributor's own number in `supplier_ledger_entries.reference` — the column
  added on 2026-12-16 for exactly this. A supplier with only a balance is one
  opening balance; where the file gives both, the invoices are posted and any
  difference is reported rather than averaged away.
- **A lot already on the shelf is recognised, not received again**, keyed on
  (item, lot number, expiry). That is what makes a corrected file safe to re-run.
  A corrected _quantity_ for an existing lot is a stock adjustment, not this
  import.

**Known limit, with its reason: this has not been validated against a real
pharmacy export.** The format is the one written down and the file it is proved on
is synthetic, so a real export will contain a column nobody predicted, a date
format nobody expected, or a sheet that is not a list at all. The alias table and
the rejection reasons are what make that a review rather than a rewrite. This is a
limit of the evidence and it is not a blocker: the path is finished, runs today,
and the first real file is a review of the alias table, not a rebuild.

Two further limits worth stating where a reader will see them: the change was
proved on the files that exercise it (`test_cutover_import.py`,
`test_pilot_import.py`, `test_pilot_import_apply.py`, `test_catalog_import_jobs.py`,
`test_import_interrupted.py` - all green against PostgreSQL 16.16 with the repo's
126 migrations), **not** on the whole suite, so the untouched parts are unverified
by this change; and the lots of a corrected re-run survive while the balances are
skipped, an asymmetry that is deliberate and is the reason the guard exists.

## A printed document carries the pharmacy's local time in the local format; an export carries ISO (2026-12-16)

The 80mm receipt printed UTC in ISO - `2026-12-16 21:45` for a sale rung up at 23:45 in
Cairo - because `created_at_display` formatted the stored instant itself, in three separate
places. Two rules follow, and they are deliberately separate:

- **A printed customer document** shows the pharmacy's local time, resolved from the IANA
  zone at render time (`timeutil.receipt_datetime_display`, `Settings.device_timezone`,
  Africa/Cairo by default), in the shape a customer reads: `DD/MM/YYYY HH:MM`. Never a fixed
  offset - Egypt has moved in and out of DST inside the last decade and will again - and never
  ISO: a locally correct time printed as `2026-12-16` is still a wrong document on paper.
- **An export is data, not a document.** CSV cells and filenames stay ISO, and every date
  that leaves the API in a payload stays ISO for the client to format. An ISO date in an
  export is correct and must not be "fixed" into a local format: the local human format
  belongs on a document a customer keeps, and nowhere else.

The instant is stored once, in UTC, and the e-receipt payload and the QR keep UTC
(`issued_at`, the QR content). Only the printed string is localised.

When the device's zone is not the configured market zone, the product prints the device's
time - a receipt that disagreed with the day's takings would be the worse defect - and says
so: a warning on every receipt render, and one line in the shell once per session. It never
corrects the clock on its own.

## 17 December 2026 - celery and the nightly backup task are out of scope for the API gate

The API gate's chunk 53 runs `tests/test_gate_environment.py`, which exists to catch a missing
dependency before a test run silently proves less than it claims. One of its probes reads the
nightly backup task out of `pharmaos_api.celery_app` and checks the task is registered, which needs
`celery` importable.

In the gate image it is: the image installs the `cloud` extra. On the development and CI boxes this
gate has been run on tonight it is not, and cannot be - `pip install` fails in that sandbox - so the
probe reported `ModuleNotFoundError` and chunk 53 went red on every run. That red was described as
"environmental" and waived, which was the wrong shape: a red that nobody can act on teaches people
to read red as noise.

**Decision: the capability is OUT OF SCOPE for this gate, and the test skips with that reason
rather than erroring.** The list is `gate_environment.OUT_OF_SCOPE`, one entry, with the reason
attached. `test_the_gate_environment_can_do_what_it_claims` skips for a name in that list;
`test_no_capability_is_missing_at_all` excludes those names from its assertion. Every other probe
still fails the run, because a missing dependency is what that file is for.

The nightly task is not untested by this: it is exercised by the image build, which has the
dependency. What is out of scope is _this_ gate asserting it on a box that does not.

## 18 December 2026 - a skip is not a pass, so the chunked runner does not start without a database

`apps/api/scripts/run-suite-manifest.sh` reported "22 of 22 chunks" while it could not see 19 test
files and was turning a cluster-restore proof into seven skips. Two causes, both silent: the manifest
writer globbed `tests/test_*.py` without recursing, so everything one directory down was never in the
manifest; and the runner exported `PYTHONPATH` but not `PGBIN`, so the tests that start their own
PostgreSQL cluster hit a module-level skipif that says "needs PostgreSQL server binaries" and skipped.

A skip in a chunked run is indistinguishable from a pass in the totals. That is the whole danger: the
number was not wrong about what it measured, it was wrong about what it claimed to measure.

**Decision: the runner walks the tree, and it refuses to start without the server binaries.**
`PGBIN` defaults to `/tmp/pgb17/bin`; if there is no `initdb` there the runner exits 1 and says why,
rather than producing a green that measured less than the suite. The file set is a ratchet in
`tests/test_suite_manifest_covers_the_tree.py`: every test file in the tree must be in the manifest,
nothing stale may remain, and the chunks must partition the files exactly once, so a directory the
glob cannot see turns the suite red instead of quietly shrinking it.

**A skip is not a pass, so this run does not start** - the runner's own words, and the rule for any
instrument in this repo that cannot measure what it is about to report.

## 18 December 2026 - a guard ships with the three cases that show it fires on the thing and only the thing

`test_only_the_named_boundaries_commit` scanned lines of `apps/api/src` for `.commit()` and skipped
only comment lines. It fired on a docstring that documented the rule, and cost a certification pass
on `d19c17c` before anyone looked at what it had caught. A docstring is not a commit and a string
literal is not a commit, and a line scan cannot tell them apart. A guard that fires on prose teaches
the next person to delete the prose.

**Decision: a check that guards behaviour reads the syntax, not the characters, and ships with three
cases proven in the same commit.** For this one: the real tree green; a file whose docstring and
string literal both contain the call green, so prose is silent; a real call appended to that same
file red, naming file and line; the probe removed, green again. The same shape applies to the manifest
ratchet (planted file one directory down: red, naming it) and to every guard that follows.

The reason is not tidiness. A guard is only worth its red if the red is about the thing it names, and
the only way to know that is to have watched it be silent on the near miss.

## 18 December 2026 - a guard that cannot run says so and stops

Two guards in this repo learned the same rule on the same night, from opposite directions.

`apps/api/scripts/run-suite-manifest.sh` was reporting "22 of 22 chunks" while it could not see
19 test files and was turning a cluster-restore proof into seven skips, because it exported
`PYTHONPATH` but not the PostgreSQL server binaries. Without them the cluster tests do not fail -
they hit a module-level skipif that says "needs PostgreSQL server binaries" and skip, and a skip in
a chunked run is indistinguishable from a pass in the totals. It now refuses to start: no `initdb`
in `PGBIN`, no run, and the message says why.

`apps/api/tests/conftest.py` had no per-test timeout at all, so one draft test that failed a step
the sale no longer takes - its `pytest.raises` never fired, its session was never closed, and the
fixture's truncate waited on that session's row locks - stalled the whole suite indefinitely. The
only thing above it was the gate's per-chunk timeout, and a chunk that times out is reported
"retryable" and retried, which reads as a flake rather than a hang. There is now one timeout per
test (`PHARMAOS_TEST_TIMEOUT`, default 150s), it names the test it stopped, and on a platform
without `SIGALRM` it prints that the guard is INACTIVE instead of implying coverage it does not
have.

**Decision: an instrument that cannot measure what it is about to report must say so and stop, not
report a smaller number as if it were the whole one.** A skip is not a pass, and an unarmed timeout
is not a timeout. The failure mode both guards were built to prevent - a green that measured less
than it claimed - is exactly what an unguarded, unstated limitation produces.

## A figure's label is the quantity under it, and a drill reproduces its figure (2026-12-22)

Three screens stated a number under a word that described a different quantity: a head total
that counted an invoice once per line it sold, «عدد الفواتير» on the Z-report that counts tender
lines for a split sale while the reports count invoices, and «إجمالي المرتجعات» above a table
that lists only the money paid out, not the refunds that cancelled debt.

**Decision: a label states exactly the quantity its value is.** «عدد الفواتير» counts invoices
everywhere; if tender lines are wanted, that is a second figure with its own label. The same
rule binds a drill: it must return the operations the figure counted and a total equal to the
figure, or it must say what it is instead. A drill that opens a different set is worse than a
dead one because it looks like proof. `tests/test_analytics_drill.py` walks every figure the
executive states and asserts its drill reproduces it, so a new figure with a wrong descriptor
fails on the day it appears.

**Decision: debt ageing is allocated oldest-document-first.** The ledger records a collection
against the customer, not against the invoice it settles (`customer_ledger_entries.invoice_id`
is NULL on a collection on account). Allocation-based ageing is therefore not implementable
without recording an allocation per collection, which the product does not do. Oldest-first is
the standard reading of a customer ledger and the only one the recorded data supports; the
report states the convention in its own response (`debt_report.allocation`) instead of
presenting the split as a recorded fact.
