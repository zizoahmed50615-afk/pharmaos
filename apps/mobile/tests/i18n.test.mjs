// The mobile dictionary, checked as text.
//
// apps/mobile/src/i18n.ts is Arabic-only and is the string source for the whole
// app, so a key that is missing, duplicated or typed with a dash ships to a
// phone. There is no test runner in this package beyond Node's own, and the
// dictionary is a plain object literal, so the cheapest honest check is to read
// the file and assert on it - no compiler, no new dependency.
//
// Run: pnpm --filter @pharmaos/mobile test

import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, '..', 'src', 'i18n.ts'), 'utf8');

/** Every `'key': 'value'` pair in the dictionary literal. */
function entries() {
  const found = [];
  const lines = source.split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    // A long value is wrapped onto the next line, so a key with nothing after
    // the colon takes its value from the line below. Missing that made the
    // "every key exists" test accuse pending.body, which was present all along.
    const wrapped = lines[i].match(/^\s{2}'([^']+)':\s*$/);
    if (wrapped) {
      const next = (lines[i + 1] ?? '').match(/^\s*'((?:[^'\\]|\\.)*)',?\s*$/);
      if (next) found.push({ key: wrapped[1], value: next[1] });
      continue;
    }
    const match = lines[i].match(/^\s{2}'([^']+)':\s*'((?:[^'\\]|\\.)*)',?\s*$/);
    if (match) found.push({ key: match[1], value: match[2] });
  }
  return found;
}

test('the dictionary has entries at all', () => {
  // Guards against a parser that silently matches nothing and every other test
  // in this file passing on an empty list.
  assert.ok(entries().length > 50, `parsed only ${entries().length} entries`);
});

test('no key appears twice', () => {
  const seen = new Set();
  const duplicates = [];
  for (const { key } of entries()) {
    if (seen.has(key)) duplicates.push(key);
    seen.add(key);
  }
  assert.deepEqual(duplicates, [], `duplicate keys: ${duplicates.join(', ')}`);
});

test('no Arabic string carries a dash', () => {
  // The decided rule for the product's Arabic: comma, full stop or colon. An en
  // dash counts - it is the same mark with a different length.
  const offenders = entries()
    .filter(({ value }) => /[\u2013\u2014]/.test(value))
    .map(({ key }) => key);
  assert.deepEqual(offenders, [], `dash in: ${offenders.join(', ')}`);
});

test('every key the app asks for exists in the dictionary', () => {
  const known = new Set(entries().map(({ key }) => key));
  const asked = new Set();
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name !== 'node_modules' && entry.name !== 'tests') walk(path);
      } else if (/\.(ts|tsx)$/.test(entry.name)) {
        const text = readFileSync(path, 'utf8');
        for (const match of text.matchAll(/\bt\(\s*'([a-z][a-z0-9_.]*)'/g)) asked.add(match[1]);
      }
    }
  };
  walk(join(here, '..', 'src'));
  walk(join(here, '..', 'app'));
  const missing = [...asked].filter((key) => !known.has(key));
  assert.deepEqual(missing, [], `asked for but not in the dictionary: ${missing.join(', ')}`);
});
