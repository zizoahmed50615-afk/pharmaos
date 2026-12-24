// The API is type-checked, and the debt it carries is a number that only goes down.
//
// WHY THIS EXISTS: mypy strict has been configured in apps/api/pyproject.toml for months and invoked by
// nothing. Tonight three Python tests were committed that had never run, and one of them asserted
// `vendor_accepted_kids() == ()` against a function returning frozenset[str] - False in Python, in every
// environment, on every product. `--strict` includes --strict-equality, which flags exactly that comparison.
// A checker that nobody runs is the same species as the nine gates that nothing invoked: the programme counts
// it as coverage and it measures nothing.
//
// WHY A BUDGET AND NOT A CLEAN RUN: the tree carries 83 errors in 24 files today. A gate that demands zero
// would be red for reasons nobody is working on, and a red gate teaches people to ignore it. So the budget is
// a debt: each file's count is recorded, the gate fails if any count RISES or a new file appears, and the way
// down is a commit that lowers a number. Lowering is always allowed; raising needs the budget regenerated in
// the same commit and the reason in the message.
//
// SCOPE: src/pharmaos_api. The test tree is not analysable yet (2,294 errors), so it is not in the budget -
// and that is stated here rather than implied, because the bug this gate was built for was in a test.
//
// Usage: node tools/design-rules/check-api-types.mjs [--update] [--plant] [--python PATH]
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const API = resolve(REPO_ROOT, 'apps/api');
const BUDGET = resolve(REPO_ROOT, 'tools/design-rules/api-types-budget.json');
const argv = process.argv.slice(2);
const opt = (name) => {
  const i = argv.indexOf(`--${name}`);
  return i === -1 ? null : argv[i + 1];
};
const update = argv.includes('--update');
const plant = argv.includes('--plant');

const candidates = [opt('python'), process.env.PHARMAOS_API_PYTHON, 'python3.12', 'python3'].filter(
  Boolean,
);
const hasMypy = (python) => {
  try {
    execFileSync(python, ['-m', 'mypy', '--version'], { stdio: ['ignore', 'pipe', 'pipe'] });
    return true;
  } catch {
    return false;
  }
};
const python = candidates.find(hasMypy);

if (!python) {
  // NOT RUN IS NOT GREEN. A type gate that silently passes where mypy is absent is the defect this file is
  // about, so the absence is a failure with the fix in the message.
  console.error(
    `FAIL check-api-types: NOT RUN - no interpreter with mypy among ${candidates.join(', ')}. ` +
      'Set PHARMAOS_API_PYTHON to the 3.12 interpreter that has mypy installed (apps/api requires >=3.12).',
  );
  // 78 is EX_CONFIG: the runner reports this as COULD NOT RUN and counts it as neither a pass nor a
  // failure. The precondition is named above; a missing interpreter is not a type error in the code.
  process.exit(78);
}

let output = '';
try {
  output = execFileSync(python, ['-m', 'mypy', 'src/pharmaos_api'], {
    cwd: API,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  });
} catch (error) {
  output = `${String(error.stdout ?? '')}${String(error.stderr ?? '')}`;
}

// SEPARATORS NORMALISED BEFORE ANYTHING IS COUNTED. mypy prints the path it was given, and on
// Windows that is src\pharmaos_api\cli.py - the pattern below asks for a forward slash, so on the
// Windows runner this gate counted 0 errors in 0 files and passed while the tree carried ~129.
// Measured 24 Dec 2026 on the suite run 51462126360:
//   mypy strict (...): 0 error(s) in 0 file(s), budget 98
//   check-api-types: OK - no file above its recorded type debt
// on the same tree where the plain `mypy src` step in the same venv reported "Found 130 errors in
// 43 files". A gate that cannot see a finding is worse than a gate that is red: it reports the one
// number nobody can argue with - zero.
const normalised = output.replaceAll('\\', '/');
const counts = {};
for (const line of normalised.split('\n')) {
  const m = line.match(/^(src\/[^\s:]+\.py):\d+: error:/);
  if (m) counts[m[1]] = (counts[m[1]] ?? 0) + 1;
}
const total = Object.values(counts).reduce((a, b) => a + b, 0);

