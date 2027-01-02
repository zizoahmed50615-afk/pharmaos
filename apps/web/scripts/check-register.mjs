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
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { execSync } from 'node:child_process';
import { readFileSync, writeFileSync, writeSync, existsSync, mkdirSync, unlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  ENV_FILE,
  GATE_ENV,
  envDeclaration,
  measurableHere,
  notMeasurableReason,
  rowVerdict,
} from '../../../tools/design-rules/register-rows.mjs';

// THE SLICE NAMES, declared here because --list reads them before the run path does.
const QUARTERS = ['a', 'b', 'c', 'd'];
const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = process.env.PHARMAOS_WEB_ROOT
  ? resolve(process.env.PHARMAOS_WEB_ROOT)
  : resolve(HERE, '..');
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
// A DECLARED LIST THE CALLER SUPPLIES, FOR THE SELF-TEST'S SYNTHETIC POPULATION ONLY (2 Jan 2027). The
// union proof is a rule about partitions; proving it must not depend on how many steps the chain happens to
// hold today, which is what made this self-test red three times. So the self-test builds a list it invented,
// slices it, and perturbs it - and this flag is how that list reaches the proof. It is refused unless
// --prove-union is also present, because a register RUN against a declared list that is not check:all would
// be a run over a population nobody can name.
const declaredIdx = process.argv.indexOf('--declared');
const declaredFile = declaredIdx === -1 ? null : process.argv[declaredIdx + 1];
if (declaredFile && !process.argv.includes('--prove-union')) {
  console.error(
    "check register: --declared is only honoured with --prove-union (the self-test's synthetic list); a run must measure check:all",
  );
  process.exit(2);
}
const steps = declaredFile
  ? JSON.parse(readFileSync(declaredFile, 'utf8'))
  : chain.split('&&').map(stepName).filter(Boolean);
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
  // --list HONOURS --half, so what a half covers can be read rather than inferred. Rows keep their declared
  // numbers, so half b prints 38 to 73 and not 1 to 36: a numbering that restarts makes two different rows
  // look like the same row in two lists.
  const halfAt = process.argv.indexOf('--half');
  const wantHalf = halfAt === -1 ? null : process.argv[halfAt + 1];
  if (wantHalf !== null && wantHalf !== 'a' && wantHalf !== 'b') {
    console.error(`check register: --half takes a or b, not "${wantHalf}"`);
    process.exit(2);
  }
  // --list HONOURS --quarter FOR THE SAME REASON: a quarter's rows are read, not inferred from the
  // tail of a run that may not finish.
  const quarterAtList = process.argv.indexOf('--quarter');
  const wantQuarter = quarterAtList === -1 ? null : process.argv[quarterAtList + 1];
  if (wantQuarter !== null && !QUARTERS.includes(wantQuarter)) {
    console.error(`check register: --quarter takes ${QUARTERS.join(', ')}, not "${wantQuarter}"`);
    process.exit(2);
  }
  const quarterSize = Math.ceil(steps.length / QUARTERS.length);
  const quarterIndex = wantQuarter === null ? -1 : QUARTERS.indexOf(wantQuarter);
  const cutAt = Math.ceil(steps.length / 2);
  const listFrom =
    quarterIndex === -1 ? (wantHalf === 'b' ? cutAt : 0) : quarterIndex * quarterSize;
  const listTo =
    quarterIndex === -1
      ? wantHalf === 'a'
        ? cutAt
        : steps.length
      : Math.min((quarterIndex + 1) * quarterSize, steps.length);
  console.log(
    quarterIndex !== -1
      ? `check register: quarter ${wantQuarter} of ${QUARTERS.length} - row(s) ${listFrom + 1}-${listTo} of ${steps.length} declared`
      : wantHalf
        ? `check register: half ${wantHalf} of 2 - row(s) ${listFrom + 1}-${listTo} of ${steps.length} declared`
        : `check register: ${steps.length} step(s) read from check:all`,
  );
  steps
    .slice(listFrom, listTo)
    .forEach((s, i) =>
      console.log(
        `${String(listFrom + i + 1).padStart(2)}. ${s}${s in (pkg.scripts ?? {}) ? '' : '   <-- NO SUCH SCRIPT'}`,
      ),
    );
  process.exit(0);
}
const AGGREGATE_NAMES = new Set(['check:register', 'check:all']);
// A DECLARED LIST THE SELF-TEST INVENTED NAMES NO SCRIPTS, BY CONSTRUCTION. The check below is about the
// chain this register is going to RUN, and a list handed in with --declared is not run at all - it exists so
// the union rule can be proved on a population that cannot drift when a step is added to check:all. The flag
// is already refused without --prove-union, so nothing can reach here with a fiction and then run it.
const absent = declaredFile
  ? []
  : steps.filter((s) => !AGGREGATE_NAMES.has(s) && !(s in (pkg.scripts ?? {})));
if (absent.length > 0) {
  console.error(
    `check register: NOT RUN - ${absent.length} of ${steps.length} step(s) name no script in ` +
      `${join(WEB, 'package.json')}: ${absent.join(', ')}. A step npm cannot find exits 1 and prints ` +
      'nothing, which reads as a red gate; the register did not measure these, so it makes no verdict on the tree.',
  );
  process.exit(78);
}

// A GATE THAT KNOWS ITS OWN POPULATION SAYS IT ONCE, IN THE RUN THAT ALREADY HAPPENED.
// check:populations used to RE-RUN every row that declares a population sentence - 21 rows, eight of them
// browser sweeps - right after this register had run 15 of the same rows. Measured 25 Dec 2026 on run
// 51688362856: the register reached its verdict in 17m02s and the workflow then spent 12+ minutes running
// the same sweeps a second time, printing nothing while it did (that gate prints its rows after its loop),
// which read as a hang and made the most expensive part of the workflow run twice. So the sentence is
// matched HERE, from output this run already captured, and written into the record; check:populations
// compares the declaration against the record instead of running the gates again.
// NOTHING IS SKIPPED. Six of the 21 declared rows are not steps of check:all at all, so no register run can
// answer for them; check:populations still runs those itself and names them. Inheriting silence for a row
// nothing ran would be a green about an empty population, which is the defect this file exists for.
// A PARSE THAT FAILS MUST NOT BREAK THE REGISTER: no map means no population fields, one line saying so,
// and check:populations then refuses the record rather than reading absence as a pass.
const POPULATION_MAP = (() => {
  try {
    const src = readFileSync(join(WEB, 'scripts/gate.mjs'), 'utf8');
    const block = src.match(/const POPULATION = \{([\s\S]*?)\n\};/);
    if (!block) return new Map();
    const map = new Map();
    for (const line of block[1].split('\n')) {
      const m = line.match(/^\s*'([^']+)':\s*\/(.+)\/,\s*$/);
      if (m) map.set(m[1], new RegExp(m[2]));
    }
    return map;
  } catch {
    return new Map();
  }
})();
if (POPULATION_MAP.size === 0) {
  console.log(
    '  NOTE  no population map could be read from scripts/gate.mjs - this run records no population sentences, and check:populations will refuse the record rather than read absence as a pass',
  );
}

const arg = (name, fallback = null) => {
  const i = process.argv.indexOf(name);
  return i === -1 ? fallback : process.argv[i + 1];
};
if (process.argv.includes('--list')) {
  // --list HONOURS --half, so what a half covers can be read rather than inferred. The rows keep their
  // declared numbers, so half b prints 38 to 73 and not 1 to 36: a numbering that restarts would make two
  // different rows look like the same row in two lists.
  const wantHalf = arg('--half', null);
  const cutAt = Math.ceil(steps.length / 2);
  const from = wantHalf === 'a' ? 0 : wantHalf === 'b' ? cutAt : 0;
  const to = wantHalf === 'a' ? cutAt : steps.length;
  if (wantHalf !== null && wantHalf !== 'a' && wantHalf !== 'b') {
    console.error(`check register: --half takes a or b, not "${wantHalf}"`);
    process.exit(2);
  }
  if (wantHalf) {
    console.log(
      `check register: half ${wantHalf} of 2 - row(s) ${from + 1}-${to} of ${steps.length} declared`,
    );
  }
  steps.slice(from, to).forEach((s, i) => console.log(`${String(from + i + 1).padStart(3)}  ${s}`));
  process.exit(0);
}

// THE SPLIT HAS TO PROVE ITS UNION. The register is now measured in halves on two jobs, and a half that
// quietly covered a row the other also covered - or that skipped one - would report "every step ran" over
// a set nobody ran. So the halves are a claim with a proof attached: this mode reads both records, refuses
// a row that appears twice, refuses a declared row that appears in neither, and refuses a row that is not
// in the declared list at all. `--merge-out` writes the one record check:populations reads, in declared
// order, so the population rows of both halves are read the way a single run's would be.
// ===========================================================================
// --verdict: THE SECOND QUESTION, AND THE ONE THE AGGREGATE'S NAME ASKS.
//
// The union proof answers "do the four quarter lists partition the declared list" - a question about
// NAMES. On run 52873697336 the union was clean and two of the four quarters had failed, so the job
// named "do the four quarters union to the declared list" concluded success over a red register.
// Membership is not a verdict, and this mode reads the verdicts.
//
//   node scripts/check-register.mjs --verdict <a.json> <b.json> <c.json> <d.json>
//   node scripts/check-register.mjs --verdict --self-test
//
// Exit: 0 every row is a pass, 1 at least one row is not, 78 nothing could be read. A 78 is not a
// pass and not a red: it is "this did not measure", the register's own word.
//
// ABSTENTION. Exit 69 is this tree's "not applicable", and some gates are right to use it:
// check:pack-verifier prints "NOT APPLICABLE  no pack found: ..." on every run with no pack. A
// verdict that called that red would be red on every run and read by nobody - the failure mode this
// file exists to remove. So a 69 row is a declared abstention only when its own first line says NOT
// APPLICABLE; a 69 that says nothing is a gate that abstained without declaring it, and a silent
// abstention is a non-verdict like any other.
// THE ABSTENTION BUDGET. A declared NOT APPLICABLE row is the one non-PASS state this verdict does not
// call red, which makes it the one state a whole register could hide in: set all 91 rows to 69 with a
// first line beginning "NOT APPLICABLE" and the verdict used to print "0 not PASS, 91 declared not
// applicable" and exit 0 - a run in which nothing was measured, exactly as green as a run where
// everything passed. So abstentions are bounded, the bound is declared here, and it is printed with every
// verdict. Three, because today's only legitimate abstention is check:pack-verifier's single row on a run
// with no pack, and three leaves room for two more before somebody has to think about it.
const ABSTENTION_BUDGET = 3;

// rowVerdict lives in tools/design-rules/register-rows.mjs, imported above, because the publisher
// needs the same answer and had its own copy. See that file's header for what the two copies did.

