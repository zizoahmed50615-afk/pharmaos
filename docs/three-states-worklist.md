# Three-states worklist

Every query binding below renders a failure as whatever its empty case does. Generated, not hand-written:
`node scripts/check-three-states.mjs --worklist docs/three-states-worklist.md`. The ratchet in
`apps/web/harness/three-states.ratchet.json` carries the same identities, so a row disappears from here
only when the binding gains a failure branch and its row is deleted in the same commit.

Measured at `6d0ed98b4974180a8f8f36a5cee45962b1a4004b` on 2026-12-20: 86 identit(ies) across 33 file(s), 6 allowance(s) excluded.

| query | bindings | files |
| --- | --- | --- |
| `branchesQuery` | 20 | `src/app/(app)/alerts/page.tsx`<br>`src/app/(app)/audit/page.tsx`<br>`src/app/(app)/catalog/page.tsx`<br>`src/app/(app)/catalog/trust/page.tsx`<br>`src/app/(app)/compliance/page.tsx`<br>`src/app/(app)/inventory/opening/page.tsx`<br>`src/app/(app)/inventory/page.tsx`<br>`src/app/(app)/notifications/page.tsx`<br>`src/app/(app)/pos/page.tsx`<br>`src/app/(app)/purchases/page.tsx`<br>`src/app/(app)/purchases/page.tsx`<br>`src/app/(app)/purchases/returns/page.tsx`<br>`src/app/(app)/receivables/page.tsx`<br>`src/app/(app)/shortages/page.tsx`<br>`src/app/(app)/stocktake/page.tsx`<br>`src/app/(app)/tills/page.tsx`<br>`src/components/catalog-import-modal.tsx`<br>`src/components/command-palette-mount.tsx`<br>`src/components/shelf-import-modal.tsx`<br>`src/components/topbar.tsx` |
| `detailQuery` | 6 | `src/app/(app)/customers/page.tsx`<br>`src/app/(app)/customers/page.tsx`<br>`src/app/(app)/pos/page.tsx`<br>`src/app/(app)/purchases/page.tsx`<br>`src/app/(app)/roles/page.tsx`<br>`src/components/medication-editor.tsx` |
| `medQuery` | 5 | `src/app/(app)/inventory/page.tsx`<br>`src/app/(app)/prescriptions/page.tsx`<br>`src/app/(app)/prescriptions/page.tsx`<br>`src/app/(app)/purchases/page.tsx`<br>`src/app/(app)/purchases/returns/page.tsx` |
| `searchQuery` | 4 | `src/app/(app)/inventory/page.tsx`<br>`src/app/(app)/pos/page.tsx`<br>`src/app/(app)/shortages/page.tsx`<br>`src/app/(app)/shortages/page.tsx` |
| `licenseQuery` | 3 | `src/app/(app)/layout.tsx`<br>`src/app/(app)/setup/page.tsx`<br>`src/app/login/page.tsx` |
| `sessionQuery` | 3 | `src/app/(app)/pos/page.tsx`<br>`src/app/(app)/stocktake/page.tsx`<br>`src/app/(app)/stocktake/page.tsx` |
| `settingsQuery` | 3 | `src/app/(app)/compliance/page.tsx`<br>`src/app/(app)/page.tsx`<br>`src/components/topbar.tsx` |
| `suppliersQuery` | 3 | `src/app/(app)/inventory/page.tsx`<br>`src/app/(app)/purchases/returns/page.tsx`<br>`src/app/(app)/shortages/page.tsx` |
| `batchesQuery` | 2 | `src/app/(app)/inventory/page.tsx`<br>`src/app/(app)/purchases/returns/page.tsx` |
| `historyQuery` | 2 | `src/app/(app)/customers/page.tsx`<br>`src/components/tamper-recovery.tsx` |
| `linesQuery` | 2 | `src/app/(app)/stocktake/page.tsx`<br>`src/app/(app)/stocktake/page.tsx` |
| `rolesQuery` | 2 | `src/app/(app)/roles/page.tsx`<br>`src/app/(app)/users/page.tsx` |
| `stateQuery` | 2 | `src/app/(app)/inventory/opening/page.tsx`<br>`src/components/tamper-recovery.tsx` |
| `actorsQuery` | 1 | `src/app/(app)/audit/page.tsx` |
| `alertsQuery` | 1 | `src/app/(app)/inventory/page.tsx` |
| `backlogQuery` | 1 | `src/app/(app)/compliance/page.tsx` |
| `branchUnreadQuery` | 1 | `src/app/(app)/notifications/page.tsx` |
| `cashierSession` | 1 | `src/app/(app)/pos/page.tsx` |
| `credit` | 1 | `src/app/(app)/receivables/page.tsx` |
| `current` | 1 | `src/app/(app)/receivables/page.tsx` |
| `discovery` | 1 | `src/app/(app)/setup/page.tsx` |
| `driftQuery` | 1 | `src/app/(app)/inventory/page.tsx` |
| `existingShelfQuery` | 1 | `src/app/(app)/inventory/page.tsx` |
| `ingSearchQuery` | 1 | `src/components/medication-editor.tsx` |
| `ledgerQuery` | 1 | `src/app/(app)/pos/page.tsx` |
| `levelsQuery` | 1 | `src/app/(app)/inventory/page.tsx` |
| `listQuery` | 1 | `src/app/(app)/pos/page.tsx` |
| `loyaltyQuery` | 1 | `src/app/(app)/customers/page.tsx` |
| `missingQuery` | 1 | `src/app/(app)/compliance/page.tsx` |
| `parkedQuery` | 1 | `src/app/(app)/pos/page.tsx` |
| `prefs` | 1 | `src/components/app-settings-card.tsx` |
| `printerQuery` | 1 | `src/app/(app)/setup/page.tsx` |
| `readinessQuery` | 1 | `src/app/(app)/setup/page.tsx` |
| `reasonsQuery` | 1 | `src/components/ddi-confirm-modal.tsx` |
| `recentImports` | 1 | `src/app/(app)/setup/page.tsx` |
| `results` | 1 | `src/app/(app)/receivables/page.tsx` |
| `returnsQuery` | 1 | `src/app/(app)/purchases/returns/page.tsx` |
| `rollupQuery` | 1 | `src/app/(app)/notifications/page.tsx` |
| `sealQuery` | 1 | `src/components/till-z-report.tsx` |
| `statusQuery` | 1 | `src/app/(app)/layout.tsx` |
| `storeCreditQuery` | 1 | `src/app/(app)/pos/page.tsx` |
| `subsQuery` | 1 | `src/app/(app)/shortages/page.tsx` |
| `taxProfileQuery` | 1 | `src/app/(app)/compliance/page.tsx` |
| `tillQuery` | 1 | `src/app/(app)/setup/page.tsx` |
| `tillsQuery` | 1 | `src/app/(app)/cashier/page.tsx` |
| `topAlertsQuery` | 1 | `src/app/(app)/page.tsx` |
| `unfilteredQuery` | 1 | `src/app/(app)/inventory/page.tsx` |
| `unitsQuery` | 1 | `src/components/medication-editor.tsx` |

