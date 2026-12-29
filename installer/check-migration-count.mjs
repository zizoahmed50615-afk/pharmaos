#!/usr/bin/env node
/**
 * installer/check-migration-count.mjs — the number a person reads on install day.
 *
 * Why this exists. `installer/README.md` told the reader that first run applies "30 ترحيل". On 30
 * December 2026 the tree carried 250 migration files, and the runner applies every `*.sql` in
 * `supabase/migrations` in filename order (`migrations_runner._load_migrations`). The guide was not
 * off by a rounding: it described a tree from months earlier, and the number a support call reads
 * out loud was the one thing on that page nobody could check. Task ٦.١١ of `docs/erp-plan-v5.md` is
 * exactly that: "what a human will read on install day", corrected against the tree.
 *
 * A number written by hand in a document drifts again the first time a migration lands, so the
 * correction is a check rather than a new hand-written number: this script reads the count the
 * guide states and the count the tree holds, and fails when they differ, printing the number to
 * write. It runs with node and nothing else, so a person can run it without installing the API.
 *
 * Usage:
 *   node installer/check-migration-count.mjs                    # this tree
 *   node installer/check-migration-count.mjs --readme <path>    # another copy of the guide
 *   node installer/check-migration-count.mjs --plant            # prove it fails a wrong number
 */
import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const MIGRATIONS_DIR = join(REPO_ROOT, 'supabase', 'migrations');

function argValue(flag) {
  const i = process.argv.indexOf(flag);
  return i === -1 ? null : process.argv[i + 1];
}

function treeCount() {
  return readdirSync(MIGRATIONS_DIR).filter((name) => name.endsWith('.sql')).length;
}

/** The number the guide states, or null when the sentence is gone (which is also a failure). */
function statedCount(text) {
  const match = /`migrate`\s*\(\s*([0-9]+)\s*ترحيل/.exec(text);
  return match ? Number(match[1]) : null;
}

function judge(readmePath, expected) {
  const text = readFileSync(readmePath, 'utf8');
  const stated = statedCount(text);
  if (stated === null) {
    console.error(
      `FAIL  ${readmePath}: no "migrate (N ترحيل" sentence found. The install-day count has to be ` +
        "stated where the reader meets it; restore the sentence with the tree's number.",
    );
    return 1;
  }
  if (stated !== expected) {
    console.error(
      `FAIL  ${readmePath}: the guide says ${stated} migrations, the tree holds ${expected}. ` +
        `Write ${expected} - the runner applies every supabase/migrations/*.sql in filename order.`,
    );
    return 1;
  }
  console.log(`PASS  ${readmePath}: ${stated} migrations, and the tree holds ${expected}.`);
  return 0;
}

if (process.argv.includes('--plant')) {
  // A check nobody has seen go red is a check that might be comparing a value to itself. The plant
  // writes a guide that states the wrong number and requires this script to refuse it.
  const { mkdtempSync, writeFileSync, rmSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const dir = mkdtempSync(join(tmpdir(), 'migration-count-'));
  const planted = join(dir, 'README.md');
  writeFileSync(planted, '`migrate` (3 ترحيل + RBAC seeds من SQL المجمّد) → wizard\n', 'utf8');
  const red = judge(planted, treeCount());
  rmSync(dir, { recursive: true, force: true });
  if (red === 0) {
    console.error('FAIL  the plant passed: this check cannot go red, so it proves nothing.');
    process.exit(1);
  }
  console.log('PASS  the plant was refused, so the check measures the number.');
  process.exit(0);
}

const readme = argValue('--readme') ?? join(REPO_ROOT, 'installer', 'README.md');
process.exit(judge(readme, treeCount()));