function readVerdictRecords(paths, labels) {
  const out = [];
  for (let i = 0; i < paths.length; i += 1) {
    const at = paths[i];
    if (!existsSync(at)) {
      return {
        code: 78,
        lines: [
          `check register: NOT MEASURED - no record at ${at} for ${labels[i]}. A slice that wrote nothing has no verdict, and an absent record is not a pass`,
        ],
      };
    }
    let rec;
    try {
      rec = JSON.parse(readFileSync(at, 'utf8'));
    } catch (error) {
      return {
        code: 78,
        lines: [
          `check register: NOT MEASURED - the record at ${at} (${labels[i]}) does not parse: ${error.message}`,
        ],
      };
    }
    out.push({ label: labels[i], rec });
  }
  return { code: 0, records: out };
}

// MOVED ABOVE THE VERDICT ON 31 DEC 2026: the aggregate now consults the declaration when it buckets a
// row, so the declaration has to be initialised before the verdict runs rather than below it.
// THE DECLARATION AND THE ROW CLASSIFICATION COME FROM ONE MODULE, imported at the top of this file:
// tools/design-rules/register-rows.mjs. This file used to carry its own copy of both, and the publisher
// carried another - which is how a run exited 0 and published a record saying two rows did not pass.
if (envDeclaration.nowhere.length > 0) {
  console.error(
    `\nREFUSING: ${envDeclaration.nowhere.length} row(s) declare they can be measured in NO environment: ` +
      `${envDeclaration.nowhere.join(', ')}. A row measurable nowhere is a row nobody will ever measure, and a ` +
      'register that passes over one is exclusion with extra steps. Name at least one environment, or remove the row.',
  );
  process.exit(1);
}
if (envDeclaration.unknown.length > 0) {
  console.error(
    `\nREFUSING: ${ENV_FILE} names environment(s) this file does not know: ${[...new Set(envDeclaration.unknown)].join(', ')}. ` +
      `Known: ${envDeclaration.known.join(', ')}. A declaration naming an environment nobody runs is a row measured nowhere wearing a name.`,
  );
  process.exit(1);
}

function judgeVerdictRecords(records) {
  const reds = [];
  const abstained = [];
  const unmeasured = [];
  const notMeasurableHere = [];
  let rows = 0;
  for (const { label, rec } of records) {
    for (const row of rec.steps || []) {
      rows += 1;
      const verdict = rowVerdict(row);
      if (verdict.label === 'PASS') continue;
      const said = String(row.first_line ?? '')
        .trim()
        .replace(/\s+/g, ' ')
        .slice(0, 110);
      const line = `${verdict.label.padEnd(22)} ${label.padEnd(9)} ${String(row.step).padEnd(30)} ${said}`;
      // A ROW THAT COULD NOT BE MEASURED IS NOT A ROW THAT FAILED (31 Dec 2026). Both were collected as
      // "red" here, so a browser-less runner produced "1 row(s) in the merged record are not a pass ... a
      // green here would be a green over 1 red row(s)" - the collapse this file's own comment warns
      // against one function up. They are different answers and they now leave by different exits: 78 for
      // "this did not measure", 1 for "this measured a failure".
      // A ROW THE DECLARATION SAYS THIS ENVIRONMENT CANNOT MEASURE IS NOT A ROW THAT COULD NOT BE MEASURED
      // HERE (31 Dec 2026). check:app-serves is declared measurable_in ["local"]; on run 52931165302 its
      // quarter recorded it correctly as "1 not measurable in ci" and this aggregate read the merged
      // record's code 78, called it "could not be measured", and exited 78 over it - so the register
      // collapsed "I measured this and it was fine" and "this environment cannot measure it" into the same
      // bucket, which is the same collapse as a 78 read as red, one level up. The declaration is consulted
      // here for the same reason the quarter consults it: a declared row is not a defect and not a hole.
      // ONLY A ROW THAT PRODUCED NO VERDICT IS EXCUSED BY THE DECLARATION. A row that FAILED (exit 1) is a
      // finding about the tree whatever environment it is in: the declaration says this environment cannot
      // MEASURE the row, not that a failure here does not count.
      const noVerdict = verdict.label === 'NOT MEASURED' || verdict.label.startsWith('ABSTAINED');
      if (noVerdict && !measurableHere(row.step)) {
        notMeasurableHere.push(
          `NOT MEASURABLE HERE     ${label.padEnd(9)} ${String(row.step).padEnd(30)} ${notMeasurableReason(row.step).slice(0, 110)}`,
        );
        continue;
      }
      if (verdict.label === 'NOT MEASURED') unmeasured.push(line);
      else if (verdict.red) reds.push(line);
      else abstained.push(line);
    }
  }
  return { rows, reds, abstained, unmeasured, notMeasurableHere };
}

// THE REFUSALS LIVE IN ONE PLACE, AND THEY ARE NOT BESIDE THE PASS. Two reasons, and the second is not
// style: the register's own audit (tools/design-rules/check-gate-manifest.mjs, "a gate prints a verdict it
// did not reach and then exits 0") reads fourteen lines back from every `process.exit(0)` and fails when it
// finds a NOT MEASURED or NO VERDICT sentence there. Inline, the abstention refusal sat fifteen lines above
// the final exit 0 and the audit was right to stop on it: the scanner cannot see that the sentence is
// inside a branch that has already left. Moving the refusals into a function makes the code say what the
// audit has to assume - the sentence and the exit that goes with it are one thing, in one place - and it is
// the same finding the register exists to make one level up: a sentence and an exit code that disagree are
// a defect whether a machine or a person reads them.
function refuseVerdictUnlessEveryRowPassed(judged) {
  // AN ABSTENTION BUDGET IS PART OF THE REFUSAL, not a note beside it: a run that abstained on more rows
  // than the budget measured less than the register claims to measure, and "not measured" is the honest
  // word for it - not a red (nothing failed) and not a pass (nothing passed).
  if (judged.abstained.length > ABSTENTION_BUDGET) {
    console.error(
      `\nNOT MEASURED: ${judged.abstained.length} abstentions exceeds the declared budget of ${ABSTENTION_BUDGET}. A register where most rows abstain has measured almost nothing, and calling that a pass is how a green stops meaning anything.`,
    );
    process.exit(78);
  }
  // A REGISTER WITH AN UNMEASURED ROW IS NOT A FAILED REGISTER, and it must not be worded as one. This
  // is checked BEFORE the reds: a run where the browser was missing and a run where a gate failed are
  // two different facts about two different things, and the exit code is the only thing a reader (or a
  // script) reads first.
  if (judged.unmeasured.length > 0) {
    console.error(
      `\nNOT MEASURED: ${judged.unmeasured.length} row(s) in the merged record could not be measured here. That is not a failure and it is not a pass: this register has not been measured on this tree, and calling it red would name a defect nobody found. The rows and their own first lines are above.`,
    );
    process.exit(78);
  }
  if (judged.reds.length > 0) {
    console.error(
      `\nREFUSING the aggregate: ${judged.reds.length} row(s) in the merged record are not a pass. The union proof beside this one says the four lists are a partition; it does not say the register passed, and a green here would be a green over ${judged.reds.length} red row(s).`,
    );
    process.exit(1);
  }
}

