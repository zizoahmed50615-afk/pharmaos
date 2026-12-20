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
const MONEY_KEY = /(amount|total|price|balance|subtotal|expected|tendered|paid|refund|cash|card|cost|expenses|float|value)\w*\s*[:=]/i;
const CURRENCY = /ج\.م|EGP|\$|€/;

const files = [];
const walk = (dir) => {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full);
    else if (/\.(ts|tsx|mjs|js|json)$/.test(name) && name !== 'fixture-money.allow.json') files.push(full);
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
const normalise = (t) => t.replace(/\s+/g, ' ').trim().replace(/[,;]+$/, '');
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

const hits = [];
for (const file of files) {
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
  console.error(`grouped money in a fixture: ${hits.length} - the API sends plain decimals ('2845.50'), and a parser that does not strip separators reads these as a different number or NaN`);
  for (const h of hits) console.error(`  ${h.file}:${h.line}  ${h.text}`);
  process.exit(1);
}
console.log(
  `fixture money OK - no NEW grouped amount in ${files.length} harness files; ${allow.length} pinned and routed to their lanes (harness/fixture-money.allow.json)`,
);