if (update) {
  const budget = {
    measured_at: new Date().toISOString().slice(0, 10),
    command: 'mypy src/pharmaos_api (apps/api/pyproject.toml, strict)',
    scope: 'src/pharmaos_api only; the test tree is not yet analysable (see the gate header)',
    total,
    files: Object.fromEntries(Object.entries(counts).sort(([a], [b]) => a.localeCompare(b))),
  };
  writeFileSync(BUDGET, `${JSON.stringify(budget, null, 2)}\n`);
  console.log(
    `check-api-types: budget regenerated - ${total} error(s) in ${Object.keys(counts).length} file(s)`,
  );
  process.exit(0);
}

if (!existsSync(BUDGET)) {
  console.error(
    `FAIL check-api-types: no budget at ${BUDGET} - run with --update and commit the result`,
  );
  process.exit(1);
}
const budget = JSON.parse(readFileSync(BUDGET, 'utf8'));

// The plant: a fabricated rise must fail the comparison. A budget gate that cannot fail is a number in a file.
const measured = plant
  ? {
      ...counts,
      'src/pharmaos_api/licensing/vendor_key.py':
        (counts['src/pharmaos_api/licensing/vendor_key.py'] ?? 0) + 1,
    }
  : counts;
const measuredTotal = Object.values(measured).reduce((a, b) => a + b, 0);

const problems = [];
for (const [file, count] of Object.entries(measured)) {
  const allowed = budget.files[file] ?? 0;
  if (count > allowed) {
    problems.push(
      `${file}: ${count} type error(s), budget ${allowed}${allowed === 0 ? ' (new)' : ''} - the debt went up`,
    );
  }
}
if (measuredTotal > budget.total) {
  problems.push(`total ${measuredTotal}, budget ${budget.total} - the debt went up`);
}

const paid = Object.entries(budget.files).filter(([f, n]) => (measured[f] ?? 0) < n).length;

// THE TABLE, ON EVERY RUN. The summary prints a total and the FAIL lines name only the files that
// rose, so the two questions a reader actually has - which files are below budget, and does this
// count agree with the other platform's - could not be answered from a run: on 24 Dec 2026 the gate
// said "8 file(s) are below budget" and named none of them, and the only way to find out which was
// to run mypy by hand. One line per file, measured against recorded, is that denominator.
const table = [...new Set([...Object.keys(measured), ...Object.keys(budget.files)])]
  .sort()
  .map((f) => {
    const got = measured[f] ?? 0;
    const allowed = budget.files[f] ?? 0;
    const state = got > allowed ? 'ABOVE' : got < allowed ? 'below' : 'equal';
    return `  ${state.padEnd(5)} ${String(got).padStart(3)} / ${String(allowed).padStart(3)}  ${f}`;
  });

if (plant) {
  const planted = problems.length > 0 ? 'CAUGHT' : 'NOT CAUGHT';
  // The table is a diagnostic, so the plant exercises it: the fabricated rise must show up in it.
  const shown = table.some((l) => l.startsWith('  ABOVE') && l.includes('licensing/vendor_key.py'));
  console.log(
    `self-test: a fabricated rise ${planted}${shown ? '' : ', and the per-file table did not show it'}`,
  );
  process.exit(planted === 'CAUGHT' && shown ? 0 : 1);
}

console.log(
  `  mypy strict (${python}): ${measuredTotal} error(s) in ${Object.keys(measured).length} file(s), budget ${budget.total}`,
);
if (paid > 0)
  console.log(
    `  ${paid} file(s) are below budget - lower them with --update in the commit that fixes them`,
  );
console.log(`  per-file, measured / recorded (${table.length} file(s)):`);
for (const line of table) console.log(line);
if (problems.length > 0) {
  for (const p of problems) console.error(`FAIL ${p}`);
  process.exit(1);
}
console.log('check-api-types: OK - no file above its recorded type debt');