// THE PLANT, AND IT HAS TO BE BIDIRECTIONAL. A one-direction plant - "the red fixture must fail" -
// passes a script that always exits 1, and an instrument that always says the same thing measures
// nothing. So: the red fixture must exit 1 naming exactly its four non-PASS rows, the all-pass fixture
// must exit 0, and the same fixture run against a COPY OF THIS SCRIPT WITH THE REFUSAL REMOVED must
// exit 0 - which is what proves the plant bites the guard rather than the fixture.
function proveVerdictArm() {
  // THE FIXTURE IS BUILT FROM check:all, NOT KEPT BESIDE IT (2 Jan 2027).
  //
  // This self-test used to read four hand-kept quarter records out of scripts/__fixtures__/register. Three
  // times a step was added to check:all and the fixture was not, and the self-test failed for a reason that
  // had nothing to do with the rule it proves: check:probe-files on 1 Jan (fixed by counting the rows
  // instead of typing the count), check:data-packaging on 2 Jan (fixed by adding the row - the same defect
  // one turn of the wheel later). A stored copy of a population that nothing keeps true is the defect this
  // file exists to name, so the copy is gone: the records are generated here, from the chain, every run.
  //
  // The names have to be REAL. The verdict classifies a row partly by whether its gate is declared
  // measurable in this environment, and that declaration is keyed by step name - a made-up name is "not
  // measurable here", and every arm below would then be testing the declaration instead of the rule. The
  // union RULE needs no real names, and it is proved separately, on a list this test invents, below.
  const generateFixtures = () => {
    const dir = join(tmpdir(), `register-fixture-${process.pid}`);
    const required = steps.filter((step) => !AGGREGATE_NAMES.has(step));
    const perQuarter = Math.ceil(required.length / QUARTERS.length);
    const slices = QUARTERS.map((_, i) => required.slice(i * perQuarter, (i + 1) * perQuarter));
    const row = (step, extra = {}) => ({
      step,
      run: 'fixture',
      code: 0,
      ms: 1,
      first_line: 'PASS  ok',
      declares_population: false,
      population: null,
      tail: 'PASS  ok',
      crashed: false,
      ...extra,
    });
    const record = (rows) => ({
      commit: 'fixture',
      started_at: 'fixture',
      finished_at: 'fixture',
      declared: steps.length,
      bounded: true,
      records_populations: false,
      steps: rows,
      not_applicable: [],
      excluded: steps.filter((step) => AGGREGATE_NAMES.has(step)),
    });
    // FOUR NON-PASS ROWS AND ONE DECLARED ABSTENTION, all on gates this environment can measure: a row at 78
    // or 69 on a gate declared unmeasurable here is counted NOT MEASURABLE HERE, and the red arm would then
    // be proving the declaration rather than the refusal.
    const measurable = required.filter((step) => measurableHere(step));
    if (measurable.length < 5) {
      console.error(
        `check register: the self-test needs five gates this environment can measure and the declaration names ${measurable.length}, so the red fixture cannot be built honestly`,
      );
      process.exit(1);
    }
    const [failStep, notRunStep, hungStep, silentStep, abstainStep] = measurable;
    const redCodes = new Map([
      [failStep, { code: 1, first_line: 'FAIL  the gate said no' }],
      [notRunStep, { code: null, first_line: '' }],
      [hungStep, { code: 124, first_line: 'HUNG  900s ceiling' }],
      [silentStep, { code: 69, first_line: 'nothing to do' }],
      [abstainStep, { code: 69, first_line: 'NOT APPLICABLE  no pack found' }],
    ]);
    mkdirSync(join(dir, 'pass'), { recursive: true });
    mkdirSync(join(dir, 'red'), { recursive: true });
    const passPaths = [];
    const redPaths = [];
    for (const [i, q] of QUARTERS.entries()) {
      const passPath = join(dir, 'pass', `register-${q}.json`);
      writeFileSync(passPath, JSON.stringify(record(slices[i].map((step) => row(step)))));
      passPaths.push(passPath);
      const redPath = join(dir, 'red', `register-${q}.json`);
      writeFileSync(
        redPath,
        JSON.stringify(record(slices[i].map((step) => row(step, redCodes.get(step) ?? {})))),
      );
      redPaths.push(redPath);
    }
    return { dir, pass: passPaths, red: redPaths };
  };
  const generated = generateFixtures();
  const dir = generated.dir;
  const red = generated.red;
  const pass = generated.pass;
  // THE ROW COUNT IS COUNTED FROM THE FIXTURES, NOT TYPED. It was typed as 91 in three assertions, and on
  // 1 Jan 2027 that made this self-test red on every run: c12ed97 put check:probe-files at the head of
  // check:all, the fixture kept 91 rows, and the union proof refused with "IN NEITHER: check:probe-files".
  // A typed count turns "a gate was added" into "the plant is broken", which is the one failure a plant
  // must never report as its own.
  const fixtureRows = QUARTERS.reduce(
    (n, q) =>
      n + JSON.parse(readFileSync(join(dir, 'pass', `register-${q}.json`), 'utf8')).steps.length,
    0,
  );
  const run = (args, env, scriptPath = process.argv[1]) => {
    const r = spawnSync(process.execPath, [scriptPath, ...args], {
      encoding: 'utf8',
      env: { ...process.env, ...(env || {}) },
    });
    return { code: r.status, out: `${r.stdout ?? ''}${r.stderr ?? ''}` };
  };
  let bad = 0;
  // THE TALLY IS COUNTED, NOT TYPED. This printed a literal "13/13" while the function ran a different
  // number of checks - so the self-test's own summary was the one number in the file that nobody had
  // measured, in the file whose whole subject is numbers that were not measured. Found 31 Dec 2026 when
  // four checks were added here and the summary still said 13.
  let total = 0;
  const check = (name, ok, detail) => {
    total += 1;
    if (ok) return;
    bad += 1;
    console.error(`  verdict self-test FAIL: ${name}${detail ? ` - ${detail}` : ''}`);
  };

  // THE MEASURED COLUMN'S OWN READING, both words it has ever been printed with, and silence.
  const mRuns = measuredOf(
    '28 page-state-width rows: 28 measured and 0 measured nothing; 1637 runs checked, 0 findings',
  );
  const mLines = measuredOf(
    '28 page-state-width rows: 28 measured and 0 measured nothing; 1637 lines checked, 0 findings',
  );
  const mFiles = measuredOf('Migration guard OK - checked 263 forward SQL file(s)');
  const mSilent = measuredOf('ok');
  check('measured reads "N runs checked"', mRuns && mRuns.value === 1637, JSON.stringify(mRuns));
  check(
    'measured reads "N lines checked"',
    mLines && mLines.value === 1637,
    JSON.stringify(mLines),
  );
  check('measured reads a file count', mFiles && mFiles.value === 263, JSON.stringify(mFiles));
  check(
    'a row that printed no number stores null, not zero',
    mSilent === null,
    JSON.stringify(mSilent),
  );

  // P5, the plant's own failure mode: no fixture is not a pass.
  const missing = run(['--verdict', join(dir, 'red', 'register-no-such-quarter.json')]);
  check('a missing record exits 78, not 0', missing.code === 78, `exit ${missing.code}`);

  // P1, and it is the check that keeps the fixture honest: the four fixture records must UNION to the
  // declared list, by the same proof the aggregate runs. A fixture the register could never have produced
  // would make the plant a test of a record rather than of the rule - and it would drift silently the first
  // time a gate is added to check:all, which is exactly how a plant stops meaning anything.
  const merged = join(tmpdir(), `register-fixture-merge-${process.pid}.json`);
  const union = run(['--prove-union', ...pass, '--merge-out', merged]);
  check('the fixture unions to the declared list', union.code === 0, `exit ${union.code}`);
  // THE FIXTURE MUST BE THE WHOLE REQUIRED POPULATION, or the union proof below would pass over a subset -
  // which is the failure mode this file was written about, one layer in.
  check(
    'the generated fixture covers every required step of check:all',
    fixtureRows === steps.filter((step) => !AGGREGATE_NAMES.has(step)).length,
    `${fixtureRows} row(s) against ${steps.filter((step) => !AGGREGATE_NAMES.has(step)).length} required`,
  );

  // THE UNION RULE ON A POPULATION THIS TEST INVENTED (2 Jan 2027). This is the arm that cannot be broken by
  // the chain growing: the list is made up here, sliced here and perturbed here, so a step added to
  // check:all cannot touch it. Four disjoint slices covering it must pass; a row left out of every slice, a
  // row in two slices, and a row that is not declared at all must each be refused, by name.
  const synthetic = Array.from(
    { length: 12 },
    (_, i) => `check:synthetic-${String(i + 1).padStart(2, '0')}`,
  );
  const syntheticDir = join(tmpdir(), `register-synthetic-${process.pid}`);
  mkdirSync(syntheticDir, { recursive: true });
  const syntheticDeclared = join(syntheticDir, 'declared.json');
  writeFileSync(syntheticDeclared, JSON.stringify([...synthetic, 'check:register']));
  const quartersOf = (list) => {
    const size = Math.ceil(list.length / QUARTERS.length);
    return QUARTERS.map((_, i) => list.slice(i * size, (i + 1) * size));
  };
  const writeSynthetic = (name, slices) => {
    const d = join(syntheticDir, name);
    mkdirSync(d, { recursive: true });
    return slices.map((names, i) => {
      const path = join(d, `register-${QUARTERS[i]}.json`);
      writeFileSync(path, JSON.stringify({ steps: names.map((step) => ({ step, code: 0 })) }));
      return path;
    });
  };
  const proveSynthetic = (name, slices) =>
    run(['--prove-union', ...writeSynthetic(name, slices), '--declared', syntheticDeclared]);

  const cleanSynthetic = proveSynthetic('clean', quartersOf(synthetic));
  check(
    'a synthetic list sliced four ways unions to itself, with the aggregate excluded',
    cleanSynthetic.code === 0 && /13 declared, 1 excluded as aggregates/.test(cleanSynthetic.out),
    `exit ${cleanSynthetic.code}: ${cleanSynthetic.out.trim().split('\n').at(-1)}`,
  );
  const inNeither = proveSynthetic(
    'in-neither',
    quartersOf(synthetic).map((slice, i) => (i === 0 ? slice.slice(1) : slice)),
  );
  check(
    'a synthetic row in no slice is refused by name',
    inNeither.code === 1 && /IN NEITHER: check:synthetic-01/.test(inNeither.out),
    `exit ${inNeither.code}`,
  );
  const doubled = quartersOf(synthetic);
  doubled[1] = [...doubled[1], synthetic[0]];
  const inBoth = proveSynthetic('in-both', doubled);
  check(
    'a synthetic row in two slices is refused by name',
    inBoth.code === 1 && /IN BOTH: check:synthetic-01/.test(inBoth.out),
    `exit ${inBoth.code}`,
  );
  const extraRow = quartersOf(synthetic);
  extraRow[3] = [...extraRow[3], 'check:synthetic-99'];
  const undeclaredRow = proveSynthetic('not-declared', extraRow);
  check(
    'a synthetic row that is not declared at all is refused by name',
    undeclaredRow.code === 1 && /NOT DECLARED: check:synthetic-99/.test(undeclaredRow.out),
    `exit ${undeclaredRow.code}`,
  );

  try {
    unlinkSync(merged);
  } catch {
    // A leftover merge in the temp directory changes no verdict.
  }

  // P2, red direction: exactly four named rows, and the declared abstention is not one of them.
  const redRun = run(['--verdict', ...red]);
  check('the red fixture exits 1', redRun.code === 1, `exit ${redRun.code}`);
  check(
    'it names exactly four non-PASS rows and one declared abstention',
    new RegExp(
      `${fixtureRows} row\\(s\\) from 4 record\\(s\\) - 4 not PASS, 0 could not be measured, 1 declared not applicable`,
    ).test(redRun.out),
    redRun.out.trim().split('\n').slice(-2).join(' | '),
  );
  for (const label of ['FAIL', 'NOT RUN', 'HUNG', 'ABSTAINED, undeclared']) {
    check(`it names the ${label} row`, redRun.out.includes(label));
  }
  check(
    'it does not call a declared NOT APPLICABLE row red',
    redRun.out.split('\n').filter((l) => l.startsWith('ABSTAINED, undeclared')).length === 1,
  );

  // P2, green direction.
  const passRun = run(['--verdict', ...pass]);
  check('the all-pass fixture exits 0', passRun.code === 0, `exit ${passRun.code}`);
  check(
    'it names zero red rows and zero abstentions',
    new RegExp(
      `${fixtureRows} row\\(s\\) from 4 record\\(s\\) - 0 not PASS, 0 could not be measured, 0 declared not applicable`,
    ).test(passRun.out),
    passRun.out.trim().split('\n').slice(-2).join(' | '),
  );

  // THE CASES NEITHER OF US TRIED: a register where everything abstains, a register one row over the
  // budget, and a register with nothing in it. Each is written from the all-pass fixture into its own temp
  // directory, so the case under test is a real partition of the declared list rather than a hand-made file.
  const fixtureDir = dir;
  const writeVariant = (name, mutate) => {
    const dir = join(tmpdir(), `register-${name}-${process.pid}`);
    mkdirSync(dir, { recursive: true });
    return QUARTERS.map((q) => {
      const rec = JSON.parse(readFileSync(join(fixtureDir, 'pass', `register-${q}.json`), 'utf8'));
      rec.steps = mutate(rec.steps);
      const out = join(dir, `register-${q}.json`);
      writeFileSync(out, JSON.stringify(rec));
      return out;
    });
  };
  const abstain = (steps) =>
    steps.map((row) => ({ ...row, code: 69, first_line: 'NOT APPLICABLE  no pack found' }));

  const allAbstain = run(['--verdict', ...writeVariant('all-abstain', abstain)]);
  // THE COUNT IS NOW COMPUTED, NOT 91, AND THAT IS THE POINT OF THE RULE ADDED ABOVE: a row whose gate is
  // DECLARED not measurable in this environment is counted there and not as an abstention, so a fixture
  // that abstains on every row produces 91 minus the declared rows. Asserting "91" would have made this
  // self-test fail the moment a declaration was added - and, worse, would have made the declared rows look
  // like abstentions again.
  const abstainMatch = allAbstain.out.match(
    /NOT MEASURED: (\d+) abstentions exceeds the declared budget of 3/,
  );
  const declaredCount = Object.keys(envDeclaration.gates).length;
  check(
    'a register where every row abstains is NOT MEASURED, not a pass',
    allAbstain.code === 78 && Boolean(abstainMatch),
    `exit ${allAbstain.code}`,
  );
  check(
    'and the rows declared not measurable here are not counted as abstentions',
    Boolean(abstainMatch) && Number(abstainMatch[1]) === fixtureRows - declaredCount,
    `abstentions ${abstainMatch?.[1]} vs ${fixtureRows} - ${declaredCount} declared`,
  );

  let seen = 0;
  const justOverBudget = run([
    '--verdict',
    // THE ABSTAINING ROWS MUST BE ROWS THIS ENVIRONMENT CAN MEASURE, or the declaration legitimately
    // takes them out of the abstention count and the budget is never reached - which is a fixture that
    // stopped testing the budget without saying so. Measured 31 Dec 2026: with the first four rows
    // abstaining, one of them declared, this fixture produced 3 abstentions and exit 0.
    ...writeVariant('over-budget', (steps) =>
      steps.map((row) => {
        const measurable = measurableHere(row.step);
        return measurable && seen++ < ABSTENTION_BUDGET + 1
          ? { ...row, code: 69, first_line: 'NOT APPLICABLE  no pack found' }
          : row;
      }),
    ),
  ]);
  check(
    `a register one row over the budget of ${ABSTENTION_BUDGET} is NOT MEASURED`,
    justOverBudget.code === 78 &&
      /NOT MEASURED: 4 abstentions exceeds the declared budget of 3/.test(justOverBudget.out),
    `exit ${justOverBudget.code}`,
  );

  // A ROW THAT COULD NOT BE MEASURED, BOTH DIRECTIONS (31 Dec 2026). This is the case the verifier found
  // in the shipped code: one row at 78 made the aggregate exit 1 with a sentence calling it a red row,
  // which is the collapse the file's own comment warns against. The two directions are asserted together
  // because a change that made everything 78 would pass the first one alone.
  const oneUnmeasured = run([
    '--verdict',
    ...writeVariant('one-unmeasured', (steps) =>
      steps.map((row, i) =>
        i === 0 ? { ...row, code: 78, first_line: 'NOT MEASURED  no browser' } : row,
      ),
    ),
  ]);
  check(
    'a row at 78 makes the aggregate NOT MEASURED (78), not a red',
    oneUnmeasured.code === 78 &&
      /NOT MEASURED: \d+ row\(s\) in the merged record could not be measured/.test(
        oneUnmeasured.out,
      ),
    `exit ${oneUnmeasured.code}`,
  );
  check(
    'and its sentence does not call the row a red',
    !/not a pass .*red row/.test(
      oneUnmeasured.out
        .split('\n')
        .filter((l) => l.startsWith('NOT MEASURED'))
        .join(' '),
    ),
    oneUnmeasured.out
      .split('\n')
      .filter((l) => l.startsWith('NOT MEASURED'))
      .join(' | '),
  );
  // THE CASE THAT BLOCKED A COMPLETED VERDICT ON 31 DEC 2026, both directions. check:app-serves is declared
  // measurable_in ["local"]; on run 52931165302 its quarter recorded "1 not measurable in ci" and the
  // aggregate re-read the merged record's code 78 as "could not be measured" and exited 78 over it. The
  // proof is the verdict LINE moving, not the exit code alone: a row at 78 on a declared gate must leave
  // "0 could not be measured" and be counted where its declaration says it belongs.
  const declaredAt78 = run([
    '--verdict',
    ...writeVariant('declared-at-78', (steps) =>
      steps.map((row) =>
        row.step === 'check:app-serves'
          ? { ...row, code: 78, first_line: 'NOT RUN (the authenticated arm needs a signing key)' }
          : row,
      ),
    ),
  ]);
  check(
    'a row at 78 whose gate is declared not measurable here leaves "0 could not be measured"',
    /0 could not be measured/.test(declaredAt78.out),
    declaredAt78.out
      .split('\n')
      .filter((l) => l.startsWith('verdict:'))
      .join(' | '),
  );
  check(
    'and it is counted as not measurable in ci, by name',
    /1 not measurable in ci/.test(declaredAt78.out) &&
      /NOT MEASURABLE HERE\s+quarter a\s+check:app-serves/.test(declaredAt78.out),
    declaredAt78.out
      .split('\n')
      .filter((l) => l.includes('app-serves'))
      .join(' | '),
  );
  check(
    'and the aggregate is not refused over it',
    declaredAt78.code === 0,
    `exit ${declaredAt78.code}`,
  );
  // THE OTHER DIRECTION, because a rule that excused every 78 would pass the three checks above: the SAME
  // code 78 on a gate that IS measurable here must still make the aggregate NOT MEASURED.
  const undeclaredAt78 = run([
    '--verdict',
    ...writeVariant('undeclared-at-78', (steps) =>
      steps.map((row) =>
        row.step === 'check:money'
          ? { ...row, code: 78, first_line: 'NOT MEASURED  no browser' }
          : row,
      ),
    ),
  ]);
  check(
    'a row at 78 on a gate measurable here still makes the aggregate NOT MEASURED',
    undeclaredAt78.code === 78 &&
      /1 row\(s\) in the merged record could not be measured/.test(undeclaredAt78.out),
    `exit ${undeclaredAt78.code}`,
  );
  const empty = run(['--verdict', ...writeVariant('empty', () => [])]);
  check(
    'a record with no rows is NOT MEASURED, not "0 row(s), 0 not PASS" and a pass',
    empty.code === 78 && /hold no rows/.test(empty.out),
    `exit ${empty.code}`,
  );

  // P3, the mutation: remove the refusal, keep the input, and the fixture must now pass.
  const source = readFileSync(process.argv[1], 'utf8');
  // THE MUTANT LIVES IN /tmp, SO ITS RELATIVE IMPORTS DO NOT RESOLVE. The row classification moved into
  // tools/design-rules/register-rows.mjs on 31 Dec 2026 (one copy, two readers), and a copy of this script
  // in the temp directory would import a path that is not there - which made this plant fail for a reason
  // that had nothing to do with the refusal it is proving. The specifier is rewritten to the absolute URL
  // of the real module, so the mutant differs from the original in exactly one thing: the refusal.
  const sharedModule = new URL('../../../tools/design-rules/register-rows.mjs', import.meta.url)
    .href;
  const mutated = source
    .replace(/[ \t]*\/\/ <verdict-refusal>[\s\S]*?\/\/ <\/verdict-refusal>\n/, '')
    .replace("'../../../tools/design-rules/register-rows.mjs'", JSON.stringify(sharedModule));
  check('the refusal block is where the mutation expects it', mutated !== source);
  const mutant = join(tmpdir(), `check-register-mutant-${process.pid}.mjs`);
  writeFileSync(mutant, mutated);
  try {
    const mutantRun = run(['--verdict', ...red], { PHARMAOS_WEB_ROOT: WEB }, mutant);
    check(
      'with the refusal removed the same fixture exits 0: the plant bites the guard, not the input',
      mutantRun.code === 0,
      `exit ${mutantRun.code}`,
    );
  } finally {
    try {
      unlinkSync(mutant);
    } catch {
      // A leftover copy in the temp directory changes no verdict.
    }
  }

  if (bad === 0) console.log(`verdict self-test: ${total}/${total} checks passed`);
  return bad === 0 ? 0 : 1;
}

