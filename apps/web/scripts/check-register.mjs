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
import { readFileSync, writeFileSync, existsSync, mkdirSync, appendFileSync } from 'node:fs';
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
// A STEP NAME IS A SCRIPT NAME, AND `npm test` IS NOT ONE. The strip below used to match `npm run -s x`
// only, so the piece `npm test` in check:all survived as the step "npm test" and the runner asked npm
// for a script of that literal name - `npm run -s "npm test"`. npm answers a missing script with exit 1
// and, under -s, NOT ONE BYTE of output, so on the aggregate job the row read
//   FAIL  "npm test" exited 1 after 72ms WITHOUT A REASON - it printed no FAIL line
// while the thing it was supposed to run, the vitest suite, was never invoked on any machine: 1811
// tests in 186 files that the register counted as a step and never measured. 72ms is npm failing to
// find a script, not a suite failing. So the prefix strip covers both spellings of the same command,
// and the resolved names are checked against package.json before anything runs (below).
const stepName = (piece) => {
  const t = piece.trim();
  const m = /^npm\s+(?:run\s+(?:-s\s+)?)?(\S.*)$/.exec(t);
  return m ? m[1].trim() : t;
};
const steps = chain.split('&&').map(stepName).filter(Boolean);
if (steps.length < 10) {
  console.error(
    `check register: read only ${steps.length} step(s) out of check:all - refusing to run a register that is mostly missing`,
  );
  process.exit(2);
}
// A STEP WHOSE SCRIPT DOES NOT EXIST DID NOT RUN, AND SAYING SO IS NOT A RED. npm exits 1 with no
// output for a name it cannot find, which the register used to report as a failing gate - a check that
// does not exist counted as a defect in the product, and the real suite silently absent from the
// population. Named here, before the loop, with the file it looked in and the count it checked.
// AN INSTRUMENT THAT CAN SAY WHAT IT WILL RUN. `--list` prints the parsed steps and whether each names
// a script, so the population can be read before a 40-minute run rather than inferred from the tail of
// one - and so a name mangled by the chain parse is visible as a name rather than as a silent red.
if (process.argv.includes('--list')) {
  console.log(`check register: ${steps.length} step(s) read from check:all`);
  steps.forEach((s, i) =>
    console.log(`${String(i + 1).padStart(2)}. ${s}${s in (pkg.scripts ?? {}) ? '' : '   <-- NO SUCH SCRIPT'}`),
  );
  process.exit(0);
}
const AGGREGATE_NAMES = new Set(['check:register', 'check:all']);
const absent = steps.filter((s) => !AGGREGATE_NAMES.has(s) && !(s in (pkg.scripts ?? {})));
if (absent.length > 0) {
  console.error(
    `check register: NOT RUN - ${absent.length} of ${steps.length} step(s) name no script in ` +
      `${join(WEB, 'package.json')}: ${absent.join(', ')}. A step npm cannot find exits 1 and prints ` +
      'nothing, which reads as a red gate; the register did not measure these, so it makes no verdict on the tree.',
  );
  process.exit(78);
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
// A STEP THAT IS THIS RUNNER IS NOT A STEP. check:all contains `npm run check:register`, and this
// file runs every step of check:all in order - so at that step it spawned itself, the child started
// the chain again at step 1, and the run recursed until something killed it. Measured 24 Dec 2026 on
// the aggregate job (51443563119): steps 1-23 green in 68 seconds, then 88 minutes of silence, then
// the job's 90-minute ceiling. The process tree 75 seconds into a local run showed three nested
// `node scripts/check-register.mjs`. ci.yml's JS loop already excludes the aggregates for this reason
// and says so; this runner did not.
const AGGREGATES = AGGREGATE_NAMES;
const from = arg('--from');
const start = from ? Math.max(0, steps.indexOf(from)) : 0;
if (from && start === 0 && steps[0] !== from) {
  console.error(`check register: --from "${from}" is not a step in check:all`);
  process.exit(2);
}

const progress = existsSync(progressPath)
  ? JSON.parse(readFileSync(progressPath, 'utf8'))
  : { commit: sha, started_at: new Date().toISOString(), steps: [], cut: null };
const record = (step, code, ms, firstLine = '') => {
  progress.steps.push({ step, code, ms, first_line: firstLine });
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
    progress.not_run = steps.filter((s) => !done.has(s) && !AGGREGATES.has(s));
    writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
    console.error(
      `\nCUT  the register stopped after "${progress.cut.after}" on ${signal} - ${progress.not_run.length} step(s) never ran: ${progress.not_run.join(', ') || '(none)'}`,
    );
    process.exit(3);
  });
}