## Allowances

A failure here has nothing useful to say to a pharmacist on this surface:

- `src/components/topbar.tsx: feeds` - The desktop notification toasts poll every thirty seconds. A failed poll has to stay silent: a toast that says it could not read the feed is noise every half minute, and the bell is where notifications are read anyway.
- `src/components/first-run-strip.tsx: readiness` - The strip names the one setup step still owed. A read that failed cannot name a step, and a strip that guessed would send an owner to a step that is already done.
- `src/components/first-run-strip.tsx: shift` - The strip says no drawer is open. A failed read cannot tell a closed drawer from an unread one, and telling a cashier to open a drawer that is already open is an instruction they would act on.
- `src/components/timezone-notice.tsx: setupQuery` - The notice appears only when the pharmacy's clock disagrees with the server's. A read that failed cannot claim a disagreement, and a notice about a mismatch that may not exist teaches people to dismiss the one that is real.
- `src/components/backup-key-notice.tsx: setupQuery` - The notice says the backup key was never exported. A failed read must not tell an owner their key is missing, because the remedy is a key rotation they would do for nothing.
- `src/components/counter-badge.tsx: query` - The badge hides itself rather than showing a stale count when its read fails, which is the rule written in home-counters.ts. The number is a pointer to the screen that shows the real state, and a dash on a badge explains nothing.