// THE CRASH FLAG'S OWN PROOF, IN BOTH DIRECTIONS, ON THE REAL TREE (2 Jan 2027).
//
// Direction one: the row that made this flag wrong. check:manifest is run here, for real, in this working
// tree, and its own output is fed to the new detector - the row must come out not-crashed, with the text it
// keeps (its tail) byte-identical to the last line the command printed, so nothing was rewritten to make the
// answer come out right. The same output is also fed to the OLD pattern, which must still match it: that is
// the defect stated as an observation rather than as a story about a log.
//
// Direction two: a row that genuinely crashes must still be recorded crashed. A real uncaught exception is
// spawned for it, plus the two exit paths a status alone cannot express - a signal that killed the child,
// and our own ceiling, which is a hang and not a crash.
function proveCrashArm() {
  let bad = 0;
  let total = 0;
  const check = (name, ok, detail = '') => {
    total += 1;
    if (!ok) bad += 1;
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? ` - ${detail}` : ''}`);
  };

  const real = spawnSync('npm', ['run', '-s', 'check:manifest'], {
    cwd: WEB,
    stdio: ['ignore', 'pipe', 'pipe'],
    encoding: 'utf8',
    timeout: 300000,
  });
  const said = `${real.stdout ?? ''}${real.stderr ?? ''}`;
  const tail = (said.trimEnd().split('\n').filter(Boolean).at(-1) ?? '').slice(0, 300);
  check(
    'the real check:manifest row exits 0 in this tree',
    real.status === 0,
    `exit ${real.status}`,
  );
  check(
    'its output contains the sentence that used to mark it crashed',
    said.includes('MODULE_NOT_FOUND'),
    `MODULE_NOT_FOUND present: ${said.includes('MODULE_NOT_FOUND')}`,
  );
  check(
    'the old text detector still matches that passing output: the defect, reproduced',
    /(^|\n)\s+at .*node:internal|MODULE_NOT_FOUND|Node\.js v\d+\.\d+\.\d+/m.test(said),
  );
  check(
    'the new detector records that same row not-crashed',
    crashedFrom(real, said) === false,
    `crashed=${crashedFrom(real, said)}`,
  );
  check(
    'the text the row keeps is the last line the command printed, unchanged',
    tail.length > 0 &&
      tail === (real.stdout ?? '').trimEnd().split('\n').filter(Boolean).at(-1).slice(0, 300),
    tail.slice(0, 60),
  );

  const crash = spawnSync(
    process.execPath,
    ['-e', "throw new Error('planted crash for the register arm')"],
    {
      stdio: ['ignore', 'pipe', 'pipe'],
      encoding: 'utf8',
      timeout: 60000,
    },
  );
  const crashSaid = `${crash.stdout ?? ''}${crash.stderr ?? ''}`;
  check('a real uncaught exception exits non-zero', crash.status !== 0, `exit ${crash.status}`);
  check(
    'a real uncaught exception is recorded crashed',
    crashedFrom(crash, crashSaid) === true,
    `crashed=${crashedFrom(crash, crashSaid)}`,
  );
  check(
    'a child killed by a signal is recorded crashed',
    crashedFrom({ status: null, signal: 'SIGSEGV' }, '') === true,
  );
  check(
    'a child that never exited on its own is recorded crashed',
    crashedFrom({ status: null, signal: null }, '') === true,
  );
  check(
    'our own ceiling is a hang, not a crash',
    crashedFrom({ status: null, signal: 'SIGTERM' }, '', { timedOut: true }) === false,
  );

  console.log(
    bad === 0
      ? `crash self-test: ${total}/${total} checks passed`
      : `crash self-test: ${bad} of ${total} failed`,
  );
  return bad === 0 ? 0 : 1;
}

if (process.argv.includes('--self-test-crash')) {
  process.exit(proveCrashArm());
}

const verdictIdx = process.argv.indexOf('--verdict');
if (verdictIdx !== -1) {
  if (process.argv.includes('--self-test')) {
    process.exit(proveVerdictArm());
  }
  const records = [];
  for (let i = verdictIdx + 1; i < process.argv.length; i += 1) {
    const value = process.argv[i];
    if (!value || value.startsWith('--')) break;
    records.push(value);
  }
  if (records.length === 0) {
    console.error('check register: --verdict needs at least one record');
    process.exit(2);
  }
  const labels =
    records.length === 4
      ? QUARTERS.map((q) => `quarter ${q}`)
      : records.map((_, i) => `record ${i + 1}`);
  const read = readVerdictRecords(records, labels);
  if (read.code !== 0) {
    console.log(read.lines[0]);
    process.exit(78);
  }
  const judged = judgeVerdictRecords(read.records);
  for (const line of judged.notMeasurableHere) console.log(line);
  for (const line of judged.unmeasured) console.log(line);
  for (const line of judged.reds) console.log(line);
  for (const line of judged.abstained) console.log(line);
  // A VERDICT OVER NOTHING IS NOT A VERDICT. The workflow's union proof refuses an empty record first, but
  // the verdict must not be right by accident: if it is handed nothing to judge it says so and exits 78.
  if (judged.rows === 0) {
    console.log(
      'check register: NOT MEASURED - the record(s) hold no rows, so there is nothing to judge and a verdict over nothing is not a verdict',
    );
    process.exit(78);
  }
  const verdictLine = `verdict: ${judged.rows} row(s) from ${records.length} record(s) - ${judged.reds.length} not PASS, ${judged.unmeasured.length} could not be measured, ${judged.abstained.length} declared not applicable, budget ${ABSTENTION_BUDGET}, ${judged.notMeasurableHere.length} not measurable in ${GATE_ENV}`;
  console.log(verdictLine);
  // THE ABSTENTION COUNT IS A NUMBER IN THE JOB SUMMARY, NOT ONLY IN THE LOG. A declared NOT APPLICABLE
  // row is the one non-PASS state this verdict does not call red, so it is the one a reader could mistake
  // for a pass; printing it beside the pass and fail counts on every run is what keeps the exception from
  // becoming a hole, and a rising count is then noticed by a person rather than by an argument.
  if (process.env.GITHUB_STEP_SUMMARY) {
    const summaryLine = `- the register's verdict: ${verdictLine.replace(/^verdict: /, '')}`;
    writeFileSync(process.env.GITHUB_STEP_SUMMARY, `${summaryLine}\n`, { flag: 'a' });
  }
  // <verdict-refusal>
  // THE REFUSALS ARE ONE CALL, DEFINED ABOVE, FOR THE REASON WRITTEN THERE.
  refuseVerdictUnlessEveryRowPassed(judged);
  // </verdict-refusal>
  console.log('every row in the union is a pass, or a declared not applicable');
  process.exit(0);
}