for (let i = start; i < steps.length; i += 1) {
  const step = steps[i];
  if (AGGREGATES.has(step)) {
    // Said out loud rather than silently dropped: a step that did not run and was not named is the
    // population defect this whole register exists to catch.
    console.log(
      `  SKIP  ${step} - it is the register itself, not a gate: running it here runs this run again`,
    );
    progress.excluded = [...(progress.excluded ?? []), step];
    writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
    continue;
  }
  const t0 = Date.now();
  // `npm` MISSING IS NOT A FAILING STEP. spawnSync returns an error rather than a status, and reading that as
  // status 1 would report the first step as red and stop - the wrong diagnosis for a machine without npm.
  // A STEP'S OUTPUT IS CAPTURED AS WELL AS SHOWN. `stdio: 'inherit'` handed the child the terminal, so this
  // runner could not read a word the gate said - and on 22 Dec that is exactly what happened: check:register
  // exited 1 at 3a954335 after a duration swinging between 23 seconds and 13 minutes, having printed nothing
  // but PASS lines, and the register's only verdict was "STOPPED ... exited 1". The output is printed here
  // immediately after the step, in order, so the log still carries everything the gate wrote.
  // EVERY GATE HAS A CEILING, AND A GATE THAT HITS IT IS A NAMED ROW RATHER THAN A JOB THAT NEVER ENDED.
  // Without this the only ceiling was the workflow's, so one hung gate killed the whole run and the reader
  // learned nothing except that the job did not finish - the same failure as a suite that hangs 155 minutes
  // past its norm. The ceiling is per gate, generous enough for the slowest rendered sweep (measured 219s,
  // 179s and 222s on the runner) and small enough that a hang is reported while the register still has time
  // to run the rest: 900s, or GATE_TIMEOUT_SECONDS when a lane needs a different one.
  const gateTimeoutMs = Number(process.env.GATE_TIMEOUT_SECONDS ?? 900) * 1000;
  const run = spawnSync('npm', ['run', '-s', step], {
    cwd: WEB,
    stdio: ['ignore', 'pipe', 'pipe'],
    encoding: 'utf8',
    timeout: gateTimeoutMs,
    killSignal: 'SIGTERM',
  });
  // A CEILING IS NOT A MISSING TOOL. spawnSync reports its own timeout as an error with code ETIMEDOUT,
  // which the branch below used to read as "npm cannot run" and exit the whole register at 78 - so the
  // first gate to hang would have stopped the run instead of being named and stepped over. The two are
  // different facts: one says the machine has no npm, the other says this gate did not finish.
  const hitCeiling = run.error?.code === 'ETIMEDOUT';
  if (run.error && !hitCeiling) {
    console.error(
      `\nNOT RUN  cannot run "npm run -s ${step}" (${String(run.error.message).split('\n')[0]}) - the register did not measure it`,
    );
    process.exit(78);
  }
  const ms = Date.now() - t0;
  const said = `${run.stdout ?? ''}${run.stderr ?? ''}`;
  if (said) process.stdout.write(said.endsWith('\n') ? said : `${said}\n`);
  const timedOut = hitCeiling || (run.signal === 'SIGTERM' && ms >= gateTimeoutMs - 2000);
  if (timedOut) {
    console.error(
      `\nHUNG  "${step}" hit its ${Math.round(gateTimeoutMs / 1000)}s ceiling and was killed - the gate did not ` +
        'finish, so this row is a hang rather than a red. Every other gate still runs.',
    );
  }
  const code = timedOut ? 124 : (run.status ?? 1);
  record(
    step,
    code,
    ms,
    (said.split('\n').find((line) => line.trim().length > 0) ?? '').trim().slice(0, 200),
  );
  if (code !== 0) {
    // A HANG IS ALREADY REPORTED, and the branches below would report it a second time as "killed by
    // SIGTERM WITHOUT A REASON" - which reads as a gate that said nothing, when what happened is that it
    // never finished. One fact, one line.
    if (timedOut) continue;
    const notRun = steps.slice(i + 1);
    // A GATE THAT COULD NOT RUN HAS NOT SAID THE TREE IS RED. 2 is "could not run" and 78 is
    // "not measured" in this repository's vocabulary: both mean the gate produced no verdict about
    // the tree. Measured 24 Dec 2026 on the aggregate job 51462537422, this file printed
    //   FAIL  "check:weights" exited 2 after 96ms WITHOUT A REASON - it printed no FAIL line
    // directly above the line the gate itself had printed - "font-weights: REFUSING a verdict - no
    // bundle at /tmp/harness/dist/page.html" - so the summary contradicted the evidence under it.
    // They are their own outcome now: the reason is quoted, the step is counted as not measured, and
    // the register keeps going so the reader gets the whole list instead of the first refusal. The
    // run still cannot pass: it exits 78 at the end, because an abstention counted as a pass is the
    // defect this file exists for.
    if (code === 2 || code === 78) {
      const printed = said
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean);
      const reason =
        printed.find((line) => /(REFUSING|NOT RUN|not measured|could not)/i.test(line)) ??
        printed.at(-1) ??
        '(it printed nothing)';
      progress.not_measured = [
        ...(progress.not_measured ?? []),
        { step, code, reason: reason.slice(0, 300) },
      ];
      writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
      console.error(
        `\nNOT MEASURED  "${step}" exited ${code} after ${ms}ms - ${reason.slice(0, 300)}`,
      );
      continue;
    }
    // A GATE THAT GOES RED WITHOUT SAYING WHAT IT FOUND IS WORSE THAN A MISSING GATE, because it looks like a
    // measurement. Every step that exits non-zero is now asked for its verdict: a line beginning FAIL or ✖.
    // If there is none, the register says so itself, names the exit code or the signal that killed it, and
    // quotes the last line the gate managed to print - so the next reader starts where the gate stopped
    // rather than at the word "STOPPED".
    // \b AFTER A NON-WORD CHARACTER NEVER MATCHES: ✖ is not a word character, so the boundary
    // between it and the space after it is not a boundary, and a gate whose verdict line begins
    // with ✖ was read as having said nothing. Measured 24 Dec 2026 on the aggregate job: it printed
    //   FAIL "check:dialog-reach" exited 1 ... WITHOUT A REASON - it printed no FAIL line.
    // Last line it printed: ✖ 73 undeclared call site(s), baseline allows 69. 4 new
    // The verdict was in the line it quoted.
    const verdict = /(^|\n)\s*(FAIL|✖)(\s|:|$)/.test(said);
    if (!verdict) {
      const last = said.trimEnd().split('\n').filter(Boolean).at(-1) ?? '(it printed nothing)';
      const how = run.signal ? `was killed by ${run.signal}` : `exited ${code}`;
      console.error(
        `\nFAIL  "${step}" ${how} after ${ms}ms WITHOUT A REASON - it printed no FAIL line. ` +
          `Last line it printed: ${last.trim().slice(0, 300)}`,
      );
      // A SILENT NON-ZERO EXIT HAS TO SAY WHAT WAS ASKED. The script name was checked against
      // package.json before the loop, so a step that gets here exists - which means a failure with no
      // output is npm or the toolchain refusing, not the gate. Naming the exact command, its directory
      // and its exit code is the difference between a row someone can act on and a row people learn
      // to scroll past.
      console.error(
        `      what was run: npm run -s "${step}" in ${WEB} (exit ${code}${run.signal ? `, signal ${run.signal}` : ''}) - the script exists in package.json, so the refusal is npm or the toolchain, not the gate`,
      );
      console.error(
        `      carrying on: the register runs to the end and reports every red at once, because a register that stops at the first one never measures the other ${notRun.length}`,
      );
      continue;
    }
    console.error(
      `\nFAILED  "${step}" exited ${code} after ${ms}ms - carrying on: the register runs to the end and reports every red at once, because a register that stops at the first one never measures the other ${notRun.length}`,
    );
    continue;
  }
}

