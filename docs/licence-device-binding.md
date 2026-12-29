# Device binding after activation: the rule, and why it is this rule

Status: decided and implemented 2026-12-17. Owner of the rule:
`apps/api/src/pharmaos_api/licensing/device_binding.py`.

## The finding

Activation compared the licence's hardware id to the machine's and refused a
mismatch (`licensing/activation.py`, `ErrorCode.LICENSE_DEVICE_MISMATCH`). Boot
evaluation did not. It verified the signature, the clock chain and the external
stores, then copied `payload.hwid` into `license_state` (`licensing/state.py`,
the persist block: `fresh_row.hwid = stored_payload.hwid`). The machine
fingerprint computed at boot (`main.py`, `compute_hwid()`) reached runtime state
and diagnostics only. Nothing compared the two.

So a copy of the database, the keystore secrets and the `%PROGRAMDATA%` store
presented a licence that verified on different hardware. One licence could run
two pharmacies, and `docs/phase4-execution-plan-licensing.md` already assumed
otherwise ("a new device needs a new file — because the HWID changed").

## What the identity is, because the whole trade-off rests on it

`hwid_from_sources` hashes **the motherboard serial and the processor id** only.
The disk serial and the `MachineGuid` are read and logged but not hashed, on
purpose: a disk swap and a Windows reinstall do not make it a different pharmacy.
Files issued before 2026-12-14 were hashed from an older three- or four-part
identity and are still accepted through the legacy tiers
(`legacy_fingerprints`, tier 3).

Consequences that decide the design:

| Event                                                        | Identity             | Today                               |
| ------------------------------------------------------------ | -------------------- | ----------------------------------- |
| Disk replaced                                                | unchanged            | keeps working                       |
| Windows reinstalled, same disk                               | unchanged (v2 files) | keeps working                       |
| Motherboard or CPU replaced                                  | **changed**          | needs a new file                    |
| Machine with a placeholder serial ("To be filled by O.E.M.") | cannot be derived    | collector error, not a mismatch     |
| VM cloned on purpose                                         | **unchanged**        | indistinguishable from the original |

That last row is the honest limit: a cloned virtual machine carries the same
board and CPU strings, so binding cannot tell it from the original. It is a
documented residual, not something this rule can fix.

## The decision: enforce, with a bounded self-service window

Enforced at boot, with three outcomes:

- **match** — nothing changes. Any identity tier the product has ever derived
  counts as a match, so no existing licence is flagged.
- **mismatch** — the installation keeps working for **7 days** from the first
  sighting, with a banner on the status surface showing the device code to send
  and the date it stops. After that the status becomes `read_only`: reading,
  exporting and backup keep working, mutations stop. Activating a file for this
  machine clears the window immediately.
- **unknown** — the machine's identity could not be read. Nothing is refused,
  because a till that stops selling because our collector failed is worse than a
  copy that runs a few more days. This is also the value the e-receipt chain
  reads (`services/compliance/ereceipt_service.py`, `installation_device_id`), so
  `unknown` must never become a refusal here.

### Why a window and not an immediate refusal

A replaced motherboard is indistinguishable from a copied folder without a
signed artefact. Both are "this licence does not belong to this machine". The
only cure either way is a new file signed for the new identity, so the question
is not _whether_ to require it but _how long a pharmacy stays dark waiting for
it_.

- Immediate refusal costs a paying pharmacy its till at whatever hour the board
  dies, for as long as it takes the owner to issue and send a file.
- No refusal at all costs a second pharmacy running forever on one licence.
- Seven days costs a copy at most one week of free running, once, and costs a
  real pharmacy nothing: it keeps selling while the file travels, and the banner
  tells it exactly what to send.

The window is anchored at the **first sighting** and stored in
`license_state.device_mismatch_since`, with a `device_mismatch` event in the
append-only clock chain. A copy carries the anchor with it, so copying the
folder again does not restart the clock. Clearing the column to reset the window
is possible for someone with full local access — the same residual that
`licensing/revocation.py` already states out loud for a determined operator. The
chain event survives that edit, and it is what support reads.

### What a restore does to the window, and what support sees

The anchor lives in the same database as the pharmacy's own records, and the
external stores (ProgramData file + registry) do not carry it — their record
holds the chain head, the high-water mark, the last activation rank and the
verified-from position, and nothing else. That gives two different behaviours,
and both are worth stating because one of them is a limit:

- **Database-only restore** (the ordinary `backup restore`): the database head
  goes back while the external stores keep the newer head, `state.py` records a
  `truncated_tail` incident and the status becomes `tamper`. The window does not
  silently restart — the restore fails loudly, exactly as it does today for a
  licence whose chain moved after the backup was taken. Support sees the tamper
  and the store/head mismatch.
  **The pharmacy can recover from this on its own.** The clear refuses with the
  cause `store_ahead_of_chain`, naming the head the store claims and the head the
  database has. `POST /license/tamper/accept-restored-history` accepts the gap as
  its own act (the caller's password, a written reason, and the claimed head typed
  back), reseals the stores to the database head, and records both heads and the
  number of entries that are not in the database. It does not clear the flag; the
  clear that follows then finds nothing standing. The entries between the two
  heads are what is being accepted, and the audit row says how many there are.
- **A store that fails its MAC or does not parse** (`store_corrupt`) is deliberately
  NOT acceptable by the pharmacy. Nothing ordinary produces one, so the two
  possibilities are corruption and tampering, and neither is something a pharmacy
  should be able to accept away on its own. That case needs a vendor recovery licence.
- **Full machine restore** (database _and_ `%PROGRAMDATA%` stores _and_ keystore,
  which is what disaster recovery on a clean machine actually does): every source
  agrees again, so there is no incident — and the anchor rolls back with them.
  **A restore taken before the first sighting restarts the window.**

That is a real limit of a local rule and it belongs next to the VM-clone
residual: a copy that kept a snapshot from before its first mismatch can reset
the clock by restoring that snapshot, one restore at a time. What it costs the
copy is its own data — the anchor sits in the same database as the sales, so
every reset throws away every sale since that snapshot — and what it leaves
behind is a chain whose sequence and high-water mark support can read. It is not
a guarantee; it is a price, and the price is the reason this is documented rather
than quietly relied on.

Hardening that is deliberately NOT built: mirroring `device_mismatch_since` into
the MAC'd external store record would make a database-only restore keep the
anchor, but a full restore would still roll it back, so it buys a narrower case
at the cost of changing the store record every source is compared against. If
copies ever show up in the field, that is the first thing to add.

### What each legitimate case sees

- **Motherboard replaced, same disk**: next boot shows the mismatch banner with
  the new device code and "this licence is for another machine, it stops working
  on <date>". Selling continues. The pharmacy sends the code; a new file arrives;
  activating it clears the banner. Nothing is lost, no data is touched.
- **Windows reinstalled, same disk**: no banner. The identity did not change.
- **Old licence issued before 2026-12-14**: no banner. Tier 3 matches it.
- **Technician prints a report from a restored copy on their own machine**: the
  banner appears, and reading, exporting and printing keep working inside the
  window — which is what the restore drill and the runbook actually need.
- **Owner clones a VM on purpose**: no banner. The identity is identical; this
  rule cannot see it. (A restore resets the window; see the section above.) Compensating control: the issuance ledger records one
  licence per pharmacy and `retire_check` refuses a kid while a live licence
  depends on it, so a second installation shows up in the ledger's activation
  history, not in the till.
- **Machine whose serial cannot be read**: no banner, no refusal. The existing
  `hwid_unavailable` diagnostic covers it.

## The refusal the client sees

After the window, mutations answer **E-LIC-004** (`LICENSE_DEVICE_MISMATCH`)
with a message naming the remedy, instead of E-LIC-002 "license expired" —
a pharmacist must not go looking for a renewal they already paid for. Reads,
exports, backup and the licence-activation endpoint stay reachable.

## Not done here

- The settings card does not yet render the banner: the API now returns
  `device_mismatch` and `device_mismatch_deadline` on
  `GET /api/v1/license/status` (additive keys), and the web lane owns the card.
- No phone-home. The window is decided locally from the clock chain; there is no
  vendor server to ask, and `licensing/revocation.py` explains why the product
  does not want one.

## A restored backup used to restart the window (found and fixed 2026-12-27)

The anchor for the seven days was `license_state.device_mismatch_since`, an ordinary state table.
The first sighting also appends a `device_mismatch` event to the clock chain, and nothing read it
back. So a copy of the installation that restored a database backup taken before the first sighting
lost the anchor; the next boot read NULL, called the mismatch a first sighting, and started a fresh
seven days. A pharmacy that keeps an old backup had a window that never ended.

Measured on 2026-12-27, wiping the row's anchor between boots to stand for that restore:

- before the fix the deadline moved forward by the boot (`2027-01-04 20:59:31+00:00` where the
  first sighting was `2026-12-27 20:59:31+00:00`), and a boot ten days after the first sighting was
  still not read-only;
- after the fix the deadline stayed on the chain's first sighting, the till kept selling inside the
  window, and a boot after it was read-only with the `device_mismatch` diagnostic.

The window is anchored on the earliest `device_mismatch` event in the chain; only a genuinely first
sighting - no row anchor and no chain event - starts a window and appends its event. Arm:
`apps/api/tests/licensing/test_license_device_binding_boot.py`
`::test_a_restored_row_does_not_restart_a_window_the_chain_already_anchored`.
