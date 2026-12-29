#!/usr/bin/env node
/**
 * NAMED SCENARIOS - a fixture harness, not six one-off seeds.
 *
 * Each scenario creates exactly the world one screen state needs and nothing else, is callable by
 * name, and is tearable down. The name is the state's own name, so the scenario and the screen
 * cannot drift apart: if the copy in i18n.ts is renamed, this file is renamed with it.
 *
 * Rules this file is built to:
 *  - Seed at the database and the API, never through the UI. A state staged by clicking is a state
 *    the UI already proved it can reach; a state seeded in the data is a state production can be in.
 *  - A scenario that needs more than a few lines is testing the wrong layer. If one of these turns
 *    out to be genuinely hard to seed, that is a finding about production reachability, not a
 *    reason to spend a day on the fixture.
 *  - Every scenario declares its teardown. A scenario without a teardown poisons the device for the
 *    next shoot, and a poisoned device is how a frame stops meaning what it says.
 *
 * Other lanes (over-stock variance, compliance gaps, owner-rules audit) call these by name rather
 * than writing their own.
 *
 *   node apps/web/harness/fixtures/scenarios.mjs list
 *   node apps/web/harness/fixtures/scenarios.mjs show <name>
 *   node apps/web/harness/fixtures/scenarios.mjs run <name>      (only implemented ones run)
 *   node apps/web/harness/fixtures/scenarios.mjs teardown <name>
 */

import { execFileSync } from 'node:child_process';

const PSQL = process.env.PSQL ?? 'psql';
const DB = process.env.PHARMAOS_DB ?? 'postgresql://pharmaos:pharmaos@localhost:5432/pharmaos';

function sql(statement) {
  return execFileSync(PSQL, [DB, '-v', 'ON_ERROR_STOP=1', '-c', statement], {
    encoding: 'utf8',
  });
}

/**
 * Every scenario in one place. `needs` is what the state requires in the world; `seed` is how this
 * harness produces it; `implemented` says whether that seed has actually been written and run.
 */
