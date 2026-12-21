#!/usr/bin/env node
/**
 * A MIGRATION FILE IS WRITTEN ONCE. THIS IS THE BUILD-TIME HALF OF THAT RULE.
 *
 * THE DEFECT THIS WAS WRITTEN FROM, 2026-12-20: `20261217001200_audit_chain_position_at_commit.sql` was
 * edited in place three times after release - `03a7a1e4` moved the append's advisory lock from
 * transaction-scoped to session-scoped, `73e2a28d` qualified the anchor's constraint name, a numbering
 * pass touched it again. The runner keys its ledger on the file's STEM, so a database that applied that
 * stem before an edit never re-ran it: fresh installs got the fixed functions and every existing install
 * kept the bodies from before. `check-upgrade-path` found it by comparing an upgraded database's catalogs
 * with a fresh one's.
 *
 * WHY THIS EXISTS BESIDE THE LEDGER HASH. The runner now records the sha256 of the file it applied and
 * reports a mismatch in the run's own result - and it must REPORT rather than refuse, because the app
 * update that carries the edit is the same one asking to boot: a hard mismatch keeps a pharmacy from
 * starting at all. So the ledger makes drift visible on every start, and only a commit-time check stops
 * the edit being made. That is this file. Prevention and detection, in the two places they belong.
 *
 * THE RULE IS GIT'S OWN HISTORY, which is the only place the edit is visible: a file under
 * `supabase/migrations` may not be MODIFIED after the commit that created it. `--diff-filter=M` names
 * exactly those commits. A rename shows as R, not M, and the upgrade gate's ledger comparison is what
 * covers renames.
 *
 * THE ELEVEN THAT ALREADY EXIST are recorded once, in `migration-modifications.allow.json`, as
 * "already edited before this gate existed". They are a TRIAGE LIST, not a permission: each one is a
 * change that reached fresh installs and did not reach upgrades, and each needs the question the audit
 * chain asked - does a database that applied the pre-edit version behave differently? A twelfth edit
 * fails, and so does a recorded count that no longer matches, because a stale exception is a gate lying
 * in the safe direction.
 *
 * WHAT IT CANNOT SEE: an edit made inside the same commit that created the file, and whether a repair
 * migration exists for an edit already recorded. The first is what the ledger hash reports at runtime.
 *
 * USAGE
 *   node tools/design-rules/check-migration-immutability.mjs             the rule
 *   node tools/design-rules/check-migration-immutability.mjs --inventory every edited file with its commits
 *   node tools/design-rules/check-migration-immutability.mjs --plant     prove it fails on a modified file
 */

import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, '../..');
const DIR = 'supabase/migrations';
const ALLOW = join(HERE, 'migration-modifications.allow.json');

const argv = process.argv.slice(2);
const flag = (name) => argv.includes(name);

function git(args, cwd = ROOT) {
  return execFileSync('git', args, { cwd, encoding: 'utf8' }).trim();
}

function migrationsAtHead(cwd = ROOT) {
  return git(['ls-tree', '-r', '--name-only', 'HEAD', DIR], cwd)
    .split('\n')
    .filter((f) => f.endsWith('.sql'));
}

function modifications(cwd = ROOT) {
  const counts = {};
  for (const file of migrationsAtHead(cwd)) {
    const log = git(['log', '--format=%h %cs %s', '--diff-filter=M', '--', file], cwd);
    counts[file] = log ? log.split('\n').filter(Boolean) : [];
  }
  return counts;
}

function plant() {
  // A REAL REPOSITORY, because the rule IS git's history: a fixture that fakes the log would prove the
  // comparison and not the instrument.
  const dir = mkdtempSync(join(tmpdir(), 'migration-immutability-'));
  try {
    git(['init', '-q'], dir);
    git(['config', 'user.email', 'plant@example.com'], dir);
    git(['config', 'user.name', 'plant'], dir);
    mkdirSync(join(dir, DIR), { recursive: true });
    writeFileSync(join(dir, DIR, '20260101000000_plant.sql'), 'SELECT 1;\n');
    writeFileSync(join(dir, 'untouched.sql'), 'SELECT 1;\n');
    git(['add', '-A'], dir);
    git(['commit', '-qm', 'create'], dir);
    writeFileSync(join(dir, DIR, '20260101000000_plant.sql'), 'SELECT 2;\n');
    git(['add', '-A'], dir);
    git(['commit', '-qm', 'edit in place'], dir);
    const found = modifications(dir);
    const planted = Object.entries(found).filter(([, commits]) => commits.length > 0);
    const ok = planted.length === 1 && planted[0][0].endsWith('20260101000000_plant.sql');
    console.log(
      `${ok ? 'SELF-TEST PASS' : 'SELF-TEST FAIL'}  a file created then modified reports ${planted.length} modified file(s)` +
        (ok ? ` (${planted[0][0]})` : ' - expected exactly the planted one'),
    );
    return ok ? 0 : 1;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

function main() {
  if (flag('--plant')) return plant();

  if (!existsSync(ALLOW)) {
    console.error(
      `COULD NOT RUN  ${ALLOW} is missing, so there is no record of which files may be edited.`,
    );
    return 2;
  }
  const allow = JSON.parse(readFileSync(ALLOW, 'utf8')).files ?? {};
  let found;
  try {
    found = modifications();
  } catch (error) {
    console.error(
      `COULD NOT RUN  git history is not readable here: ${String(error.message).split('\n')[0]}`,
    );
    return 2;
  }
  const files = Object.keys(found);
  if (!files.length) {
    console.error(
      `REFUSING  no .sql file under ${DIR} at HEAD - an empty subject set is not a clean tree.`,
    );
    return 2;
  }

  const modified = files.filter((f) => found[f].length > 0);
  const allowed = Object.keys(allow);
  let failures = 0;
  let stale = 0;

  for (const file of modified) {
    const commits = found[file];
    const recorded = allow[file] ?? 0;
    if (commits.length > recorded) {
      failures += 1;
      console.error(
        `✖ ${file} edited after it was created: ${commits.length} edit(s) against ${recorded} recorded`,
      );
      for (const c of commits.slice(recorded)) console.error(`    ${c}`);
      console.error(
        '  The runner keys its ledger on the file stem, so an edit never runs on a database that',
      );
      console.error(
        '  applied the stem before it. Ship a new migration that re-creates the object.',
      );
    } else if (commits.length < recorded) {
      stale += 1;
      console.error(
        `✖ ${file} records ${recorded} edit(s) and has ${commits.length} - lower the record in this commit`,
      );
    }
  }
  for (const file of allowed) {
    if (!files.includes(file)) {
      stale += 1;
      console.error(`✖ ${file} is recorded and is not a migration at HEAD - remove its line`);
    }
  }

  if (flag('--inventory')) {
    for (const file of modified) {
      console.log(`${found[file].length} ${file}`);
      for (const c of found[file]) console.log(`    ${c}`);
    }
  }

  console.log(
    `migrations: ${files.length} file(s) at HEAD, ${modified.length} edited after creation, ` +
      `${allowed.length} recorded as already edited before this gate existed`,
  );
  if (failures) {
    console.error(
      `FAIL  ${failures} migration file(s) edited beyond what is recorded; ${stale} stale record(s)`,
    );
    return 1;
  }
  if (stale) {
    console.error(
      `STALE  ${stale} record(s) no longer match the history - lower them in this commit`,
    );
    return 3;
  }
  console.log(
    `PASS  every migration at HEAD is as it was created, except the ${allowed.length} recorded`,
  );
  return 0;
}

process.exit(main());