const proveIdx = process.argv.indexOf('--prove-union');
if (proveIdx !== -1) {
  const argAt = (i, label) => {
    const v = process.argv[i];
    if (!v || v.startsWith('--')) {
      console.error(`check register: --prove-union needs two records, and ${label} is missing`);
      process.exit(2);
    }
    return v;
  };
  // TWO HALVES OR FOUR QUARTERS, AND A MISSING ONE IS REFUSED BY NAME. The label follows the count:
  // a two-record proof is a proof over halves, a four-record proof over quarters, and anything else
  // is a split nobody declared.
  const slices = [];
  for (let i = proveIdx + 1; i < process.argv.length; i += 1) {
    const value = process.argv[i];
    if (!value || value.startsWith('--')) break;
    slices.push(value);
  }
  if (slices.length !== 2 && slices.length !== 4) {
    console.error(
      `check register: --prove-union takes 2 records (halves) or 4 (quarters), and ${slices.length} were given. A split nobody declared cannot be proved`,
    );
    process.exit(2);
  }
  const sliceLabels = (slices.length === 2 ? ['a', 'b'] : QUARTERS).map((letter) =>
    slices.length === 2 ? `half ${letter}` : `quarter ${letter}`,
  );
  const mergeIdx = process.argv.indexOf('--merge-out');
  const mergeOut = mergeIdx === -1 ? null : argAt(mergeIdx + 1, '--merge-out');
  const readHalf = (path, label) => {
    if (!existsSync(path)) {
      console.error(
        `check register: NOT RUN - no record for ${label} at ${path}. A slice that wrote nothing is not part of a register, and the union of the slices that did is not a union`,
      );
      process.exit(78);
    }
    const rec = JSON.parse(readFileSync(path, 'utf8'));
    const list = Array.isArray(rec.steps) ? rec.steps : [];
    return { rec, names: list.map((s) => s.step) };
  };
  const records = slices.map((path, i) => readHalf(path, sliceLabels[i]));
  const where = new Map();
  for (const [i, record] of records.entries()) {
    for (const name of record.names) {
      if (!where.has(name)) where.set(name, []);
      where.get(name).push(sliceLabels[i]);
    }
  }
  // A DECLARED ROW THAT THIS RUNNER EXCLUDES ON PURPOSE IS NOT A GAP. check:all contains `npm run
  // check:register`, and the register cannot run itself - it excludes that row and prints "1 excluded as
  // aggregates". The first version of this proof demanded every declared row and therefore refused a correct
  // split: measured on run 51888848550, "73 declared, 36 in half a, 36 in half b, 0 in both, 1 in neither",
  // IN NEITHER: check:register. The required set is the declared list MINUS the aggregates, and the count of
  // exclusions is printed so the exclusion is visible rather than silent.
  const excludedNames = steps.filter((s) => AGGREGATE_NAMES.has(s));
  const required = steps.filter((s) => !AGGREGATE_NAMES.has(s));
  const both = [...where.entries()].filter(([, l]) => l.length > 1).map(([n]) => n);
  const missing = required.filter((s) => !where.has(s));
  const extra = [...where.keys()].filter((n) => !steps.includes(n));
  console.log(
    `union proof: ${steps.length} declared, ${excludedNames.length} excluded as aggregates ` +
      `(${excludedNames.join(', ') || 'none'}), ${required.length} required, ` +
      `${records.map((r, i) => `${r.names.length} in ${sliceLabels[i]}`).join(', ')}, ` +
      `${both.length} in both, ${missing.length} in neither, ${extra.length} not declared`,
  );
  for (const n of both) console.error(`  IN BOTH: ${n} (${where.get(n).join(' and ')})`);
  for (const n of missing) console.error(`  IN NEITHER: ${n}`);
  for (const n of extra) console.error(`  NOT DECLARED: ${n}`);
  if (both.length || missing.length || extra.length) {
    console.error(
      '\nREFUSING the split: the slices do not union to the declared list exactly. A split that cannot prove its union is a hiding place, not a fix.',
    );
    process.exit(1);
  }
  if (mergeOut) {
    // THE MERGE IS OVER HOWEVER MANY SLICES WERE PROVED, which is the same list the union was proved
    // over: two halves or four quarters. The first version of this line still named A and B after the
    // proof had been generalised, so --merge-out threw ReferenceError on every four-quarter run -
    // shipped in 11cee381 and caught by CI's lint step, not by my pre-push, which lints apps/web/src
    // and not apps/web/scripts. A proof that passes while the merge beside it cannot run is half a
    // fix.
    const byName = new Map(records.flatMap((r) => r.rec.steps).map((s) => [s.step, s]));
    // THE MERGED RECORD HAS TO BE A RECORD check:populations CAN READ, NOT JUST A PILE OF ROWS. The first
    // version carried the steps and nothing else, so the gate refused it - measured on run 51891633898,
    // "the record ... was written by a register that did not record population sentences", because
    // records_populations and finished_at live at the top of the file and the halves' own values were never
    // carried across. A merge that drops the header is not a merge.
    const finishedAt =
      records
        .map((r) => r.rec.finished_at)
        .filter(Boolean)
        .sort()
        .pop() ?? null;
    const merged = {
      commit: records.map((r) => r.rec.commit).find(Boolean) ?? null,
      started_at: records.map((r) => r.rec.started_at).find(Boolean) ?? null,
      finished_at: finishedAt,
      // THE SLICES BY NAME, so a reader can see which records this came from without asking git.
      slices: Object.fromEntries(records.map((r, i) => [sliceLabels[i], slices[i]])),
      declared: steps.length,
      // BOUNDED IS FALSE BECAUSE THE PROOF ABOVE JUST SHOWED IT IS NOT. Half b is bounded by its cut - it
      // starts at row 38 by construction - so carrying its flag would make every merged record look like a
      // run that skipped the front of the chain, and check:populations refuses a bounded record for exactly
      // that reason.
      bounded: false,
      records_populations: records.every((r) => r.rec.records_populations === true),
      steps: steps.filter((n) => byName.has(n)).map((n) => byName.get(n)),
      cut: records.map((r) => r.rec.cut).find(Boolean) ?? null,
      not_applicable: records.flatMap((r) => r.rec.not_applicable ?? []),
      excluded: records.flatMap((r) => r.rec.excluded ?? []),
    };
    writeFileSync(mergeOut, `${JSON.stringify(merged, null, 2)}\n`);
    console.log(
      `merged record written to ${mergeOut}: ${merged.steps.length} row(s) in declared order`,
    );
  }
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
let start = from ? Math.max(0, steps.indexOf(from)) : 0;
if (from && start === 0 && steps[0] !== from) {
  console.error(`check register: --from "${from}" is not a step in check:all`);
  process.exit(2);
}

// THE QUARTERS. A half is still 35 to 40 minutes on this machine and longer in CI, and a slice that
// long is a slice that gets skipped - the owner's own rule is that speed is a correctness property.
// A quarter is the same list cut four ways by declared position, each quarter printing its own line
// with its row range, its counts and the sha it measured, and each runnable alone by name. The
// assembler refuses a missing quarter exactly as --prove-union already refuses a missing half.

// THE REGISTER IS MEASURED IN TWO HALVES, ON TWO JOBS, BECAUSE IT REACHED ITS CEILING. On 26 Dec 2026 run
// 51882120655 reported "timed out after 25 minutes" after the register had already printed its aggregate:
// the run survived by seconds, and the next thing that grows the chain loses its TAIL - which is where a
// red sits unnoticed. The split is by declared position, not by convenience: half a is the first half of
// check:all's own list and half b is the rest, so the halves cannot drift from the chain they came from.
// The union is proved by --prove-union on the two records, not assumed.
const half = arg('--half');
const quarter = arg('--quarter');
let halfLabel = '';
let end = steps.length;
if (half !== null && quarter !== null) {
  console.error('check register: --half and --quarter both name a slice; pick one');
  process.exit(2);
}
if (quarter !== null) {
  if (!QUARTERS.includes(quarter)) {
    console.error(`check register: --quarter takes ${QUARTERS.join(', ')}, not "${quarter}"`);
    process.exit(2);
  }
  const size = Math.ceil(steps.length / QUARTERS.length);
  const index = QUARTERS.indexOf(quarter);
  const firstRow = index * size + 1;
  const lastRow = Math.min((index + 1) * size, steps.length);
  start = firstRow - 1;
  end = lastRow;
  // --from WITHIN A QUARTER IS STILL ALLOWED: a quarter that was cut short resumes from the row it
  // stopped at, and the guard only refuses a --from outside the quarter's own rows.
  if (from) {
    if (start < firstRow - 1 || start >= end) {
      console.error(
        `check register: --from "${from}" (row ${start + 1}) is outside quarter ${quarter} (rows ${firstRow}-${lastRow})`,
      );
      process.exit(2);
    }
  }
  halfLabel = `quarter ${quarter} of ${QUARTERS.length} - row(s) ${firstRow}-${lastRow} of ${steps.length} declared`;
  console.log(`check register: ${halfLabel}`);
}
if (half !== null) {
  if (half !== 'a' && half !== 'b') {
    console.error(`check register: --half takes a or b, not "${half}"`);
    process.exit(2);
  }
  const cut = Math.ceil(steps.length / 2);
  const firstRow = half === 'a' ? 1 : cut + 1;
  const lastRow = half === 'a' ? cut : steps.length;
  if (half === 'b') {
    // Half b runs the tail of the list, so it starts where half a stopped and the two never overlap. WITHOUT
    // --from IT STARTS AT THE CUT: the first version left start at 0 and then refused itself - measured on
    // run 51885585264, "half b starts at row 38, so --from "null" (row 1) is not in it", exit 2, no record
    // written, and the aggregates job had nothing to prove a union over. A guard that fires on the absence
    // of a flag is not a guard.
    end = steps.length;
    if (from) {
      if (start < cut) {
        console.error(
          `check register: half b starts at row ${cut + 1}, so --from "${from}" (row ${start + 1}) is not in it`,
        );
        process.exit(2);
      }
    } else {
      start = cut;
    }
  } else {
    end = cut;
  }
  if (start >= end) {
    console.error(`check register: --from "${from}" is outside half ${half}`);
    process.exit(2);
  }
  halfLabel = `half ${half} of 2 - row(s) ${firstRow}-${lastRow} of ${steps.length} declared`;
  console.log(`check register: ${halfLabel}`);
}

const progress = existsSync(progressPath)
  ? JSON.parse(readFileSync(progressPath, 'utf8'))
  : { commit: sha, started_at: new Date().toISOString(), steps: [], cut: null };
// ONE ROW PER GATE, IN THE JOB SUMMARY, BECAUSE THE CI UI SHOWS ONE STEP - AND IT IS REWRITTEN AFTER EVERY
// STEP, BECAUSE A VERDICT NOBODY CAN READ IS NOT DELIVERED.
// check:register is a single process that spawns each of check:all's steps as a child, so GitHub renders one
// step whatever happens inside it: seven red gates look like one red step, and a reader cannot take them one
// at a time because they cannot see them one at a time. The summary is the cheapest place to put them where
// a person looks, and it is written from the same record the verdict comes from, so it cannot disagree with
// it. IT USED TO BE WRITTEN ONCE, AT THE END, and on 25 Dec 2026 that cost the reader the verdict: the
// register reached a RED at 17m02s and the red list was invisible for as long as the next step ran, because
// the only other place it existed was a job log GitHub does not serve until the job ends. A verdict that
// exists on a machine and cannot be read until everything after it finishes is a delivery problem, not a
// measurement problem. The block is REPLACED on each write - read the file, cut at the marker, append the
// current table - so the summary always shows one table and never a growing stack of stale ones.
// WHICH ENVIRONMENTS CAN MEASURE WHICH ROW.
//
// A row that cannot be measured here is not a red here and it is not a pass either. Without a declaration
// those two are the same thing in the only sentence a reader has: on 28 Dec 2026 the register went 78 on
// every CI run because check:app-serves's authenticated arm needs a signing key CI must not hold - a row
// CI can never measure, making a register that is always red, which teaches everyone to ignore it. That
// is the failure this whole day has been removing, arriving through the newest gate.
//
// So a row declares where it can be measured, the verdict in one environment is computed over the rows
// measurable in it, and the line prints the count, the names and the reason for everything it did not
// measure. NOTHING IS COUNTED GREEN WITHOUT HAVING RUN: "not measurable here" is its own outcome with its
// own word, and the aggregate refuses a row measurable NOWHERE by name, at startup, before anything runs.

const SUMMARY_MARK = '### check:register — one row per gate';
const writeSummary = () => {
  const out = process.env.GITHUB_STEP_SUMMARY;
  if (!out) return;
  const declaredCount = steps.length;
  const ranCount = progress.steps.length;
  const greenCount = progress.steps.filter((s) => s.code === 0).length;
  const notGreenCount = progress.steps.filter((s) => s.code !== 0).length;
  const declaredRows = [...POPULATION_MAP.keys()].filter((g) => steps.includes(g));
  const emittedRows = declaredRows.filter(
    (g) => progress.steps.find((s) => s.step === g)?.population,
  );
  const lines = [];
  lines.push(SUMMARY_MARK);
  lines.push('');
  lines.push(
    `\`${sha}\` — ${ranCount} ran of ${declaredCount} declared, ${greenCount} green, ${notGreenCount} not green` +
      (progress.finished_at
        ? ' — **finished**'
        : ' — **still running**, this table grows after every step'),
  );
  lines.push('');
  if (declaredRows.length) {
    const silent = declaredRows.filter((g) => !emittedRows.includes(g));
    lines.push(
      `population sentences: ${emittedRows.length} of ${declaredRows.length} declared row(s) in this chain emitted theirs` +
        (silent.length
          ? ` — not emitted by: ${silent
              .map((g) => (progress.steps.find((s) => s.step === g) ? g : `${g} (not run yet)`))
              .join(', ')}`
          : ''),
    );
    lines.push('');
  }
  lines.push('| # | gate | verdict | ms | population | first line of what it said |');
  lines.push('| - | ---- | ------- | -- | ---------- | -------------------------- |');
  steps.forEach((name, i) => {
    const row = progress.steps.find((s) => s.step === name);
    const verdict =
      row === undefined
        ? progress.finished_at
          ? 'did not run'
          : 'not yet'
        : row.code === 0
          ? 'pass'
          : row.code === 124
            ? 'HUNG - hit its ceiling'
            : `exit ${row.code}`;
    const ms = row?.ms ?? '';
    const pop = (row?.population ? `«${row.population}»` : '').replace(/\|/g, '\\|');
    const said = (row?.first_line ?? '').replace(/\|/g, '\\|').slice(0, 160);
    lines.push(`| ${i + 1} | ${name} | ${verdict} | ${ms} | ${pop} | ${said} |`);
  });
  try {
    const existing = existsSync(out) ? readFileSync(out, 'utf8') : '';
    const at = existing.indexOf(SUMMARY_MARK);
    writeFileSync(out, `${at === -1 ? existing : existing.slice(0, at)}${lines.join('\n')}\n`);
  } catch {
    // A summary that cannot be written must not change the verdict.
  }
};

// A WRITE THAT CANNOT FAIL LOUDLY IS WORSE THAN AN ASYNCHRONOUS ONE. The first version of this fix called
// writeFileSync(1, said) to stop a gate's output being lost at exit, and on 25 Dec 2026 (run 51698165318) the
// register died INSIDE `npm test`'s output with no reason in the log: fd 1 is a non-blocking pipe in a runner,
// a 300KB burst fills it, writeFileSync throws EAGAIN, and the uncaught error's own message goes to the same
// blocked pipe - so the process exited 1 and said nothing. That is the sixth face of tonight's one bug: a
// verdict that exists and cannot be read, this time because the instrument died while writing it. EAGAIN is
// not an error, it is "not now": retry the same offset until the reader drains.
// AND IT MAY NOT SPIN FOREVER: a pipe nobody drains is a hang, and a hang at the register's own write would sit
// there until the job ceiling. After SPIN_LIMIT refusals the text goes to a file on disk and the log gets one
// line saying where it went - the output is not lost and the instrument does not become the thing it measures.
const SPIN_LIMIT = 20000;
const writeAll = (fd, text, label = 'output') => {
  const buf = Buffer.from(text);
  let off = 0;
  let refusals = 0;
  while (off < buf.length) {
    try {
      off += writeSync(fd, buf, off, buf.length - off);
      refusals = 0;
    } catch (error) {
      if (error.code !== 'EAGAIN' && error.code !== 'EWOULDBLOCK') throw error;
      refusals += 1;
      if (refusals > SPIN_LIMIT) {
        const spill = join(
          progressDir,
          `spilled-${String(label).replace(/[^a-z0-9:-]/gi, '_')}.log`,
        );
        writeFileSync(spill, buf.subarray(off));
        writeFileSync(
          1,
          `  (the log stopped reading; the rest of this gate's output is at ${spill})\n`,
        );
        return;
      }
    }
  }
};

// A RECORD FILE IS A LOG, NOT A TALLY, AND THE TALLY WAS READING IT AS ONE (2026-12-26). progress-<sha>.json
// accumulated every run's records: 160 entries for 103 steps, each step two or three times. The verdict
// filtered ALL of them, so a step that went red once stayed red for ever and a step that printed a pass
// line in this run was still counted red from an older record - measured on a3441b67, where half A
// reported check:manifest and check:date-inputs red while both printed their pass lines in the same run.
// Every record now carries the id of the run that wrote it, and the verdict reads only this run's.
const RUN_ID = `${process.pid}-${Date.now()}`;
// THE FILE IS KEYED BY SHA AND ACCUMULATES, so the run that wrote it has to be IN it: check:populations
// reads this record to compare row counts, and without the id it would be comparing against numbers from
// whatever run touched a step last - the same defect the tally had, one gate downstream.
progress.run = RUN_ID;
function proveTally(verbose) {
  const R = 'this-run';
  const cases = [
    {
      what: "an old run's red for a step that printed a pass line in this run is not this run's verdict",
      records: [
        { step: 'check:x', run: 'older-run', code: 1 },
        { step: 'check:x', run: R, code: 0 },
      ],
      expect: [0],
    },
    {
      what: 'a step written twice in this run appears once, and the later record is the one counted',
      records: [
        { step: 'check:x', run: R, code: 1 },
        { step: 'check:x', run: R, code: 0 },
      ],
      expect: [0],
    },
    {
      what: 'a step whose later record is red is red',
      records: [
        { step: 'check:x', run: R, code: 0 },
        { step: 'check:x', run: R, code: 1 },
      ],
      expect: [1],
    },
    {
      what: 'a step with no record in this run is absent from the tally rather than green',
      records: [{ step: 'check:x', run: 'older-run', code: 0 }],
      expect: [],
    },
  ];
  let bad = 0;
  for (const c of cases) {
    const got = tallyFor(c.records, R).map((s) => s.code);
    const ok = JSON.stringify(got) === JSON.stringify(c.expect);
    if (!ok) bad += 1;
    if (verbose || !ok) {
      console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${c.what} - got [${got}], wanted [${c.expect}]`);
    }
  }
  console.log(`tally self-test: ${cases.length - bad}/${cases.length} cases passed`);
  return bad;
}

// PROVEN ON EVERY RUN, not on the day it was written: the tally's own cases run at startup, and a
// register whose tally cannot tell this run's records from an older run's refuses to report a verdict
// at all. That is the difference between a fix and a patch.
if (proveTally(process.argv.includes('--tally-self-test')) > 0) {
  console.error(
    'check register: the tally self-test failed - no verdict is trustworthy, so none is printed',
  );
  process.exit(1);
}
if (process.argv.includes('--tally-self-test')) process.exit(0);

/**
 * WHAT A GATE SAID, IN ONE PLACE. Until 28 Dec 2026 this was the single test `/(^|\n)\s*(FAIL|✖)(\s|:|$)/`
 * inline in the loop, and a gate that refuses without spelling FAIL was reported as having said nothing.
 * Measured on 5e6c4690, quarter a: check:bidi printed its four coverage shortfalls by name - "exchange/figures
 * at 1440px: 4 runs measured against a floor of 5" - and the register answered "exited 1 after 151363ms
 * WITHOUT A REASON - it printed no FAIL line. Last line it printed: a not-measured row refuses the gate".
 * The reason was three lines above the sentence saying there was none: the instrument read its own vocabulary
 * instead of the fact. A row that judged nothing is a verdict, and it is named here the way FAIL is.
 */
function verdictReason(said) {
  const lines = said
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
  const failed = lines.find((line) => /^(FAIL|✖)(\s|:|$)/.test(line));
  if (failed) return { verdict: true, fromShortfall: false, reason: failed };
  // THE GATE SAYS LINES, AND THE REGISTER READS BOTH. check-bidi counts LINES - its own doctrine is that every
  // floor in it is a floor for lines - and until 31 Dec 2026 it printed "runs" while the register matched that
  // word. The gate now says what it counts; this reader accepts the old word too, because the logs already on
  // disk from earlier runs are evidence about those runs and must keep parsing.
  const shortfall = lines.filter((line) => /(?:runs|lines) measured against a floor of/.test(line));
  if (shortfall.length > 0) {
    return {
      verdict: true,
      fromShortfall: true,
      reason: `judged nothing on ${shortfall.length} row(s): ${shortfall.slice(0, 4).join(' | ')}`,
    };
  }
  return { verdict: false, fromShortfall: false, reason: null };
}

// PROVEN AT STARTUP, LIKE THE TALLY, and for the same reason: a classifier that decides whether a red has a
// reason is the instrument every red is read through. Four cases, each one a shape a real gate prints.
function proveReason(wantOutput) {
  const cases = [
    ['a FAIL line', 'FAIL  one money figure is gone', true, false],
    ['a cross verdict', '\u2716 73 undeclared call site(s)', true, false],
    [
      // THE SHAPE check:bidi PRINTS WHEN IT REFUSES A PAIR, added the night that line was given its FAIL prefix:
      // an indented refusal sentence was read as silence, and a gate that exits 1 with an unlabelled reason is
      // indistinguishable from one that crashed. The case is here so the detector cannot stop recognising the
      // line while the gate keeps printing it.
      'a refusal with the FAIL prefix',
      'FAIL  pos/default and pos/fullscreen at 390px measure identically (14/15/812:PharmaOS) - a state that measures exactly like its neighbour did not happen, unless it is declared in IDENTICAL_PAIRS',
      true,
      false,
    ],
    [
      'coverage shortfalls, no FAIL line',
      'COVERAGE SHORTFALLS - these rows were NOT JUDGED\n  exchange/figures at 1440px: 4 lines measured against a floor of 5 - too few mixed lines rendered.',
      true,
      true,
    ],
    [
      'coverage shortfalls in the older word, still read',
      'COVERAGE SHORTFALLS - these rows were NOT JUDGED\n  exchange/figures at 1440px: 4 runs measured against a floor of 5 - content left this state.',
      true,
      true,
    ],
    ['silence', 'starting up\nready', false, false],
  ];
  let bad = 0;
  for (const [name, said, wantVerdict, wantShortfall] of cases) {
    const got = verdictReason(said);
    const ok = got.verdict === wantVerdict && got.fromShortfall === wantShortfall;
    if (!ok) {
      bad += 1;
      console.error(`  reason self-test FAIL: ${name} -> ${JSON.stringify(got)}`);
    }
  }
  if (wantOutput)
    console.log(`reason self-test: ${cases.length - bad}/${cases.length} cases passed`);
  return bad;
}

if (proveReason(process.argv.includes('--reason-self-test')) > 0) {
  console.error(
    'check register: the reason self-test failed - a red would be reported without its reason',
  );
  process.exit(1);
}
if (process.argv.includes('--reason-self-test')) process.exit(0);

// WHAT A ROW MEASURED, READ FROM WHAT IT PRINTED. Extracted so the self-test can prove the reading rather
// than trusting it: this is the function that decides what a durable record says a row counted, and the one
// time it went wrong was a word change - check:bidi printed "N runs checked" until 31 December 2026 and
// "N lines checked" after it, so a pattern accepting one word would have matched a different number in the
// same output. Both words are accepted, and the self-test carries a case for each.
function measuredOf(said) {
  const lines = String(said)
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  for (const line of lines) {
    const m =
      line.match(/(\d[\d,]*)\s+(?:forward\s+)?(?:SQL\s+)?files?\b/i) ??
      line.match(/(\d[\d,]*)\s+(?:runs?|lines?)\s+checked/i) ??
      line.match(/(\d[\d,]*)\s+rows?\s+measured/i) ??
      line.match(/(\d[\d,]*)\s+of\s+(\d[\d,]*)\b/i);
    if (m) {
      const value = Number(String(m[1]).replace(/,/g, ''));
      const of = m[2] === undefined ? null : Number(String(m[2]).replace(/,/g, ''));
      return { value, of, sentence: line.slice(0, 200) };
    }
  }
  return null;
}

// A CRASH IS TAKEN FROM THE PROCESS'S EXIT PATH, NOT FROM ITS WORDS (2 Jan 2027).
//
// This flag used to be /(^|\n)\s+at .*node:internal|MODULE_NOT_FOUND|Node\.js v\d+\.\d+\.\d+/m over the
// row's own output. The alternation is ungrouped, so it is three independent patterns, and two of them match a
// bare token anywhere in a sentence. check:manifest exits 0 with "gate-manifest: the list and the scripts
// agree" and explains in its prose why a DIFFERENT gate cannot run - that sentence contains MODULE_NOT_FOUND -
// so a row that measured its population and passed was filed as crashed. Grouping the alternation does not
// fix it either: the grouped form still matches that prose.
//
// So the fact is read where a crash actually leaves a trace: the process's own exit path. spawnSync reports
// status null when the child never exited on its own, a signal when one killed it, and our own ceiling as
// ETIMEDOUT (which is a hang, its own named row, not a crash). The one text signature kept is the trailer
// Node prints last when it dies from an uncaught exception - anchored to the FINAL line, so a gate that
// quotes a stack trace in prose cannot trip it, and a gate that printed it last would be lying about being
// alive.
// A function declaration, not a const arrow: the self-test below runs before this point in the module, and a
// const would be in its temporal dead zone there - the proof would fail on its own construction, not on the flag.
function crashedFrom(run, said, { timedOut = false } = {}) {
  if (timedOut) return false;
  if (run?.status === null || run?.status === undefined) return true;
  if (run?.signal && run.signal !== 'SIGTERM') return true;
  const lastLine =
    (said ?? '')
      .trimEnd()
      .split('\n')
      .filter((line) => line.trim().length > 0)
      .at(-1) ?? '';
  return /^Node\.js v\d+\.\d+\.\d+$/.test(lastLine.trim());
}

const record = (step, code, ms, firstLine = '', said = '', crashed = false) => {
  // THE POPULATION SENTENCE IS A FACT THIS RUN ALREADY HAS. Matching it here costs one regex over output that
  // is in memory; re-running the gate to find it costs the gate again. `tail` and `crashed` travel with it so
  // check:populations can still tell a crash from a clean exit that said nothing, without the record holding
  // every gate's whole output.
  const pattern = POPULATION_MAP.get(step);
  const sentence = pattern ? (said.match(pattern)?.[0]?.trim() ?? null) : null;
  // THE NUMBER THE ROW PRINTED TRAVELS WITH THE ROW (31 Dec 2026). The record kept a first line and a tail, so
  // check:bidi arrived as a code and a duration with no count anywhere: the parked line count lived only in the
  // quarter's artifact, which is 401 anonymously and expires. The one measurement the afternoon made
  // deterministic was therefore the one the durable record could not show. This stores what the row itself
  // printed when it printed a number, and nothing at all when it printed none - absent is not zero, and no
  // new measurement is added to fill the field.
  const numeric = measuredOf(said);
  // A ROW THAT PRINTS PER-STATE COUNTS HAS THEM KEPT TOO. check:bidi prints "pos/parked at 1440px: 19 mixed
  // Arabic/Latin lines checked, 0 on the wrong side (floor 15)"; the total in the summary line is one number
  // for twenty pages, and the state a reader is asking about is never the total. Anything matching that shape
  // is kept, capped so a pathological output cannot bloat the record.
  const perState = said
    .split('\n')
    .map((l) => l.trim().match(/^(\S+) at (\d+)px: (\d+) /))
    .filter(Boolean)
    .slice(0, 60)
    .map((m) => ({ key: m[1], width: Number(m[2]), count: Number(m[3]) }));
  progress.steps.push({
    step,
    run: RUN_ID,
    code,
    ms,
    first_line: firstLine,
    declares_population: Boolean(pattern),
    population: sentence,
    tail: (said.trimEnd().split('\n').filter(Boolean).at(-1) ?? '').slice(0, 300),
    crashed,
    measured: numeric,
    per_state: perState.length > 0 ? perState : null,
  });
  writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
  // The summary is rewritten with every step, so the verdict is readable while later steps still run.
  writeSummary();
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

for (let i = start; i < end; i += 1) {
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
  // SYNCHRONOUSLY, BECAUSE A GATE'S VERDICT VANISHED FROM THE LOG. `process.stdout.write` on a pipe is
  // asynchronous: Node queues it and the queue can still be pending when this process ends, and a large
  // write makes that window wider. Measured 25 Dec 2026 on run 51693931873: the three rendered sweeps each
  // ran for 220, 179 and 223 seconds, the register READ a FAIL line out of their output (it printed
  // "FAILED ... carrying on" rather than "WITHOUT A REASON"), and not one byte of what they said reached the
  // job log - so the reds were named and their reasons were not. A verdict the reader cannot read is the
  // delivery defect this file was already fixed for once tonight. writeFileSync on fd 1 is synchronous.
  if (said) writeAll(1, said.endsWith('\n') ? said : `${said}\n`, step);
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
    said,
    crashedFrom(run, said, { timedOut }),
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
    // 69 IS NOT APPLICABLE AND THE REGISTER CALLED IT RED. check:pack-verifier exits 69 when no pack is on the
    // machine and says so in its own sentence ("no manifest.json under /downloads/runs ... so 'every pack is
    // checkable' would mean nothing"), and the register answered
    //   FAIL  "check:pack-verifier" exited 69 ... WITHOUT A REASON - it printed no FAIL line
    // a red verdict over a gate that measured nothing. Measured 25 Dec 2026 on run 51693931873, where it was
    // one of the six reds. NOT APPLICABLE is its own outcome: named, counted in the register's own line, and
    // NOT an abstention that refuses the run - 78 is "could not run although it should have", 69 is "this
    // machine has no such thing", and a register that exits 78 forever because a runner carries no pack is a
    // register nobody reads.
    if (code === 69) {
      const printed = said
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean);
      const reason =
        printed.find((line) => /(NOT APPLICABLE|not applicable)/i.test(line)) ??
        printed.at(-1) ??
        '(it printed nothing)';
      progress.not_applicable = [
        ...(progress.not_applicable ?? []),
        { step, code, reason: reason.slice(0, 300) },
      ];
      writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
      console.error(
        `\nNOT APPLICABLE  "${step}" exited 69 after ${ms}ms - ${reason.slice(0, 300)}`,
      );
      continue;
    }
    if ((code === 2 || code === 78) && !measurableHere(step)) {
      // DECLARED NOT MEASURABLE IN THIS ENVIRONMENT, AND SAID SO IN THE SAME SHAPE AS THE ARM'S OWN LINE.
      progress.not_measurable_here = [
        ...(progress.not_measurable_here ?? []),
        { step, code, environment: GATE_ENV, reason: notMeasurableReason(step) },
      ];
      writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
      console.error(
        `\nNOT MEASURABLE HERE  "${step}" in ${GATE_ENV} - ${notMeasurableReason(step)}`,
      );
      continue;
    }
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
    const { verdict, fromShortfall, reason } = verdictReason(said);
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
    // AND WHEN THE GATE DID EXPLAIN ITSELF, THE ROW SAYS SO IN THE GATE'S OWN WORDS. The red row is the
    // only thing most readers see of a gate, so a row that says "exited 1" and stops has thrown away the
    // one sentence that named the file - which is what the WITHOUT A REASON branch above exists to avoid,
    // arriving from the other side.
    const because = fromShortfall ? ` - it ${reason}` : reason ? ` - it printed: ${reason}` : '';
    console.error(
      `\nFAILED  "${step}" exited ${code} after ${ms}ms${because} - carrying on: the register runs to the end and reports every red at once, because a register that stops at the first one never measures the other ${notRun.length}`,
    );
    continue;
  }
}

// A RECORD THAT CANNOT SAY WHETHER IT FINISHED IS NOT A RECORD. check:populations reads this file: a run that
// was cut, and a run that started partway with --from, must not look like a run whose rows were silent. Both
// facts are written down, and check:populations refuses such a record rather than guessing at it.
progress.finished_at = new Date().toISOString();
progress.declared = steps.length;
progress.started_at_step = start;
progress.bounded = start > 0;
progress.records_populations = POPULATION_MAP.size > 0;
writeFileSync(progressPath, JSON.stringify(progress, null, 2) + '\n');
writeSummary();

// THE TALLY, AS A FUNCTION, SO IT CAN BE PROVEN RATHER THAN TRUSTED. It takes a record list and the id
// of the run being judged, and answers with that run's records, one per step (the last one written,
// which is the only one a single process can produce). `--tally-self-test` exercises it on records a
// real run cannot easily produce - an old red beside this run's green, and a step written twice.
// A DECLARATION, NOT A CONST: the self-test below runs before this line and a const would be in its
// temporal dead zone - which is how this function's own first run failed.
function tallyFor(records, runId) {
  const byStep = new Map();
  for (const s of records) {
    if (s.run === runId) byStep.set(s.step, s);
  }
  return [...byStep.values()];
}
const green = tallyFor(progress.steps, RUN_ID).filter((s) => s.code === 0).length;
const excluded = (progress.excluded ?? []).length;
const notMeasured = progress.not_measured ?? [];
const notMeasurableHere = progress.not_measurable_here ?? [];
// Derived from what actually ran rather than kept in a second list: a parallel array drifts from the
// record, and 2 and 78 are the not-measured codes that were already separated above.
// 69 IS NOT A FAILURE, AND THIS LINE USED TO DISAGREE WITH THE SUMMARY ABOVE IT. `not_applicable` was collected
// and printed in the REGISTER line, and this filter still counted 69 as failed - so on 25 Dec 2026 (run
// 51700477548) the same report said "3 not applicable" and listed the same three gates among "10 failed".
// Two readers of one fact disagreeing is the defect this whole night is about, in the summary line a person
// reads first. The three not-measured codes are excluded here for the same reason they are excluded above.
// THIS RUN'S RECORDS, ONE PER STEP. A step is red only when its own process exited non-zero in THIS
// run, and a step appears in the tally exactly once: the last record for it, which is the only one a
// single process can produce. Older runs' records stay in the file for check:populations to read and
// are excluded here.
const thisRun = new Map();
for (const s of progress.steps) {
  if (s.run === RUN_ID) thisRun.set(s.step, s);
}
const runSteps = [...thisRun.values()];
const failed = runSteps.filter(
  (s) => s.code !== 0 && s.code !== 2 && s.code !== 69 && s.code !== 78,
);
const declared = steps.length;
// THE REGISTER'S OWN DENOMINATOR, ON EVERY RUN. "63 declared, 63 ran, 5 failed" is a sentence a
// reader can check; "the register is complete" is one they cannot. Before this, a red step ended the
// run with STOPPED and the number of steps that never ran, which is honest about the gap but leaves
// the tree measured only as far as the first failure - on 24 Dec 2026 that was step 36 of 63, and
// the other 27 had never been asked anything on any run.
// THE POPULATION SENTENCES ARE COUNTED IN THE SAME LINE AS EVERY OTHER POPULATION. The register runs 15 of the
// 21 rows that declare one; the six it does not run are check:populations' own, and it names them. This line
// states the count without judging it: the verdict on a silent row belongs to check:populations, and a number
// reported in two places under two rules is how a counter starts disagreeing with itself.
const declaredRows = [...POPULATION_MAP.keys()].filter((g) => steps.includes(g));
const emittedRows = declaredRows.filter(
  (g) => progress.steps.find((s) => s.step === g)?.population,
);
const silentRows = declaredRows.filter((g) => !emittedRows.includes(g));
console.log(
  // "201 ran" BESIDE "73 declared" IS THE SAME DEFECT ONE LINE UP: the count was the record file's length,
  // which is every run's records. It is this run's now, so the denominator sentence is checkable.
  `\nREGISTER (${halfLabel || 'the whole chain'})  ${declared} declared, ${runSteps.length} ran, ${green} green, ${failed.length} failed, ${notMeasured.length} not measured, ${notMeasurableHere.length} not measurable in ${GATE_ENV}, ${(progress.not_applicable ?? []).length} not applicable, ${excluded} excluded as aggregates` +
    (declaredRows.length
      ? `; population sentences ${emittedRows.length} of ${declaredRows.length} declared row(s) in this chain emitted`
      : ''),
);
if (silentRows.length) {
  console.log(
    `      population sentences NOT emitted by: ${silentRows.join(', ')} - check:populations is the gate that judges this, not this line`,
  );
}

// THE NAMES ARE THE PART THAT EXPIRES, SO THEY ARE PRINTED BESIDE THE COUNT. The row names do exist -
// each row is written as {step, code, first_line, population} into the progress record, and --prove-union
// compares them against the declared list. But that record is uploaded as register-<quarter>.json with
// retention-days: 3, and the summary sentence carries counts, naming rows only when they failed, were not
// measured, were not measurable or were population-silent. Three days after a green quarter the only
// surviving record is a count, and "was row X measured on that sha" has no answer from the repository.
// A count of 22 is satisfiable by 22 different rows on two different days. So the sorted names, and a
// sha256 of them, go into the step summary and the log, where they outlive the artifact.
const greenRowNames = tallyFor(progress.steps, RUN_ID)
  .filter((s) => s.code === 0)
  .map((s) => s.step)
  .sort();
const greenRowDigest = createHash('sha256').update(greenRowNames.join('\n')).digest('hex');
const rowsLine =
  `\nROWS MEASURED GREEN on ${sha}  ${greenRowNames.length} row(s); sha256 of the sorted names ${greenRowDigest}\n` +
  `${greenRowNames.join(', ')}\n`;
console.log(rowsLine);
if (process.env.GITHUB_STEP_SUMMARY) {
  writeFileSync(process.env.GITHUB_STEP_SUMMARY, rowsLine, { flag: 'a' });
}
if (notMeasurableHere.length > 0) {
  // THE COUNT, THE NAMES AND THE REASON, IN THE SAME SHAPE AS THE ARM'S OWN SENTENCE. This line is not a
  // failure and it is not a pass: it says which rows this environment cannot measure and why, so a reader
  // can see the register's coverage rather than infer it from a total that does not add up.
  console.error(
    `\nNOT MEASURABLE HERE  ${notMeasurableHere.length} row(s) in ${GATE_ENV}: ` +
      notMeasurableHere.map((s) => `${s.step} (${s.reason.slice(0, 160)})`).join('; '),
  );
}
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
// A RUN THAT STARTED PARTWAY IS NOT THE REGISTER'S VERDICT, and it used to print "nothing left - the register is
// complete" anyway. --from exists so a lane can re-measure a slice; the steps before the slice never ran, so the
// sentence was false in exactly the way this file was written to stop. A red still exits 1 above; a bounded run
// that is green exits 3 and says which steps it did not cover.
// A QUARTER IS NOT A BOUNDED RUN. Its rows before it are not "did not run here" - they are another
// quarter's rows, measured in another job, and the assembler proves the union. Only a --from that
// lands partway through the slice is bounded.
if (start > 0 && quarter === null) {
  console.log(
    `\nBOUNDED RUN  started at "${steps[start]}" - the ${start} step(s) before it did not run here, so this is ` +
      `not the register's verdict on ${sha}. Progress: ${progressPath}`,
  );
  process.exit(3);
}
// A QUARTER'S PASS IS ABOUT ITS OWN ROWS. "The register is complete" from a job that measured a
// quarter of it is the sentence this file exists to refuse; the assembler is the only thing that can
// say the register is complete, and only over all four records.
const scopeSentence =
  quarter !== null
    ? `these rows are complete on ${sha}; the register's verdict needs the other ${QUARTERS.length - 1} quarter(s)`
    : `the register is complete on ${sha}`;
console.log(
  `\nPASS  ${halfLabel ? `${halfLabel}: ` : ''}${progress.steps.length} step(s) ran, ${green} green, ${excluded} excluded as aggregates (${(progress.excluded ?? []).join(', ') || 'none'}), nothing left - ${scopeSentence}. Progress: ${progressPath}`,
);