// ONE ROW PER GATE, IN THE JOB SUMMARY, BECAUSE THE CI UI SHOWS ONE STEP.
// check:register is a single process that spawns each of check:all's steps as a child, so GitHub renders
// one step whatever happens inside it: seven red gates look like one red step, and a reader cannot take
// them one at a time because they cannot see them one at a time. The summary is the cheapest place to put
// them where a person looks, and it is written from the same record the verdict comes from, so it cannot
// disagree with it.
const writeSummary = () => {
  const out = process.env.GITHUB_STEP_SUMMARY;
  if (!out) return;
  const lines = [];
  lines.push('### check:register — one row per gate');
  lines.push('');
  lines.push(`\`${sha}\` — ${progress.steps.length} ran of ${steps.length} declared, ` +
    `${progress.steps.filter((s) => s.code === 0).length} green, ` +
    `${progress.steps.filter((s) => s.code !== 0).length} not green`);
  lines.push('');
  lines.push('| # | gate | verdict | ms | first line of what it said |');
  lines.push('| - | ---- | ------- | -- | -------------------------- |');
  steps.forEach((name, i) => {
    const row = progress.steps.find((s) => s.step === name);
    const verdict =
      row === undefined
        ? 'did not run'
        : row.code === 0
          ? 'pass'
          : row.code === 124
            ? 'HUNG - hit its ceiling'
            : `exit ${row.code}`;
    const ms = row?.ms ?? '';
    const said = (row?.first_line ?? '').replace(/\|/g, '\\|').slice(0, 160);
    lines.push(`| ${i + 1} | ${name} | ${verdict} | ${ms} | ${said} |`);
  });
  try {
    appendFileSync(out, `${lines.join('\n')}\n`);
  } catch {
    // A summary that cannot be written must not change the verdict.
  }
};

