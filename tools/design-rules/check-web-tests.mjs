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
import { spawnSync } from 'node:child_process';
import { execSync } from 'node:child_process';
import { existsSync } from 'node:fs';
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

const run = spawnSync(vitest, ['run'], {
  cwd: WEB,
  encoding: 'utf8',
  stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, CI: '1' },
});
const output = `${run.stdout ?? ''}${run.stderr ?? ''}`;
// The control character is the point: this strips the ANSI colour escapes a child process
// writes, so the text the message prints is the sentence and not its formatting.
// eslint-disable-next-line no-control-regex
const strip = (text) => text.replace(/\u001b\[[0-9;]*m/g, '');
const plain = strip(output);
const files = plain.match(/Test Files\s+(?:(\d+)\s+failed\s*\|\s*)?(\d+)\s+passed/);
const tests = plain.match(/Tests\s+(?:(\d+)\s+failed\s*\|\s*)?(\d+)\s+passed/);
const tail = plain.trim().split('\n').slice(-4).join(' | ');

if (run.status !== 0) {
  const failedFiles = files?.[1] ?? 'an unknown number of';
  const failedTests = tests?.[1] ?? 'an unknown number of';
  report(
    `FAIL check:web-tests: the web suite exited ${run.status ?? 'with no code'} - ${failedFiles} file(s) and ${failedTests} test(s) failed. Last lines: ${tail}`,
  );
  // NAME THEM. A count sends the reader to run the suite again to find out which; the failing file and test
  // names are already in the output, and the whole reason this gate exists is that a file could be red on the
  // tree indefinitely while every row that mentioned web tests was true.
  const named = [...plain.matchAll(/^\s*(?:FAIL|×)\s+(.+?)(?:\s+\d+ms)?$/gm)].map((m) =>
    m[1].trim(),
  );
  const filesNamed = [...plain.matchAll(/^\s*(?:FAIL|\(failed\))\s+(\S+\.test\.tsx?)/gm)].map(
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
  process.exit(1);
}
if (!files || !tests) {
  report(
    `FAIL check:web-tests: the suite exited 0 but printed no file/test count, so this row cannot say how much it ran. Last lines: ${tail}`,
  );
  process.exit(1);
}
console.log(
  `check:web-tests: ${files[2]} file(s) and ${tests[2]} test(s) ran and passed on ${TREE}, ${tail}`,
);
