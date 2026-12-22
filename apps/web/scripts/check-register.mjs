#!/usr/bin/env node
/**
 * THE REGISTER, WITH A MEMORY AND A VOICE FOR WHEN IT IS CUT.
 *
 * `check:all` is one `&&` chain, so a run that is interrupted reports the gates it happened to print and says
 * nothing about the ones it never reached. Measured 2026-12-20: a run reached 140 PASS lines and no FAIL, was
 * cut inside the fixtures gate, and read as green - while `lint`, `npm test` and the whole tail of the register
 * had not run at all. A register that reports 140 green because it was interrupted is worse than one that
 * fails, because a failure gets fixed.
 *
 * So this runs the same steps, in the same order, from the same list - `check:all` stays the canonical chain
 * and this reads it rather than keeping a second copy - and after every step it appends the step, its exit
 * code and its duration to a progress file. A run that is killed leaves that file behind, and the next reader
 * gets the truth instead of the tail of a log:
 *
 *   PASS 137 step(s) ran, 137 green, nothing left - the register is complete on <sha>
 *   CUT  cut after "check:fixtures-queue" - 12 step(s) never ran: lint, test, ...
 *
 * Usage: node scripts/check-register.mjs [--from <step>] [--list] [--progress <file>]
 * Exit:  0 all steps green, the failing step's code when one fails, 3 when the run was cut.
 */
import { spawnSync } from 'node:child_process';
import { execSync } from 'node:child_process';
import { readFileSync, writeFileSync, existsSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = resolve(HERE, '..');
const pkg = JSON.parse(readFileSync(join(WEB, 'package.json'), 'utf8'));
const chain = pkg.scripts?.['check:all'];
if (!chain) {
  console.error('check register: package.json has no check:all to read the steps from');
  process.exit(2);
}
const steps = chain
  .split('&&')
  .map((s) => s.trim().replace(/^npm run (-s )?/, ''))
  .filter(Boolean);
if (steps.length < 10) {
  console.error(
    `check register: read only ${steps.length} step(s) out of check:all - refusing to run a register that is mostly missing`,
  );
  process.exit(2);
}

const arg = (name, fallback = null) => {
  const i = process.argv.indexOf(name);
  return i === -1 ? fallback : process.argv[i + 1];
};
if (process.argv.includes('--list')) {
  steps.forEach((s, i) => console.log(`${String(i + 1).padStart(3)}  ${s}`));
  process.exit(0);
}

// A REGISTER THAT CANNOT SAY WHICH COMMIT IT RAN ON IS NOT A REGISTER. `unknown` was the fallback, and a
// progress file with no sha is a result nobody can check - so the shell-out has one NOT RUN branch, it names
// the tool, and it exits 78 rather than writing a file that reads like a verdict.
const sha = (() => {
  try {
    return execSync('git rev-parse --short HEAD', { cwd: WEB, encoding: 'utf8' }).trim();
  } catch (error) {
    console.error(
      `check register: NOT RUN - cannot read the commit from git (${String(error.message).split('\n')[0]}), and a progress file with no sha is a result nobody can check`,
    );
    process.exit(78);
  }
})();
// A GATE MAY NOT WRITE INTO THE CHECKOUT. This file used to default into apps/web, which left
// cached state in the tree between runs and between gates - measured 22 Dec 2026, and the reason
// the CI job now fails on a dirty tree. The default is the runner's temp directory, keyed by commit;
// --progress still overrides it for a lane that wants the file somewhere it can read.
const progressDir = join(tmpdir(), 'pharmaos-register');
mkdirSync(progressDir, { recursive: true });
const progressPath = resolve(arg('--progress', join(progressDir, `progress-${sha}.json`)));
const from = arg('--from');
const start = from ? Math.max(0, steps.indexOf(from)) : 0;
if (from && start === 0 && steps[0] !== from) {
  console.error(`check register: --from "${from}" is not a step in check:all`);
  process.exit(2);
}

const progress = existsSync(progressPath)
  ? JSON.parse(readFileSync(progressPath, 'utf8'))
  : { commit: sha, started_at: new Date().toISOString(), steps: [], cut: null };
const record = (step, code, ms) => {
  progress.steps.push({ step, code, ms });
  writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
};

// A RUN THAT IS KILLED WRITES ITS OWN OBITUARY. SIGTERM/SIGINT arrive on the shell's timeout and on a
// sandbox restart; both land here before the process dies, so the file says where it stopped.
for (const signal of ['SIGTERM', 'SIGINT', 'SIGHUP']) {
  process.on(signal, () => {
    const done = new Set(progress.steps.map((s) => s.step));
    progress.cut = {
      after: progress.steps.at(-1)?.step ?? null,
      signal,
      at: new Date().toISOString(),
    };
    progress.not_run = steps.filter((s) => !done.has(s));
    writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
    console.error(
      `\nCUT  the register stopped after "${progress.cut.after}" on ${signal} - ${progress.not_run.length} step(s) never ran: ${progress.not_run.join(', ') || '(none)'}`,
    );
    process.exit(3);
  });
}

for (let i = start; i < steps.length; i += 1) {
  const step = steps[i];
  const t0 = Date.now();
  // `npm` MISSING IS NOT A FAILING STEP. spawnSync returns an error rather than a status, and reading that as
  // status 1 would report the first step as red and stop - the wrong diagnosis for a machine without npm.
  const run = spawnSync('npm', ['run', '-s', step], { cwd: WEB, stdio: 'inherit' });
  if (run.error) {
    console.error(
      `\nNOT RUN  cannot run "npm run -s ${step}" (${String(run.error.message).split('\n')[0]}) - the register did not measure it`,
    );
    process.exit(78);
  }
  const ms = Date.now() - t0;
  const code = run.status ?? 1;
  record(step, code, ms);
  if (code !== 0) {
    const notRun = steps.slice(i + 1);
    console.log(
      `\nSTOPPED  "${step}" exited ${code} after ${ms}ms - ${notRun.length} step(s) did not run: ${notRun.join(', ') || '(none)'}`,
    );
    process.exit(code);
  }
}

const green = progress.steps.filter((s) => s.code === 0).length;
console.log(
  `\nPASS  ${progress.steps.length} step(s) ran, ${green} green, nothing left - the register is complete on ${sha}. Progress: ${progressPath}`,
);