writeSummary();

const green = progress.steps.filter((s) => s.code === 0).length;
const excluded = (progress.excluded ?? []).length;
const notMeasured = progress.not_measured ?? [];
// Derived from what actually ran rather than kept in a second list: a parallel array drifts from the
// record, and 2 and 78 are the not-measured codes that were already separated above.
const failed = progress.steps.filter((s) => s.code !== 0 && s.code !== 2 && s.code !== 78);
const declared = steps.length;
// THE REGISTER'S OWN DENOMINATOR, ON EVERY RUN. "63 declared, 63 ran, 5 failed" is a sentence a
// reader can check; "the register is complete" is one they cannot. Before this, a red step ended the
// run with STOPPED and the number of steps that never ran, which is honest about the gap but leaves
// the tree measured only as far as the first failure - on 24 Dec 2026 that was step 36 of 63, and
// the other 27 had never been asked anything on any run.
console.log(
  `\nREGISTER  ${declared} declared, ${progress.steps.length} ran, ${green} green, ${failed.length} failed, ${notMeasured.length} not measured, ${excluded} excluded as aggregates`,
);
if (failed.length > 0) {
  console.error(
    `\nFAIL  ${failed.length} step(s) red on ${sha}: ` +
      failed.map((s) => `${s.step} (exit ${s.code})`).join(', '),
  );
  console.error('      every step ran, so this is the whole list rather than the first one.');
  process.exit(1);
}
if (notMeasured.length > 0) {
  console.error(
    `\nNOT MEASURED  ${notMeasured.length} step(s) could not run here, so this register is not a pass: ` +
      notMeasured.map((s) => `${s.step} (exit ${s.code})`).join(', '),
  );
  console.error(
    `      every step that did run is above, with its own verdict. Progress: ${progressPath}`,
  );
  process.exit(78);
}
console.log(
  `\nPASS  ${progress.steps.length} step(s) ran, ${green} green, ${excluded} excluded as aggregates (${(progress.excluded ?? []).join(', ') || 'none'}), nothing left - the register is complete on ${sha}. Progress: ${progressPath}`,
);
