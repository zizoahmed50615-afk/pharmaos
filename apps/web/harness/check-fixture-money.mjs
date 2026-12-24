#!/usr/bin/env node
// A GROUPED MONEY STRING IS THE ONE THING THE API NEVER SENDS. It survived a fix that was about
// grouped strings, in a fixture nobody had opened, and the only reason to believe there are not more
// is a check that fails when one appears. So: every string literal in the harness that looks like a
// money amount and carries a thousands separator fails this check, with its file and line.
//
// The API sends plain decimals ('2845.50'). A parser that does not strip separators reads '2,845.50'
// as 2.845.50 or NaN depending on locale, so a fixture carrying one is a fixture that can disagree
// with the product about a number and never be caught by a frame.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

const ROOT = new URL('..', import.meta.url).pathname;
const DIRS = [join(ROOT, 'harness')];
// A GROUPED NUMBER IS ONLY A MONEY DEFECT IN A MONEY CONTEXT. The audit states carry '1,204' and
// '1,197' - chain sequence numbers, not amounts - and flagging those would make this check cry wolf
// on the one screen where a sequence number is the fact being asserted. So a hit needs the key to be
// a money key, or a currency token beside the amount.
const GROUPED = /['"`]\s*-?\d{1,3}(,\d{3})+(\.\d+)?\s*['"`]/;
const MONEY_KEY =
  /(amount|total|price|balance|subtotal|expected|tendered|paid|refund|cash|card|cost|expenses|float|value)\w*\s*[:=]/i;
const CURRENCY = /ج\.م|EGP|\$|€/;

const files = [];
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full);
    else if (/\.(ts|tsx|mjs|js|json)$/.test(name) && name !== 'fixture-money.allow.json')
      files.push(full);
  }
};
for (const d of DIRS) walk(d);

const allowPath = join(ROOT, 'harness', 'fixture-money.allow.json');
const allow = JSON.parse(readFileSync(allowPath, 'utf8')).entries ?? [];
// KEYED ON THE TEXT, NOT THE LINE NUMBER. A ratchet keyed on line numbers goes stale the first time
// anyone edits a file above it, and then it either fails on a debt already paid or passes on a new
// one - both of which are worse than no ratchet.
// Trailing punctuation differs between the allowlist and the file (a trailing comma, a bracket), and
// the match is about the amount and the key, not about the comma.
const normalise = (t) =>
  t
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/[,;]+$/, '');
// KEYED ON THE TEXT ALONE. The harness's fixtures were split from one file into a directory, and a
// key of file-plus-text called every pinned entry new the moment the files moved. The text of a
// grouped money line is distinctive; the file it sits in is not, and the split will happen again.
const allowed = new Set(allow.map((a) => normalise(a.text)));

// A WALKER THAT WALKS NOTHING PASSES EVERYTHING. If the directory moved or the extension filter
// stopped matching, this check would print "no NEW grouped amount in 0 harness files" and exit 0 -
// a clean run indistinguishable from a real one, over the population the number is supposed to
// describe. Zero files is a FAIL with its reason, and the pass line carries the denominator.
if (files.length === 0) {
  console.error(
    'fixture money FAILED: the walk found no harness files at all, so "no grouped amount" is a statement about an empty population. Check the directory and the extension filter before trusting this gate.',
  );
  process.exit(1);
}

// A GATE'S OWN SELF-TEST IS NOT A FIXTURE (24 Dec). check-receipt-print.mjs carries cases like
// `row('1,250.00', ['ج.م', 'الإجمالي'])` whose whole purpose is to prove that grouped money is CAUGHT -
// the grouped string is the subject of that assertion, not a value anything parses. This gate reported
// them as two findings, which is the same mistake as planting outside a gate's subject: it measured the
// instrument instead of the tree. Files named check-*.mjs under harness/ are gates, and they are counted
// and named here rather than silently skipped.
const isGate = (file) => /(^|\/)check-[^/]*\.mjs$/.test(file);
const gateFiles = files.filter(isGate);
const fixtureFiles = files.filter((file) => !isGate(file));
if (fixtureFiles.length === 0) {
  console.error(
    'fixture money FAILED: every file the walk found is a gate, so there is no fixture population left and "no grouped amount" would be a statement about nothing.',
  );
  process.exit(1);
}
console.log(
  `${fixtureFiles.length} fixture file(s) measured; ${gateFiles.length} gate file(s) skipped, because a ` +
    "gate's own self-test cases are its subject, not fixture data" +
    (gateFiles.length ? ` (${gateFiles.slice(0, 3).map((f) => f.slice(ROOT.length)).join(', ')}${gateFiles.length > 3 ? ', ...' : ''})` : ''),
);

