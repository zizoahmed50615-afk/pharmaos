#!/usr/bin/env node
/**
 * tools/design-rules/check-abstention-consumers.mjs — does every caller consume an abstention?
 *
 * WHY THIS EXISTS, 1 January 2027. Two instruments in one night documented four answers and had a caller
 * that read two. `check-register-fresh.mjs` distinguishes PASS, FAIL, NOT MEASURED (78) and NOT RUN, and
 * design-gates.yml ran it bare, so its abstention was a non-zero exit and Actions called it a red: on run
 * 53072036417 (d4c1d58) all four quarter jobs died at that step before pnpm install and the run measured
 * no row at all. `lane-handoff.sh` returns 78 for "two checks need a database that is not set", and land.sh
 * called it bare under `set -e`, so the chain stopped at step 6 and steps 7 to 12 never ran.
 *
 * The shape is the same one this repository has paid for before: an instrument whose answer is richer than
 * the caller's reading of it. A guard nobody runs is indistinguishable from a missing guard; an abstention
 * nobody consumes is indistinguishable from a failure, and it is worse, because the failure is a lie about
 * a tree that was never measured.
 *
 * WHAT IT CHECKS. Three things, and each of them can fail:
 *   1. POPULATION. Every script under tools/ that contains a real exit-78 statement has a row in
 *      tools/design-rules/abstention-consumers.json. A new abstaining script cannot arrive undeclared.
 *   2. THE CALLERS. For every row that abstains, every place in the tree that names the script is declared
 *      in that row, with the verdict - how this caller consumes the 78 - and a sentence saying why that
 *      verdict is right. A new call site cannot arrive undeclared, and a declared call site that has gone
 *      away is a stale row, not a pass.
 *   3. THE VERDICTS. Each verdict is one of a closed set, and each carries its reason. "Not an invocation"
 *      is a verdict and needs its reason too, because the census reads text and a name in a sentence looks
 *      exactly like a name in a command.
 *
 * WHAT IT DOES NOT CHECK. That a caller's verdict is TRUE. It cannot: deciding that a shell script handles
 * 78 means reading what it does with $?. So the registry is authored and reviewed, the way the suite
 * manifest is, and this gate makes the review mandatory rather than optional. A row that says
 * "records-and-continues" about a caller that exits on 78 is a lie this gate cannot catch - the plant below
 * catches the shape, and a reviewer catches the lie.
 *
 * Usage:
 *   node tools/design-rules/check-abstention-consumers.mjs            # check the tree
 *   node tools/design-rules/check-abstention-consumers.mjs --list     # print the census, author from it
 *   node tools/design-rules/check-abstention-consumers.mjs --plant    # prove the checks can fail
 *
 * Exit: 0 every abstention has a consuming caller, 1 a gap, 2 the registry is missing or unreadable.
 */
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import { join, relative, basename, resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const REGISTRY = 'tools/design-rules/abstention-consumers.json';
// THE CENSUS IS tools/, WHICH IS THE RULE'S OWN POPULATION. Amendment 4 to docs/register-aggregate-rule.md
// states it that way - "any script under tools/ that documents an abstention exit code" - and a census that
// quietly widened it to every gate in apps/web would report a number nobody asked for and make the gate's
// first green depend on authoring 48 rows about the harness. The caller population below is still the whole
// tree's workflows and shell scripts, because a tools/ script can be called from anywhere.
const SCAN_DIRS = ['tools'];
const SCAN_EXT = new Set(['.sh', '.mjs', '.js', '.py', '.yml', '.yaml', '.txt']);
const SKIP_DIRS = new Set([
  'node_modules',
  '.git',
  '.venv',
  'venv',
  'dist',
  'build',
  '.next',
  '.turbo',
  'coverage',
  '__pycache__',
]);
const VERDICTS = new Set([
  'records-and-continues',
  'propagates-the-78',
  'red-with-a-reason',
  'not-an-invocation',
]);

// A REAL EXIT, NOT A SENTENCE ABOUT ONE. The census reads lines, not syntax: a line whose first non-space
// character is a comment marker is prose, and prose about an exit code is the documentation this gate
// depends on rather than a finding.
const TOKENS = [
  { exts: ['.sh'], re: /(^|[^#\w])exit 78\b/ },
  { exts: ['.mjs', '.js'], re: /process\.exit\(78\)/ },
  { exts: ['.py'], re: /sys\.exit\(78\)|\bexit\(78\)/ },
];
function isComment(line) {
  const t = line.trimStart();
  return t.startsWith('#') || t.startsWith('//') || t.startsWith('*') || t.startsWith('/*');
}

function walk(dir, out = []) {
  let entries;
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return out;
  }
  for (const e of entries) {
    if (SKIP_DIRS.has(e.name)) continue;
    const full = join(dir, e.name);
    if (e.isDirectory()) walk(full, out);
    else if (e.isFile() && SCAN_EXT.has(e.name.slice(e.name.lastIndexOf('.')))) out.push(full);
  }
  return out;
}

const ALL_DIRS = ['tools', 'apps', 'scripts', '.github'];
function files(dirs = SCAN_DIRS) {
  const out = [];
  for (const d of dirs) {
    const full = join(ROOT, d);
    if (existsSync(full)) walk(full, out);
  }
  return out.map((f) => relative(ROOT, f)).sort();
}

function lines(rel) {
  return readFileSync(join(ROOT, rel), 'utf8').split('\n');
}

// THE POPULATION: every file that really exits 78, and the lines that say so.
function census(filesList = files()) {
  const found = new Map();
  for (const rel of filesList) {
    const ext = rel.slice(rel.lastIndexOf('.'));
    const tokens = TOKENS.filter((t) => t.exts.includes(ext));
    if (tokens.length === 0) continue;
    const hits = [];
    lines(rel).forEach((line, i) => {
      if (isComment(line)) return;
      if (tokens.some((t) => t.re.test(line))) hits.push(i + 1);
    });
    if (hits.length) found.set(rel, hits);
  }
  return found;
}

// THE CALL SITES, AND THE POPULATION THEY ARE READ FROM. A caller that can silently turn an abstention into
// a red is one that runs a command and does not look at its exit code: a CI step, a shell script, and the
// preflight command lists. A test file that spawns a gate asserts on the code it gets, and a node or python
// module that spawns one reads the status it receives - so those are NOT in this population, and the
// exclusion is stated here rather than left to be guessed at by whoever reads a green run.
function isCallerPopulation(rel) {
  if (rel.startsWith('.github/workflows/') && (rel.endsWith('.yml') || rel.endsWith('.yaml')))
    return true;
  if (rel.endsWith('.sh')) return true;
  if (rel.startsWith('tools/preflight/') && rel.endsWith('.txt')) return true;
  return false;
}
function callSites(script, filesList = files(ALL_DIRS)) {
  const name = basename(script);
  const re = new RegExp(name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const out = [];
  for (const rel of filesList) {
    if (rel === script || rel === REGISTRY || rel.endsWith('.md')) continue;
    if (!isCallerPopulation(rel)) continue;
    lines(rel).forEach((line, i) => {
      if (isComment(line)) return;
      if (re.test(line)) out.push({ file: rel, line: i + 1 });
    });
  }
  return out;
}

function loadRegistry() {
  const path = join(ROOT, REGISTRY);
  if (!existsSync(path)) return null;
  try {
    return JSON.parse(readFileSync(path, 'utf8'));
  } catch {
    return null;
  }
}

// THE CHECKS, AS A PURE FUNCTION OF (census, registry, callSitesOf) so --plant can drive the same code with
// fixtures instead of a copy of the rules. A plant that exercises a different implementation proves nothing
// about the one that runs.
function check({ censusMap, registry, sitesOf }) {
  const problems = [];
  const rows = new Map();
  const ruleSeen = new Map();
  for (const row of registry.scripts || []) {
    if (!row.path) {
      problems.push('a registry row has no path');
      continue;
    }
    if (rows.has(row.path)) problems.push(`the registry names ${row.path} twice`);
    rows.set(row.path, row);
    if (typeof row.why !== 'string' || row.why.trim().length < 20) {
      problems.push(`${row.path}: the row needs a sentence saying what it abstains about`);
    }
    if (typeof row.abstains !== 'boolean')
      problems.push(`${row.path}: the row needs abstains: true or false`);
  }

  // 1. population: every abstaining file is declared, and every declaration is still true
  for (const [rel, hits] of censusMap) {
    if (!rows.has(rel)) {
      problems.push(
        `UNDECLARED: ${rel} exits 78 at line ${hits.join(', ')} and has no row in ${REGISTRY}`,
      );
    }
  }
  for (const [rel, row] of rows) {
    if (row.abstains === true && !censusMap.has(rel)) {
      problems.push(
        `STALE: ${rel} is declared as abstaining and no exit-78 statement is in it any more`,
      );
    }
    if (row.abstains === false && censusMap.has(rel)) {
      problems.push(
        `MISDECLARED: ${rel} is declared as not abstaining and exits 78 at line ${censusMap.get(rel).join(', ')}`,
      );
    }
    if (row.abstains !== true) continue;

    // 2. callers: every site is declared, every declaration still exists
    const declared = new Map((row.callers || []).map((c) => [c.file, c]));
    for (const c of row.callers || []) {
      if (!VERDICTS.has(c.consumes)) {
        problems.push(
          `${rel} -> ${c.file}: "${c.consumes}" is not one of ${[...VERDICTS].join(', ')}`,
        );
      }
      if (typeof c.why !== 'string' || c.why.trim().length < 20) {
        problems.push(`${rel} -> ${c.file}: the verdict needs a sentence saying why it is right`);
      }
      // A DELIBERATE RED MUST NAME THE RULE, NOT THE REASON. "red-with-a-reason, because it should be red"
      // satisfies a registry that records decisions and launders them: the abstention is then a red by
      // decision instead of by accident, and the guard has been taught to accept exactly what it exists to
      // catch. So a red row has to state the condition under which this abstention is NOT a red - a rule a
      // reader can test against the tree, rather than an excuse a reader cannot.
      if (c.consumes === 'red-with-a-reason') {
        const rule = typeof c.rule === 'string' ? c.rule.trim() : '';
        if (rule.length < 40) {
          problems.push(
            `${rel} -> ${c.file}: a red verdict must state the rule - the condition under which this abstention is NOT a red - not only the reason it is one`,
          );
        } else if (!/\b(when|if|unless|cannot|must)\b/.test(rule)) {
          problems.push(
            `${rel} -> ${c.file}: the rule "${rule.slice(0, 60)}..." names no condition (when / if / unless / cannot / must); a sentence that only asserts the red is an excuse, not a rule`,
          );
        } else if (rule.split(/\s+/).length < 10) {
          problems.push(
            `${rel} -> ${c.file}: the rule is ${rule.split(/\s+/).length} words; a rule states the condition in a sentence, because a phrase can name a condition without saying what would make it true`,
          );
        }
        // TWO CONDITIONS CANNOT SHARE ONE RULE. The realistic failure is not a rule that says nothing - the
        // keyword check catches that - it is the ninth call site getting a red with the eighth one's rule
        // pasted in: the keyword check passes, and the registry states one condition about two different
        // callers, which reads as a decision and is a copy. Uniqueness is what makes this field one that has
        // to be thought about rather than one that has to be filled.
        if (ruleSeen.has(rule)) {
          problems.push(
            `${rel} -> ${c.file}: this rule is the same text as the one for ${ruleSeen.get(rule)}; two different conditions cannot share one rule`,
          );
        } else {
          ruleSeen.set(rule, `${rel} -> ${c.file}`);
        }
      }
    }
    const sites = sitesOf(rel);
    const seen = new Set();
    for (const s of sites) {
      seen.add(s.file);
      if (!declared.has(s.file)) {
        problems.push(
          `UNDECLARED CALLER: ${s.file}:${s.line} names ${basename(rel)} and ${rel} has no verdict for it`,
        );
      }
    }
    for (const file of declared.keys()) {
      if (!seen.has(file))
        problems.push(
          `STALE CALLER: ${rel} declares a caller in ${file} and nothing there names it any more`,
        );
    }
  }
  return problems;
}

const argv = process.argv.slice(2);
const known = new Set(['--list', '--plant']);
for (const a of argv) {
  if (!known.has(a)) {
    console.log(`check-abstention-consumers: unknown argument ${a}. Accepted: --list, --plant`);
    process.exit(2);
  }
}

if (argv.includes('--plant')) {
  // FOUR SHAPES, EACH ONE A DEFECT THIS GATE EXISTS TO CATCH, and one clean fixture so a gate that fails
  // everything is not mistaken for a gate that works.
  const clean = {
    censusMap: new Map([['tools/x/a.mjs', [10]]]),
    registry: {
      scripts: [
        {
          path: 'tools/x/a.mjs',
          abstains: true,
          why: 'abstains when the ref is absent',
          callers: [
            {
              file: 'tools/x/b.sh',
              consumes: 'records-and-continues',
              why: 'captures the code and records the not-measured',
            },
          ],
        },
      ],
    },
    sitesOf: () => [{ file: 'tools/x/b.sh', line: 3 }],
  };
  const cases = [
    [
      'two reds sharing one rule fail',
      {
        ...clean,
        censusMap: new Map([
          ['tools/x/a.mjs', [10]],
          ['tools/x/c.mjs', [4]],
        ]),
        registry: {
          scripts: [
            {
              ...clean.registry.scripts[0],
              callers: [
                {
                  file: 'tools/x/b.sh',
                  consumes: 'red-with-a-reason',
                  why: 'the caller marks a non-zero as FAIL and stops the run here',
                  rule: 'not a red only when the interpreter pre-check and the gate disagree about the same interpreter',
                },
              ],
            },
            {
              path: 'tools/x/c.mjs',
              abstains: true,
              why: 'abstains when the interpreter is absent',
              callers: [
                {
                  file: 'tools/x/b.sh',
                  consumes: 'red-with-a-reason',
                  why: 'the caller marks a non-zero as FAIL and stops the run here',
                  rule: 'not a red only when the interpreter pre-check and the gate disagree about the same interpreter',
                },
              ],
            },
          ],
        },
        sitesOf: () => [{ file: 'tools/x/b.sh', line: 3 }],
      },
      1,
    ],
    ['a clean tree passes', clean, 0],
    [
      'an abstaining script nobody declared fails',
      { ...clean, censusMap: new Map([...clean.censusMap, ['tools/x/c.mjs', [4]]]) },
      1,
    ],
    [
      'a call site nobody declared fails',
      {
        ...clean,
        sitesOf: () => [
          { file: 'tools/x/b.sh', line: 3 },
          { file: '.github/workflows/w.yml', line: 9 },
        ],
      },
      1,
    ],
    ['a declared caller that has gone away fails', { ...clean, sitesOf: () => [] }, 1],
    [
      'a verdict outside the set fails',
      {
        ...clean,
        registry: {
          scripts: [
            {
              ...clean.registry.scripts[0],
              callers: [
                {
                  file: 'tools/x/b.sh',
                  consumes: 'handled',
                  why: 'captured the code and recorded the not-measured',
                },
              ],
            },
          ],
        },
      },
      1,
    ],
    [
      'a red verdict with no rule fails',
      {
        ...clean,
        registry: {
          scripts: [
            {
              ...clean.registry.scripts[0],
              callers: [
                {
                  file: 'tools/x/b.sh',
                  consumes: 'red-with-a-reason',
                  why: 'the caller marks a non-zero as FAIL and stops the run here',
                },
              ],
            },
          ],
        },
      },
      1,
    ],
    [
      'a red verdict whose rule names no condition fails',
      {
        ...clean,
        registry: {
          scripts: [
            {
              ...clean.registry.scripts[0],
              callers: [
                {
                  file: 'tools/x/b.sh',
                  consumes: 'red-with-a-reason',
                  why: 'the caller marks a non-zero as FAIL and stops the run here',
                  rule: 'it is a red because it should be a red and the caller stops the run',
                },
              ],
            },
          ],
        },
      },
      1,
    ],
    [
      'a row with no sentence fails',
      { ...clean, registry: { scripts: [{ ...clean.registry.scripts[0], why: 'short' }] } },
      1,
    ],
  ];
  let failed = 0;
  for (const [name, fixture, want] of cases) {
    const problems = check(fixture);
    const got = problems.length === 0 ? 0 : 1;
    const ok = got === want;
    if (!ok) failed += 1;
    console.log(
      `${ok ? 'ok  ' : 'FAIL'}  ${name}  (exit ${got}, wanted ${want})${problems.length ? ' - ' + problems[0] : ''}`,
    );
  }
  console.log(
    failed === 0
      ? `PLANT PASS  ${cases.length} arms, each classified where it should be`
      : `PLANT FAIL  ${failed} arm(s)`,
  );
  process.exit(failed === 0 ? 0 : 1);
}

const censusMap = census();
const registry = loadRegistry();
if (!registry) {
  console.log(
    `check-abstention-consumers: ${REGISTRY} is missing or is not JSON - a census with no declarations is not a pass`,
  );
  process.exit(2);
}

if (argv.includes('--list')) {
  console.log(`${censusMap.size} file(s) exit 78:`);
  for (const [rel, hits] of censusMap) {
    const row = (registry.scripts || []).find((r) => r.path === rel);
    console.log(`  ${rel}  (lines ${hits.join(', ')})${row ? '' : '   <- UNDECLARED'}`);
    if (row && row.abstains)
      for (const s of callSites(rel)) console.log(`      caller ${s.file}:${s.line}`);
  }
  process.exit(0);
}

const problems = check({ censusMap, registry, sitesOf: (rel) => callSites(rel) });
if (problems.length) {
  for (const p of problems) console.log(`FAIL  ${p}`);
  console.log(
    `check-abstention-consumers: ${problems.length} gap(s). A script that documents an abstention needs a caller that consumes it.`,
  );
  process.exit(1);
}
const abstaining = (registry.scripts || []).filter((r) => r.abstains).length;
const callers = (registry.scripts || [])
  .filter((r) => r.abstains)
  .reduce((n, r) => n + (r.callers || []).length, 0);
console.log(
  `OK: ${censusMap.size} file(s) exit 78, ${abstaining} of them declared as abstaining, ${callers} call site(s) each with a verdict`,
);
