#!/usr/bin/env node
// NO ROW RAN THE WHOLE WEB SUITE, SO A FILE COULD BE RED ON THE TREE INDEFINITELY.
//
// On 2026-12-19 another lane reported its own work and mentioned that src/components/top-menus.test.tsx
// failed 19 of its tests with "No QueryClient set" while the rest of apps/web passed (1350 tests, 1
// skipped). The release queue had been counting web tests file by file - "2 files, 9 tests, 9 passed"
// for reports - so every row that mentioned web tests was true and the tree was still red. Same shape
// as the seven population greens: a true statement about a set nobody could name.
//
// PROVED TO FIRE, 2026-12-19: run on the tree it names the failing file and the failing test from the suite's own
// output instead of printing a count - it was written after src/components/top-menus.test.tsx failed 19 of its tests
// ("No QueryClient set") while every per-file row in the release queue was green. The NOT RUN arm is proved by the
// absence of vitest, which prints NOT RUN and exits non-zero rather than a clean zero.
// This row runs the suite. It prints how many files and how many tests ran, and it refuses green when
// it cannot say - a count, not a verdict.
// THE OTHER ARM: a green suite prints the file and test counts (132 files, 1373 tests on the tree it was written on).
// NOT re-run in this session, so that arm is recorded from that run and is not claimed as measured tonight.
//
// ONE CLOCK IS NOT THE SUITE. This gate ran the web suite once, under whatever TZ the machine had, while the CI
// job runs it three times - UTC, the pharmacy's own clock and one ahead of it - because a defect that only shows
// under one clock is exactly the kind the other two cannot see. So the design chain could be green on a suite
// that is red in Cairo, and the first place anyone learned otherwise was CI. This gate now runs the same three
// arms, COLLECTING rather than aborting, for the reason the CI job collects: a loop that stops at the first red
// arm reports "red in UTC" and says nothing about the arm the step exists for.
//
// THE ZONES ARE READ FROM THE CI JOB, NOT COPIED HERE. A second list in this file would drift from the first
// silently, and the two would then disagree about what "the suite passed" means while both looked green. The
// gate parses the workflow's own `for zone in ...` loop and refuses when it cannot find exactly one - a list
// with two owners is the defect, and so is a list with none.
import { spawnSync } from 'node:child_process';
import { execSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

// THE ROW READS STDOUT. A failure printed only on stderr showed as a blank row in the runner on this
// row's first run - red for the right reason and unable to say it, which is the defect this gate
// exists to remove from others. Every sentence goes to both streams so the row and the log agree.
const report = (sentence) => {
  console.log(sentence);
  console.error(sentence);
};

const WEB = resolve(dirname(fileURLToPath(import.meta.url)), '../../apps/web');
// THE PACKAGE THIS GATE RUNS, BY THE NAME ITS OWN package.json GIVES IT. A failure sentence that says "the
// suite" leaves the reader to work out which package printed the summary; the name comes from the file the
// gate actually runs in, so a sentence and a package cannot drift apart.
const PACKAGE = (() => {
  try {
    return JSON.parse(readFileSync(resolve(WEB, 'package.json'), 'utf8')).name ?? 'apps/web';
  } catch {
    return 'apps/web';
  }
})();
// The control character is the point: this strips the ANSI colour escapes a child process writes, so the text
// the message prints is the sentence and not its formatting. It lives above the arms because every arm needs it.
// eslint-disable-next-line no-control-regex
const strip = (text) => text.replace(/\u001b\[[0-9;]*m/g, '');

// EVERY SUMMARY, NOT THE FIRST ONE. This gate read `plain.match(...)`, which returns the FIRST match and
// silently drops the rest. That was invisible while one package printed one summary; the push-time row now
// runs apps/web and packages/ui, and each prints its own, so a first-match read reports apps/web's numbers as
// if they were the whole run - a green count describing half of what it ran, which is the defect this whole
// night has been about. The parser reads all of them, and a run that printed one summary reports one summary:
// it never invents a second, and it never lets one stand in for two.
const summaries = (plain) => {
  // EVERY SUMMARY, AND EVERY COUNT IN IT. The first version matched `(\d+)\s+passed`, so a summary that
  // carries skipped and no passed did not match at all: an all-skipped package vanished, and in a run of
  // two packages the totals silently became the passing package's own numbers with the arm exiting 0.
  // Measured on this tree, an all-skipped package prints exactly
  //   " Test Files  1 skipped (1)" and "      Tests  1 skipped (1)"
  // (vitest 5.0.5, apps/web, a file whose only case is it.skip), which the old pattern could not see.
  const all = (label) =>
    [...plain.matchAll(new RegExp(`${label}\\s+([^(\\n]*)\\(\\d+\\)`, 'g'))].map((m) => {
      const counts = { passed: 0, failed: 0, skipped: 0, todo: 0 };
      for (const c of m[1].matchAll(/(\d+)\s+(passed|failed|skipped|todo)/g)) {
        counts[c[2]] += Number(c[1]);
      }
      return counts;
    });
  return { files: all('Test Files'), tests: all('Tests') };
};

// THE POPULATION THIS GATE INVOKES, AND THE COUNT IS CHECKED AGAINST IT. One arm spawns `vitest run` once,
// in apps/web, so one arm prints one file summary and one test summary. The old code compared the two
// summary counts to EACH OTHER, which both sides satisfy at 1, so a package that printed nothing at all was
// invisible. A count that cannot be compared to the population it should have is a count nobody can audit.
const SUITES_PER_ARM = 1;

if (process.argv.includes('--self-test')) {
  // A PLANT IN EACH DIRECTION. Undercount: two summaries in one run must be read as two and added, not as the
  // first one. Overcount: one summary must be reported as one, because a parser that reports two from one
  // claims coverage it never had.
  const cases = [
    {
      name: 'two summaries are both read (undercount direction)',
      plain:
        ' Test Files  201 passed (201)\n      Tests  1934 passed | 1 skipped (1935)\n Test Files  10 passed (10)\n      Tests  88 passed (88)\n',
      want: { fileSummaries: 2, filesPassed: 211, testSummaries: 2, testsPassed: 2022 },
    },
    {
      name: 'one summary is one summary (overcount direction)',
      plain: ' Test Files  201 passed (201)\n      Tests  1934 passed | 1 skipped (1935)\n',
      want: { fileSummaries: 1, filesPassed: 201, testSummaries: 1, testsPassed: 1934 },
    },
    {
      name: 'a failed arm still reports both numbers',
      plain:
        ' Test Files  1 failed | 200 passed (201)\n      Tests  3 failed | 1931 passed (1934)\n',
      want: {
        fileSummaries: 1,
        filesPassed: 200,
        filesFailed: 1,
        testsPassed: 1931,
        testsFailed: 3,
      },
    },
    {
      name: 'no summary is not a zero',
      plain: 'No test files found, exiting with code 1\n',
      want: { fileSummaries: 0, testSummaries: 0 },
    },
    {
      // MEASURED, NOT ASSUMED: vitest 5.0.5 in apps/web, one file whose only case is it.skip, prints these
      // two lines. The old pattern required "passed" and read this as no summary at all.
      name: 'a package that is all skipped is a summary with zero passed, not a missing summary',
      plain: ' Test Files  1 skipped (1)\n      Tests  1 skipped (1)\n',
      want: {
        fileSummaries: 1,
        filesPassed: 0,
        filesSkipped: 1,
        testSummaries: 1,
        testsPassed: 0,
        testsSkipped: 1,
      },
    },
    {
      // THE HALF-FIXED CASE THE ROW NAMED: one passing package and one all-skipped package in one run. Both
      // summaries are read now, so the totals cannot be mistaken for the passing package's own numbers.
      name: 'a passing package beside an all-skipped one reports both summaries',
      plain:
        ' Test Files  201 passed (201)\n      Tests  1934 passed | 1 skipped (1935)\n' +
        ' Test Files  1 skipped (1)\n      Tests  1 skipped (1)\n',
      want: {
        fileSummaries: 2,
        filesPassed: 201,
        testSummaries: 2,
        testsPassed: 1934,
        testsSkipped: 2,
      },
    },
  ];
  let failures = 0;
  for (const testCase of cases) {
    const got = summaries(testCase.plain);
    const observed = {
      fileSummaries: got.files.length,
      filesPassed: got.files.reduce((total, one) => total + one.passed, 0),
      filesFailed: got.files.reduce((total, one) => total + one.failed, 0),
      filesSkipped: got.files.reduce((total, one) => total + one.skipped, 0),
      testSummaries: got.tests.length,
      testsPassed: got.tests.reduce((total, one) => total + one.passed, 0),
      testsFailed: got.tests.reduce((total, one) => total + one.failed, 0),
      testsSkipped: got.tests.reduce((total, one) => total + one.skipped, 0),
    };
    const wrong = Object.entries(testCase.want).filter(([key, value]) => observed[key] !== value);
    if (wrong.length) {
      failures += 1;
      report(
        `self-test FAIL: ${testCase.name} - ${wrong.map(([key, value]) => `${key} is ${observed[key]} not ${value}`).join(', ')}`,
      );
    } else {
      report(`self-test pass: ${testCase.name}`);
    }
  }
  report(
    `check:web-tests self-test: ${cases.length - failures}/${cases.length} plant(s) behaved. It reads every summary, so a run of two packages is two summaries and a run of one is one.`,
  );
  process.exit(failures ? 1 : 0);
}
// THE COUNT NAMES ITS TREE. A count without a tree is a number a reader will quote against a different one:
// 139 files here and 132 on another lane's branch were both true, and relaying either as "the suite" was wrong
// in both directions. The commit and the dirty marker travel with every line this gate prints.
let TREE = 'unknown';
try {
  const commit = execSync('git rev-parse --short HEAD', { cwd: WEB, encoding: 'utf8' }).trim();
  const dirty =
    execSync('git status --porcelain', { cwd: WEB, encoding: 'utf8' }).trim().length > 0;
  TREE = `${commit}${dirty ? '+dirty' : ''}`;
} catch {
  TREE = 'unknown (git unavailable)';
}
const vitest = resolve(WEB, 'node_modules/.bin/vitest');
if (!existsSync(vitest)) {
  // NOT RUN, not FAIL. The suite is not red - it did not run, and a machine without node_modules is a
  // different fact from a tree with a broken test. The runner prints NOT RUN as its own outcome and does
  // not count it as a pass; saying FAIL here would send someone to read a test that never executed.
  report(
    `NOT RUN check:web-tests: no vitest at ${vitest}, so the suite did not run. Install the workspace's node_modules. This is not a pass and it is not a failing test.`,
  );
  process.exit(1);
}

// THE ZONE LIST HAS ONE OWNER. Parsed from the CI job's own loop, and refused unless there is exactly one: a
// copy here would drift from the workflow, and no copy at all means this gate cannot say which clocks it ran.
const CI_WORKFLOW = resolve(WEB, '../../.github/workflows/ci.yml');
let ZONES;
try {
  const workflow = readFileSync(CI_WORKFLOW, 'utf8');
  const loops = [...workflow.matchAll(/^\s*for zone in ([^;]+); do\s*$/gm)];
  if (loops.length !== 1) {
    report(
      `FAIL check:web-tests: the zone list is owned by the CI job in .github/workflows/ci.yml and this gate found ${loops.length} \`for zone in\` loop(s) there. One owner, or the gate cannot say which clocks it ran under.`,
    );
    process.exit(1);
  }
  ZONES = loops[0][1].trim().split(/\s+/).filter(Boolean);
} catch (error) {
  report(
    `FAIL check:web-tests: could not read ${CI_WORKFLOW} (${error.message}), so the zones this suite must run under are unknown.`,
  );
  process.exit(1);
}
if (ZONES.length < 2) {
  report(
    `FAIL check:web-tests: the CI job names ${ZONES.length} zone(s) (${ZONES.join(', ') || 'none'}). One clock is the defect this gate was changed to remove, so a single-zone list is refused rather than run.`,
  );
  process.exit(1);
}

// THE ARM'S BUDGET, AND WHY IT IS NOT A VERDICT. The suite takes about 81 seconds; an arm that has not finished
// in ten minutes has hung, and a hang is NOT MEASURED - the same word CI uses - rather than a failing test.
const ARM_BUDGET_MS = 600_000;
// THE WHOLE GATE HAS A WALL CLOCK, AND IT ENDS IN NOT RUN. A hang is not a red: the suite did not run, and a
// run that is killed by the machine says nothing about the tree. On 1 Jan 2027 this suite did not finish in 110
// seconds on the machine that wired it into CI, so a naive step would either hang the job or time out in a way
// that reads as the suite failing. NOT RUN and exit 78 is the same verdict word the rest of this harness uses
// for "did not measure", and it is a word a reader cannot mistake for a passing suite.
const BUDGET_MS = Number(process.env.WEB_TESTS_BUDGET_SECONDS ?? 1200) * 1000;
const startedAt = Date.now();
const runArm = (zone) => {
  const started = Date.now();
  const run = spawnSync(vitest, ['run'], {
    cwd: WEB,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, CI: '1', TZ: zone },
    timeout: ARM_BUDGET_MS,
  });
  const plain = strip(`${run.stdout ?? ''}${run.stderr ?? ''}`);
  return { zone, run, plain, seconds: Math.round((Date.now() - started) / 1000) };
};

const failedZones = [];
const notMeasuredZones = [];
for (const zone of ZONES) {
  // THE BUDGET IS CHECKED BETWEEN ARMS, not inside one: an arm that is killed mid-suite leaves a suite lock
  // behind, and the next arm would then fail for a reason that has nothing to do with the tree.
  // `>=`, so a budget of zero means every arm is NOT RUN rather than "the first arm sneaks in because zero
  // milliseconds had not elapsed yet". That is what makes the wall clock provable without waiting for a hang.
  if (Date.now() - startedAt >= BUDGET_MS) {
    notMeasuredZones.push(zone);
    report(
      `NOT RUN check:web-tests under TZ=${zone}: the gate's wall clock (${BUDGET_MS / 1000}s) ran out before this arm started, so it did not run and says nothing about the tree.`,
    );
    continue;
  }
  const arm = runArm(zone);
  const read = summaries(arm.plain);
  const files = read.files.length
    ? {
        summaries: read.files.length,
        passed: read.files.reduce((total, one) => total + one.passed, 0),
        failed: read.files.reduce((total, one) => total + one.failed, 0),
        skipped: read.files.reduce((total, one) => total + one.skipped, 0),
      }
    : null;
  const tests = read.tests.length
    ? {
        summaries: read.tests.length,
        passed: read.tests.reduce((total, one) => total + one.passed, 0),
        failed: read.tests.reduce((total, one) => total + one.failed, 0),
        skipped: read.tests.reduce((total, one) => total + one.skipped, 0),
      }
    : null;
  const tail = arm.plain.trim().split('\n').slice(-3).join(' | ');
  if (arm.run.error?.code === 'ETIMEDOUT' || arm.run.signal) {
    notMeasuredZones.push(zone);
    report(
      `NOT RUN check:web-tests under TZ=${zone}: the suite did not finish inside ${ARM_BUDGET_MS / 1000}s, so this arm did not run and says nothing about the tree. Last lines: ${tail}`,
    );
    continue;
  }
  if (arm.run.status !== 0) {
    failedZones.push(zone);
    const failedFiles = files ? files.failed : 'an unknown number of';
    const failedTests = tests ? tests.failed : 'an unknown number of';
    report(
      `FAIL check:web-tests under TZ=${zone}: the web suite exited ${arm.run.status ?? 'with no code'} - ${failedFiles} file(s) and ${failedTests} test(s) failed. Last lines: ${tail}`,
    );
    // NAME THEM. A count sends the reader to run the suite again to find out which; the failing file and test
    // names are already in the output, and the whole reason this gate exists is that a file could be red on the
    // tree indefinitely while every row that mentioned web tests was true.
    const named = [...arm.plain.matchAll(/^\s*(?:FAIL|×)\s+(.+?)(?:\s+\d+ms)?$/gm)].map((m) =>
      m[1].trim(),
    );
    const filesNamed = [...arm.plain.matchAll(/^\s*(?:FAIL|\(failed\))\s+(\S+\.test\.tsx?)/gm)].map(
      (m) => m[1],
    );
    const unique = [...new Set([...filesNamed, ...named])].slice(0, 25);
    if (unique.length) {
      report(
        `  the failing name(s), from the run's own output (${unique.length} shown, at most 25):`,
      );
      for (const name of unique) report(`    ${name}`);
    } else {
      report(
        '  the run named no failing test in a form this gate can read, so the output above is the only record.',
      );
    }
    continue;
  }
  if (!files || !tests) {
    failedZones.push(zone);
    // THE SENTENCE NAMES THE PACKAGE AND WHAT WAS PRINTED. "printed no file/test count" sent a reader to
    // re-run the suite to find out what it did print, and an all-skipped package printed "1 skipped" - a
    // summary this gate could not read rather than a summary that was absent.
    report(
      `FAIL check:web-tests under TZ=${zone}: the suite exited 0 and this arm could read no file/test summary from ${PACKAGE}, so it cannot say how much it ran. Last lines: ${tail}`,
    );
    continue;
  }
  // THE COUNT IS COMPARED TO THE POPULATION, NOT TO ITSELF. One arm runs one suite, so one summary; the old
  // code only compared the file count to the test count, which agrees at 1 when a package printed nothing.
  if (files.summaries !== SUITES_PER_ARM || tests.summaries !== SUITES_PER_ARM) {
    failedZones.push(zone);
    report(
      `FAIL check:web-tests under TZ=${zone}: this arm runs ${SUITES_PER_ARM} suite(s) in ${PACKAGE} and the run printed ${files.summaries} file summar(y/ies) and ${tests.summaries} test summar(y/ies). A count that does not match the population it should have is a count nobody can audit - if the row now runs more packages, SUITES_PER_ARM and the invocation move together. Last lines: ${tail}`,
    );
    continue;
  }
  // THE COUNT NAMES HOW MANY SUMMARIES IT READ. One number for a run of two packages is a true statement
  // about half the run; the summary count is what tells the reader which they are looking at.
  console.log(
    `check:web-tests under TZ=${zone}: ${files.passed} file(s) and ${tests.passed} test(s) ran and passed on ${TREE} in ${arm.seconds}s from ${files.summaries} file summar(y/ies) and ${tests.summaries} test summar(y/ies), ${tests.skipped} test(s) and ${files.skipped} file(s) skipped - a skipped test is not a passed test - ${tail}`,
  );
  if (files.summaries > 1) {
    for (const [index, one] of read.files.entries()) {
      console.log(`  summary ${index + 1}: ${one.passed} file(s) passed, ${one.failed} failed`);
    }
  }
  if (files.summaries !== tests.summaries) {
    failedZones.push(zone);
    report(
      `FAIL check:web-tests under TZ=${zone}: the run printed ${files.summaries} file summar(y/ies) and ${tests.summaries} test summar(y/ies), so this arm cannot pair them and will not report a total. Last lines: ${tail}`,
    );
    continue;
  }
}

// THE SUMMARY NAMES THE ZONES IT DID NOT MEASURE. "3 arms ran" is a true sentence about a set that may include
// an arm that never finished, which is the same shape as the count-only green this gate was written to remove.
report(
  `check:web-tests: ran ${ZONES.length} zone arm(s) (${ZONES.join(', ')}); ${failedZones.length} failed; ${notMeasuredZones.length} not measured.`,
);
// A RED IS A RED AND A NOT RUN IS NOT ONE. The two were the same exit code until 1 Jan 2027, so a machine
// that ran out of wall clock was indistinguishable from a failing suite, and the runner counted a hang as a
// measurement. Red exits 1; a run that did not measure exits 78 and says so in its own words.
if (failedZones.length) {
  report(
    `FAILED ZONES: ${failedZones.join(', ')}${notMeasuredZones.length ? ` (not run: ${notMeasuredZones.join(', ')})` : ''}`,
  );
  process.exit(1);
}
if (notMeasuredZones.length) {
  report(
    `NOT RUN check:web-tests: ${notMeasuredZones.length} of ${ZONES.length} arm(s) did not run (${notMeasuredZones.join(', ')}). This is not a pass and it is not a failing suite - it is a gate that did not measure, and the wall clock is ${BUDGET_MS / 1000}s.`,
  );
  process.exit(78);
}