const hits = [];
for (const file of fixtureFiles) {
  const lines = readFileSync(file, 'utf8').split('\n');
  lines.forEach((line, i) => {
    if (line.trimStart().startsWith('//') || line.trimStart().startsWith('*')) return;
    if (!GROUPED.test(line)) return;
    if (!MONEY_KEY.test(line) && !CURRENCY.test(line)) return;
    const rel = file.slice(ROOT.length);
    if (allowed.has(normalise(line.trim()))) return;
    if (allowed.has(normalise(line.trim().slice(0, 120)))) return;
    hits.push({ file: rel, line: i + 1, text: line.trim().slice(0, 120) });
  });
}
if (hits.length) {
  console.error(
    `grouped money in a fixture: ${hits.length} - the API sends plain decimals ('2845.50'), and a parser that does not strip separators reads these as a different number or NaN`,
  );
  for (const h of hits) console.error(`  ${h.file}:${h.line}  ${h.text}`);
  process.exit(1);
}
// A CASH DIFFERENCE IS A DERIVED NUMBER, AND A TYPED ONE DRIFTS AWAY FROM ITS OWN TERMS.
// `close_session` freezes `discrepancy = counted - expected` on the session row in the close's own
// transaction (cashier_service.py:645, written at :670), so the three fields are one fact in three
// columns. A fixture that types the difference can disagree with the two halves printed beside it,
// and on 2026-12-20 one did: «عجز 10.50» beside expected 4,145.50 and counted 3,600.00, a drawer
// short 545.50, on the screen a pharmacist closes the day with. 3,610.50 - 3,600.00 is exactly
// 10.50 - the expected that row carried before the drawer identity moved it to 4,145.50. A typed
// triple that does not reconcile fails here; a derived one (a call, not a literal) is skipped,
// because that is the shape that cannot drift.
const TRIPLE_LITERAL = (value) => value !== undefined;
const tripleHits = (text, rel) => {
  const lines = text.split('\n');
  const found = [];
  // A BACKTICK INSIDE A TEMPLATE LITERAL ENDS IT, so the quote class is spelled with an escape.
  const Q = '[\'"\\x60]';
  const lit = (line, key) => {
    const m = line.match(new RegExp(key + '\\s*:\\s*' + Q + '\\s*(-?\\d+(?:\\.\\d+)?)\\s*' + Q));
    return m ? Number(m[1]) : undefined;
  };
  lines.forEach((line, i) => {
    if (line.trimStart().startsWith('//') || line.trimStart().startsWith('*')) return;
    const expected = lit(line, 'expected_cash');
    if (!TRIPLE_LITERAL(expected)) return;
    let counted;
    let discrepancy;
    for (let j = i; j < Math.min(i + 8, lines.length); j += 1) {
      if (counted === undefined) counted = lit(lines[j], 'counted_cash');
      if (discrepancy === undefined) discrepancy = lit(lines[j], 'discrepancy');
    }
    if (!TRIPLE_LITERAL(counted) || !TRIPLE_LITERAL(discrepancy)) return;
    const derived = Math.round((counted - expected) * 100) / 100;
    if (Math.abs(derived - discrepancy) < 0.005) return;
    found.push({
      file: rel,
      line: i + 1,
      text: `expected ${expected.toFixed(2)} - counted ${counted.toFixed(2)} = ${derived.toFixed(2)}, but the row says ${discrepancy.toFixed(2)}`,
    });
  });
  return found;
};

// THE NEGATIVE CONTROL. A rule that has never been seen to fire is a rule nobody should trust, so
// the selftest plants a triple that disagrees and requires exactly one hit back.
if (process.env.HARNESS_TRIPLE_SELFTEST === '1') {
  const planted = [
    "      expected_cash: '4145.50',",
    "      counted_cash: '3600.00',",
    "      discrepancy: '-10.50',",
  ].join('\n');
  const caught = tripleHits(planted, 'selftest');
  const clean = tripleHits(
    [
      "      expected_cash: '4145.50',",
      "      counted_cash: '3600.00',",
      "      discrepancy: '-545.50',",
    ].join('\n'),
    'selftest',
  );
  if (caught.length !== 1 || clean.length !== 0) {
    console.error(
      `triple selftest FAILED: the rule found ${caught.length} in a disagreeing triple and ${clean.length} in a reconciling one, and it must find 1 and 0`,
    );
    process.exit(1);
  }
  console.log(
    'triple selftest OK - a typed difference that disagrees is caught, a reconciling one is not',
  );
}

const tripleProblems = [];
// The same population as the grouped-money scan, for the same reason: a gate's self-test literals are
// planted on purpose - this file's own negative control writes a triple that disagrees so the rule can
// be seen to fire - and reading them as fixture data reports the instrument as the defect.
for (const file of fixtureFiles) {
  tripleProblems.push(...tripleHits(readFileSync(file, 'utf8'), file.slice(ROOT.length)));
}
if (tripleProblems.length) {
  console.error(
    `drawer triple disagrees with itself: ${tripleProblems.length} - a cash difference must be counted minus expected, the way a close freezes it`,
  );
  for (const h of tripleProblems) console.error(`  ${h.file}:${h.line}  ${h.text}`);
  process.exit(1);
}

console.log(
  `fixture money OK - no NEW grouped amount in ${files.length} harness files; ${allow.length} pinned and routed to their lanes (harness/fixture-money.allow.json)`,
);