export const SCENARIOS = {
  'pos.printer_missing': {
    state: 'A completed sale on a branch with no thermal printer',
    copy: 'pos.printer_missing',
    needs: 'a sale taken with no printer configured for the branch',
    how: 'interaction, not a seed: scan a drug (type + F3), click the result, click دفع, type the tendered amount into the dialog input, click إتمام البيع',
    implemented: true,
    seed: 'apps/web/harness/fixtures/drive_pos_sale.js',
    teardown:
      'none needed: the sale is a real sale, and the device is restored from backup at the start of a shoot.',
    note: 'The done card carries the state AND the way out: the browser-print button and the key that runs it.',
  },
  'purchases.with_rows': {
    state: 'The purchases list with a draft order and a received one',
    copy: 'po.tab_orders',
    needs: 'a supplier, one order left in draft, one taken through submit/approve/receive',
    how: 'seed: apps/web/harness/fixtures/seed_purchases_with_rows.py, run inside the shoot (REAL_PRE)',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_purchases_with_rows.py',
    teardown:
      'the draft can be cancelled; a received order cannot be un-received (it moved stock and posted a bill).',
    note: 'Takes the first medication that actually has a packaging level - a drug created straight through the API has none and cannot be ordered.',
  },
  'catalog.long_value': {
    state: 'A catalogue row whose Arabic name carries its strength in the middle of a long name',
    copy: 'catalog name cell (ClippedText)',
    needs: 'one medication whose trade_name_ar is long and whose strength sits mid-string',
    how: 'seed: apps/web/harness/fixtures/seed_catalog_long_value.py, run inside the shoot (REAL_PRE)',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_catalog_long_value.py',
    teardown: 'DELETE /medications/{id}; the script prints the id it made.',
    note: 'The frame before the fix showed the name clipped to "أموكسيسيلين… والأطفال": the tail rule protected a word that names nothing and dropped ٥٠٠ ملغ.',
  },
  'shortages.with_rows': {
    state: 'The shortages list with a pharmacy row and a market row',
    copy: 'shortages.col_*',
    needs: 'one shortage tied to a catalogue item and one name-only customer request',
    how: 'seed: apps/web/harness/fixtures/seed_shortages_with_rows.py, run inside the shoot (REAL_PRE)',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_shortages_with_rows.py',
    teardown:
      "PATCH each created shortage to status 'cancelled'; the script prints the ids it made.",
    note: 'Read the pharmacy tab and the market tab: the market row has no act at all (no medication link) and the quantity prints with three decimals.',
  },
  'sales.top_items': {
    state: 'The reports sales-by-item table with rows in the period',
    copy: 'reports.top_items',
    needs: 'two medications with stock at different prices, and one completed invoice selling both',
    how: 'seed: node-free python script apps/web/harness/fixtures/seed_sales_top_items.py, run inside the shoot (REAL_PRE) against the live API',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_sales_top_items.py',
    teardown:
      'none in the API: a completed invoice cannot be un-sold. The device is restored from backup at the start of a shoot.',
    note: 'Also proves the table can draw at all: before this scenario it had never rendered on any device, because every period we had was empty.',
  },
  'pos.alternatives_empty': {
    state: 'The alternatives panel for a drug with no alternatives',
    copy: 'pos.alternatives_empty',
    needs: 'a drug whose active ingredient is linked to no other registered item',
    how: 'data: one medication with an ingredient that has exactly one catalogue item',
    implemented: false,
    seed: null,
    teardown: null,
  },
  'pos.ddi_no_approved': {
    state: 'A DDI check where the pair has no approved relation in the release',
    copy: 'pos.ddi_no_approved',
    needs: 'a cart with two ingredients whose pair is absent from the approved relation table',
    how: 'data: two medications with ingredients that are not a row in the DDI release',
    implemented: false,
    seed: null,
    teardown: null,
  },
  'pos.ddi_identity_missing': {
    state: 'A cart line with no ingredient link, so the check did not run',
    copy: 'pos.ddi_identity_missing',
    needs:
      'a medication with no active-ingredient link at all, and a DDI dataset that is not on the device',
    how: 'seed: apps/web/harness/fixtures/seed_expired_batch_only.py (the fixture drug has no ingredient link), then type its name at the counter, press Enter and press «فحص التداخلات»',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_expired_batch_only.py',
    teardown: 'soft-delete the fixture medication, or restore the device from backup.',
    note: 'Frame a7e467d2 at 390 (commit 5edd71a, pid 33442, build DS6Fy_C2z9qRz9GsxuC3z): the row now carries the verdict - «الفحص غير متاح» with «تنبيهات من بيانات غير مُراجَعة: 0 · غير معرّفة: 1» - and the control stays beside it. Before the fix the same answer was written into the card that mounts at top 937 in an 844 viewport, i.e. below the fold, which is why the frame after the click was byte-identical to the frame before it. This device has no DDI dataset, so the state drawn is dataset_unavailable rather than identity-missing; the identity-missing copy is in the card and needs a device WITH the dataset to draw its own sentence.',
  },
  'pos.expired_batch_passed_over': {
    state: 'A drug with an expired batch and a valid one: FEFO skips the expired, the line sells',
    copy: 'no refusal - the rule working',
    needs: 'one expired batch plus one valid batch of the same drug',
    how: 'seed: apps/web/harness/fixtures/seed_expired_batch.py, then scan the drug at the counter',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_expired_batch.py',
    teardown: 'delete the EXP-FIX-1 batch, or restore the device from backup.',
    note: 'Frame 2f6ee70e at 390: the expired batch is passed over and the line sells at 19.50. This is the case a pharmacy meets every day, and it is half of the rule - the other half is expired_batch_only.',
  },
  'pos.expired_batch_only': {
    state: "The expired batch is the drug's only stock, so the refusal is the only outcome",
    copy: 'errors.E-STK-002',
    needs: 'a drug whose single batch is expired with stock on hand',
    how: 'seed: apps/web/harness/fixtures/seed_expired_batch_only.py, then type the drug name at the counter and press Enter',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_expired_batch_only.py',
    teardown: 'soft-delete the medication the seed prints, or restore the device from backup.',
    note: 'Frame c7eb71b8 at 390 (build 3ZeuUrHzz, commit 54dd4fa): the line is ADDED at 42.00 with 12 packs on hand, all expired, and the cart says «الكمية غير كافية في المخزون (المتاح: 0 علبة)» with «بدائل متاحة». The refusal the API makes (E-STK-002) fires only at checkout, sales_service.py:778-790: blocked stock exists so the code is BATCH_EXPIRED, not STOCK_INSUFFICIENT. The screen never says the shelf pack is expired - it says the pharmacy has none, which is false about its own stock.',
  },
  'catalog.empty_catalogue': {
    state: 'A catalogue with no drugs at all: «لا توجد أصناف بعد» with the create act',
    copy: 'catalog.empty_catalogue',
    needs: 'a database with no medications',
    how: 'a fresh install',
    implemented: false,
    seed: null,
    teardown: null,
    note: 'DEFERRED, with the reason: the catalogue list is global, not branch-scoped - GET /medications takes branch_id only to decorate rows with stock (catalog.py:352-378), so a second branch cannot produce this state the way the inventory lane produced its empty list. An empty catalogue is a fresh install, and a fresh database currently cannot activate a licence (the chain-writer role password does not match the keystore, and host and port disagree by construction), so the day-one state is unreachable until that launch defect is fixed. Capture it when the install path works. The code branch exists at catalog/page.tsx:361 and is code-verified only - not evidence.',
  },
  'pos.expired_batch': {
    state: 'Scanning a batch past expiry is refused at the counter',
    copy: 'the expired/quarantined refusal',
    needs: 'a batch with quantity on hand whose expiry date is in the past',
    how: 'data: one batch row with expiry < today and quantity > 0',
    implemented: false,
    seed: null,
    teardown: null,
  },
  'pos.stock_unknown': {
    state: 'A cart line whose stock the POS never verified',
    copy: 'pos.stock_unknown_banner',
    needs: 'a medication the branch has never stocked, so the stock answer carries no row for it',
    how: 'seed: apps/web/harness/fixtures/seed_stock_unknown.py, then type its name at the counter and press Enter',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_stock_unknown.py',
    teardown: 'soft-delete the medication the seed prints.',
    note: 'Frame 7494c414 at 390 (commit 88dae37, pid 35173): the line drew «لا يوجد مخزون صالح لبيعه من هذا الصنف», NOT the unknown-stock notice. The screen distinguishes unknown from zero only when the medication is ABSENT from the stock map (stock-issues.ts:71-79); the API answers with a row and quantity 0 for a never-stocked drug, so absence collapses into zero and the screen states a fact it cannot know. This is the third face of the same defect the expired batch exposed, and the fix is a field on the stock answer, not a sentence on the screen.',
  },
  'returns.not_exchangeable': {
    state: 'An invoice that cannot be exchanged',
    copy: 'errors.E-EXC-001',
    needs: 'an invoice paid with a store-credit (credit) tender',
    how: 'seed: apps/web/harness/fixtures/seed_credit_sale.py - sets a credit limit on the customer, then posts a sale with payments:[{method:"credit"}]; the invoice number lands in /tmp/credit_invoice.txt for the returns screen',
    implemented: true,
    seed: 'apps/web/harness/fixtures/seed_credit_sale.py',
    teardown:
      'the invoice and its payment are ordinary rows; soft-delete the invoice or restore the device.',
    note: 'Frame 3a1ea8b1 at 390 (commit 674ca89, pid 46981): the exchange tab looks the invoice up and draws the refusal BEFORE the attempt - «هذه الفاتورة مسددة آجلًا. لا يمكن استبدالها؛ أُرجِع مرتجعًا ثم بيعًا جديدًا» - so the screen states the fact, the consequence and the way forward without the cashier filling a form first. The second real cause (goods carrying no value) is not seeded; it needs a return whose total less relief is zero.',
  },
};

function main(argv) {
  const [cmd, name] = argv;
  if (cmd === 'list' || !cmd) {
    for (const [key, s] of Object.entries(SCENARIOS)) {
      console.log(`${s.implemented ? 'READY ' : 'TODO  '} ${key}`);
      console.log(`        state: ${s.state}`);
      console.log(`        needs: ${s.needs}`);
    }
    console.log('\nNothing is seeded by this run. A scenario marked TODO has no seed written yet.');
    return 0;
  }
  const s = SCENARIOS[name];
  if (!s) {
    console.error(`no scenario named ${name}`);
    return 2;
  }
  if (cmd === 'show') {
    console.log(JSON.stringify({ name, ...s }, null, 2));
    return 0;
  }
  if (cmd === 'run' || cmd === 'teardown') {
    if (!s.implemented) {
      console.error(
        `${name} has no ${cmd === 'run' ? 'seed' : 'teardown'} yet. What it needs: ${s.how}`,
      );
      return 3;
    }
    const statement = cmd === 'run' ? s.seed : s.teardown;
    console.log(sql(statement));
    return 0;
  }
  console.error(`unknown command ${cmd}`);
  return 2;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  process.exit(main(process.argv.slice(2)));
}
