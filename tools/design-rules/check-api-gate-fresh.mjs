#!/usr/bin/env node
/**
 * IS THIS TREE GATED? THE REGISTER'S QUESTION, AND IT IS STRICTER THAN THE SUITE'S.
 *
 * The API gate is a 34-minute container run. On 25 Dec 2026 its last completed verdict named a commit
 * from two days earlier while two real defects sat in the tree, and the register counted the gate as
 * running. A tree whose last completed verdict is on another commit is not a gated tree.
 *
 * The certificate is produced by a run that happens AFTER the commit exists, so "the certified sha is
 * HEAD" is false by construction at land time on every commit. That is why this claim lives here and
 * not in a test that would have to skip: the register is where "this tree is gated" is asserted, and a
 * row that is red for 34 minutes after a push is red and true. The suite asserts the other question -
 * a verdict within 24 hours on an ancestor - and that one can fail for the reason that actually
 * happened this week.
 *
 * The verdict comes from apps/api/scripts/gate_last_green.py: one implementation, two readers.
 */
import { execFileSync, spawnSync } from 'node:child_process';
import { dirname, resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..');

// THE CONTROL RUNS BEFORE THE VERDICT, EVERY TIME. gate_last_green.py's allowlist is the one place where a
// commit that is not the certified sha can still read as gated, and a control that lives in somebody's scratch
// worktree stops proving anything the moment that worktree is gone. It builds its three arms in a throwaway
// repository in under a second, so there is no reason not to run it here: a verdict from an instrument that
// cannot demonstrate it still refuses a source change is a verdict about the instrument, not about the tree.
const selfTest = spawnSync(
  process.env.PYTHON || 'python3',
  [join(REPO, 'apps', 'api', 'scripts', 'gate_last_green.py'), '--self-test'],
  { cwd: REPO, encoding: 'utf8', timeout: 180000 },
);
if (selfTest.status !== 0) {
  console.log(
    'FAIL  the record reader failed its own control, so its answer about this tree is not a measurement: ' +
      `${(selfTest.stdout || selfTest.stderr || '').trim().split('\n').slice(-4).join(' | ')}`,
  );
  process.exit(1);
}

// THE SUBJECT IS PASSED DOWN, NOT RE-DERIVED. The reader below has always judged git HEAD; on a
// pull_request checkout HEAD is the merge commit, and the API arm now asks about JUDGED_SHA - so without this
// argument the two arms would name two different commits in the same row (measured 31 Dec 2026: "no
// certificate for fe8d863..." beside a subject of aa11aa11...). gate_last_green.py takes --sha and defaults to
// HEAD, so a caller that names nothing keeps exactly the behaviour it had.
const readOnce = () =>
  spawnSync(process.env.PYTHON || 'python3', [join(REPO, 'apps', 'api', 'scripts', 'gate_last_green.py'), '--sha', JUDGED.sha], {
    cwd: REPO,
    encoding: 'utf8',
    // THREE MINUTES, NOT ONE, AND THE REASON IS MEASURED. The reader walks up to 400 ancestors to find a
    // certified one with the same apps/api tree, and on 29d780c that walk took over two minutes: the child
    // was killed at 60 s and this row printed `FAIL the API gate's verdict could not be read (spawnSync
    // python3 ETIMEDOUT)` - a red about the instrument on a tree nothing had judged. The walk lists the ref
    // once now instead of once per ancestor, which is the fix; this bound is the second belt, so a slower
    // runner cannot turn "not answered yet" into "the tree is not gated".
    timeout: 180000,
  });

// THE RECORD, READ ONCE. This reader used to wait - bounded, up to ten minutes - for a gate-image run on
// this sha to finish writing the certificate, on the theory that the writer starts with this reader.
//
// It was removed on 28 Dec 2026 for a reason that is not about patience: the wait needed the runs API to
// tell "a run exists and has not finished" from "no run was ever started", and the job that reads this row
// has no token, so the distinction could never be made where it matters. In CI the reader printed
// "NO WRITER the state of the writer could not be read" and took the no-writer path immediately - a
// sentence about the reader's blindness, which is the same defect as a gate that never ran. The pass-arm
// of the wait was therefore unprovable by construction.
//
// What the row said after that removal was only what the record said: no certificate for this sha, and
// none for its parent as a record-only commit. True, tokenless, and naming the sha - and it called a
// certificate that was being written at that moment the same thing as a gate nobody started. Measured on
// 05b8bfac: the register read at 18:42-18:53, the gate's certificate landed at 18:50, and the row was red
// about a tree that was fine.
//
// SO THE WRITER SAYS WHEN IT STARTS, ON THE REF IT ALREADY OWNS. The API gate claims the sha
// (gate-claims/<sha>.claim.txt, naming its run and its own ceiling) before it measures, and the reader
// reads one more file from the ref it already reads. A claim with no certificate is NOT MEASURED, naming
// the run; a claim past its own ceiling with no certificate is red again, because a run that died must not
// leave a row that says "in flight" for ever. No token, no API call, one mechanism keyed the same way.
// THREE STATES, TOLD APART, BECAUSE "NO CERTIFICATE" IS THREE DIFFERENT FACTS.
//
// Quarter d went red on c3a1108 with "no certificate on the record ref names this sha" while the API gate
// for that very sha was still running - and it would have gone red the same way on every fresh push, for
// 43 to 98 minutes, because a certificate is produced by a run that starts after the commit exists. A row
// that is red by construction is a row everyone learns to ignore, which is worse than not having it.
//
// The three states, and only the third is a finding about the tree:
//   IN FLIGHT  a gate run exists for this sha and has not concluded. The row waits, bounded, and then
//              says how long it waited and what it was waiting for. It does not call that "not certified".
//   CERTIFIED  a run exists, concluded, and its certificate names this sha. Pass, naming the certificate.
//   NO RUN     no gate run exists for this sha at all. Fail: that is a push nobody measured.
//
// THE BOUND COMES FROM THE GATE'S OWN HISTORY, and it is stated on the line. Measured 31 Dec 2026 from the
// runs API: the last three completed API gate runs took 43, 53 and 98 minutes. A register quarter cannot
// wait that long - its job ceiling is 45 minutes - so the wait here is deliberately short: long enough to
// catch a run that is about to finish, short enough never to be the reason a quarter times out. When the
// bound expires the row says so in those words and exits NOT MEASURED, which is the truth: the tree has not
// been certified yet, and the certificate is a minute or an hour away.
const WAIT_MINUTES = Number(process.env.API_GATE_WAIT_MINUTES || 2);
const TOKEN = process.env.GITHUB_TOKEN || process.env.GH_TOKEN || '';
const SLUG =
  process.env.GITHUB_REPOSITORY ||
  (() => {
    try {
      const url = execFileSync('git', ['remote', 'get-url', 'origin'], { cwd: REPO, encoding: 'utf8' });
      const m = /github\.com[:/]([^/]+\/[^/.]+)/.exec(url);
      return m ? m[1] : '';
    } catch {
      return '';
    }
  })();
// THE COMMIT THE QUESTION IS ABOUT, AND ON A PULL REQUEST IT IS NOT HEAD.
//
// ci.yml's js job runs this row too, and on a pull_request event HEAD is refs/pull/N/merge - a commit no
// sweep ever certifies. Measured 31 Dec 2026: the row abstains there only because that job has no token
// (exit 78, "the runs API could not be asked (no token)"). The day someone gives it a token, HEAD would ask
// the runs API about a merge commit, find no run, and FAIL "no API gate run exists for <merge sha> at all:
// this push was never measured" - a false red by construction, on a tree that was being measured under its
// own head sha. So the subject is JUDGED_SHA when the caller sets it (the same expression gate-image.yml and
// ci.yml's api-gate-verdict job already use), and HEAD only when nothing names a commit. Every sentence
// that names the subject says which of the two it used.
const JUDGED = (() => {
  const fromEnv = (process.env.JUDGED_SHA || '').trim();
  if (/^[0-9a-f]{40}$/.test(fromEnv)) return { sha: fromEnv, from: 'JUDGED_SHA' };
  try {
    return {
      sha: execFileSync('git', ['rev-parse', 'HEAD'], { cwd: REPO, encoding: 'utf8' }).trim(),
      from: 'HEAD (no JUDGED_SHA was set)',
    };
  } catch {
    return { sha: '', from: 'nothing: no JUDGED_SHA and no git' };
  }
})();

const api = async (path) => {
  const res = await fetch(`https://api.github.com${path}`, {
    headers: {
      authorization: `token ${TOKEN}`,
      accept: 'application/vnd.github+json',
      'user-agent': 'pharmaos-check-api-gate-fresh',
    },
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status}`);
  return res.json();
};

// The gate run for this sha, or null when the API cannot be asked at all. "Cannot be asked" is not "no run
// exists": the caller says which it is.
const gateRunFor = async (sha) => {
  if (!TOKEN || !SLUG || !sha) return { asked: false, why: !TOKEN ? 'no token' : !SLUG ? 'no repo slug' : 'no sha' };
  const data = await api(`/repos/${SLUG}/actions/runs?head_sha=${sha}&per_page=30`);
  const mine = (data.workflow_runs || []).filter((r) => /API gate/i.test(r.name || ''));
  if (!mine.length) return { asked: true, run: null };
  // The newest run is the one that speaks for the sha; an older one cannot certify a later tree.
  return { asked: true, run: mine.sort((a, b) => (a.created_at < b.created_at ? 1 : -1))[0] };
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// HOW LONG THE GATE ACTUALLY TAKES, ASKED RATHER THAN TYPED. This sentence used to read "the gate's own recent
// runs took 43, 53, 98 minutes" from a constant array - a number in an evidence line that nobody measured, and
// one that goes stale within days (instrument-audit question 3 and 7). It is read from the runs the API
// already answers for, and when that call fails the sentence says so instead of inventing a figure.
const recentDurationsNote = async () => {
  try {
    const data = await api(`/repos/${SLUG}/actions/workflows/gate-image.yml/runs?status=completed&per_page=5`);
    const minutes = (data.workflow_runs || [])
      .filter((r) => r.run_started_at && r.updated_at)
      .map((r) => Math.round((new Date(r.updated_at) - new Date(r.run_started_at)) / 60000))
      .filter((m) => m > 0)
      .slice(0, 3);
    if (!minutes.length) return 'The runs API returned no completed runs of that workflow to measure, so no duration is quoted here.';
    return `The last ${minutes.length} completed runs of that workflow took ${minutes.join(', ')} minutes, which no register quarter can wait for;`;
  } catch (error) {
    return `The recent run durations could not be read (${error.message}), so none is quoted here;`;
  }
};

// THE PRECEDENCE, AND IT IS A JUDGEMENT RATHER THAN A FACT, SO IT IS WRITTEN DOWN.
//
//   1. a certificate in the record        -> PASS
//   2. a red verdict in the record        -> RED, even when the runs API could not be asked
//   3. a claim in flight                  -> NOT MEASURED, naming the run
//   4. the runs API                       -> in flight: bounded wait, then 3 or 1; no run: RED
//   5. nothing could be asked             -> NOT MEASURED, saying so
//
// A STATED RED OUTRANKS AN UNASKED QUESTION. A tokenless run used to report a tree whose gate had concluded
// RED as "waiting", because the API arm answered first and the record was read afterwards; the verifier
// found it, and the fix is this order. "Cannot ask" is only the answer when the record is silent.
//
// AND THERE IS ONE DEFINITION OF WHAT A CERTIFICATE IS. It lives in gate_last_green.py (is_green_certificate),
// because that reader is the one the row actually consults for the record - and it used to certify by
// FILENAME alone, so a .green.txt whose body says "verdict: red" passed every row that reads the ref. This
// file no longer re-implements the rules: it reads the python reader's answer and only adds the API arm that
// python cannot reach (it has no token).
let run = readOnce();

if (run.error || run.status === null) {
  console.log(
    `FAIL  the API gate's verdict could not be read (${run.error?.message || 'the check did not run'}); a gate nobody can ask is not a passing gate`,
  );
  process.exit(1);
}

const said = (run.stdout || '').trim();
if (said === '') {
  console.log(
    "NOT RUN  the API gate's verdict script printed nothing (exit " +
      `${run.status}); an empty report is not a verdict, and this tree's gate state is unknown`,
  );
  process.exit(1);
}

let dirty = false;
try {
  dirty = execFileSync('git', ['status', '--porcelain'], { cwd: REPO, encoding: 'utf8' }).trim() !== '';
} catch {
  dirty = false; // no git is not a finding here: the verdict below still names its sha
}
const dirtyNote = dirty
  ? '  [the working tree has uncommitted changes: this verdict is about the commit, not the tree]'
  : '';

// 1 and 3, straight from the reader that owns them.
if (run.status === 0) {
  console.log(`PASS  ${said.replace(/^(GREEN|CARRIED)\s+/, '')}${dirtyNote}`);
  process.exit(0);
}
if (run.status === 78 || /^PENDING\s/.test(said)) {
  console.log(`NOT MEASURED  ${said.replace(/^PENDING\s+/, '')}${dirtyNote}`);
  process.exit(78);
}

// THE RECORD IS SILENT ABOUT THIS SHA when the reader says it found no certificate and no claim - as opposed
// to a verdict it found and did not like. Only the silent case may consult the API; a stated red is a red.
const recordSilent =
  /NO VERDICT FOUND YET|holds no certificate for|not triggered/i.test(said) && !/verdict:\s*red/i.test(said);

if (!recordSilent) {
  // 2. A STATED RED OUTRANKS AN UNASKED QUESTION.
  console.log(`FAIL  ${said.replace(/^(RED|NOT TRIGGERED)\s+/, '')}${dirtyNote}`);
  process.exit(1);
}

// 4 and 5. Ask the runs API, because the record is silent and the question "is a run measuring this sha"
// cannot be answered from the ref.
let gateState;
try {
  gateState = await gateRunFor(JUDGED.sha);
} catch (error) {
  gateState = { asked: false, why: error.message };
}

if (!gateState.asked) {
  console.log(
    `NOT MEASURED  the runs API could not be asked (${gateState.why}), so this row cannot tell "a gate run is in ` +
      `flight" from "no gate run was ever started", for the subject ${JUDGED.sha.slice(0, 12)} (from ${JUDGED.from}). ` +
      `The record says: ${said.slice(0, 300)}${dirtyNote}`,
  );
  process.exit(78);
}

if (!gateState.run) {
  console.log(
    `FAIL  no API gate run exists for ${JUDGED.sha.slice(0, 12)} at all (the subject came from ${JUDGED.from}): ` +
      `this push was never measured, which is the finding. The record says: ${said.slice(0, 300)}${dirtyNote}`,
  );
  process.exit(1);
}

let current = gateState.run;
if (current.status !== 'completed') {
  const deadline = Date.now() + WAIT_MINUTES * 60000;
  while (Date.now() < deadline && current.status !== 'completed') {
    await sleep(15000);
    try {
      current = await api(`/repos/${SLUG}/actions/runs/${current.id}`);
    } catch {
      break;
    }
  }
}

if (current.status !== 'completed') {
  const waited = Math.round((Date.now() - new Date(current.run_started_at || current.created_at).getTime()) / 60000);
  console.log(
    `NOT MEASURED  waited ${WAIT_MINUTES} minute(s) and the API gate had not concluded: run ${current.id} started ` +
      `${current.run_started_at || current.created_at} and is still ${current.status} (${waited} minutes so far). ` +
      `This row is not a red - the certificate is being produced. ${await recentDurationsNote()} re-run this ` +
      `register once run ${current.id} has written its certificate.${dirtyNote}`,
  );
  process.exit(78);
}

// The run concluded while we waited. Re-read the record once: a green certificate may have landed.
const after = readOnce();
const afterSaid = (after.stdout || '').trim();
if (after.status === 0) {
  console.log(
    `PASS  the API gate run ${current.id} concluded ${current.conclusion} and the record now carries its certificate: ` +
      afterSaid.replace(/^(GREEN|CARRIED)\s+/, ''),
  );
  process.exit(0);
}
console.log(
  `FAIL  the API gate run ${current.id} for this sha concluded ${current.conclusion}, and the record has no green ` +
    `certificate for it: ${afterSaid.replace(/^(RED|NOT TRIGGERED)\s+/, '').slice(0, 400)}${dirtyNote}`,
);
process.exit(1);
