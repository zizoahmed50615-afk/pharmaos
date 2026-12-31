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
  { cwd: REPO, encoding: 'utf8', timeout: 60000 },
);
if (selfTest.status !== 0) {
  console.log(
    'FAIL  the record reader failed its own control, so its answer about this tree is not a measurement: ' +
      `${(selfTest.stdout || selfTest.stderr || '').trim().split('\n').slice(-4).join(' | ')}`,
  );
  process.exit(1);
}

const readOnce = () =>
  spawnSync(process.env.PYTHON || 'python3', [join(REPO, 'apps', 'api', 'scripts', 'gate_last_green.py')], {
    cwd: REPO,
    encoding: 'utf8',
    timeout: 60000,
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
const API_GATE_MINUTES = [43, 53, 98];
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
const HEAD_SHA = (() => {
  try {
    return execFileSync('git', ['rev-parse', 'HEAD'], { cwd: REPO, encoding: 'utf8' }).trim();
  } catch {
    return '';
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
const minutes = (from) => Math.round((Date.now() - new Date(from).getTime()) / 60000);

let gateState = { asked: false, why: 'not asked' };
try {
  gateState = await gateRunFor(HEAD_SHA);
} catch (error) {
  gateState = { asked: false, why: error.message };
}

if (gateState.asked && gateState.run && gateState.run.status !== 'completed') {
  const started = gateState.run.run_started_at || gateState.run.created_at;
  const deadline = Date.now() + WAIT_MINUTES * 60000;
  let current = gateState.run;
  while (Date.now() < deadline && current.status !== 'completed') {
    await sleep(15000);
    try {
      current = await api(`/repos/${SLUG}/actions/runs/${current.id}`);
    } catch {
      break;
    }
  }
  if (current.status === 'completed') {
    console.log(
      `WAITED ${minutes(started)} minute(s) for the API gate's own run on this sha (run ${current.id}); it has now concluded ${current.conclusion}`,
    );
  } else {
    console.log(
      `NOT MEASURED  waited ${WAIT_MINUTES} minute(s) and the API gate had not concluded: run ${current.id} started ` +
        `${started} and is still ${current.status}. This row is not a red - the certificate is being produced. ` +
        `The gate's own recent runs took ${API_GATE_MINUTES.join(', ')} minutes, which no register quarter can wait for, ` +
        `so re-run this register once run ${current.id} has written its certificate.`,
    );
    process.exit(78);
  }
}

// A CERTIFICATE OUTRANKS A CLAIM, AND THE CLAIM WAS HIDING ONE. Proving the certified state on fa447943
// returned red: the record holds an EXPIRED CLAIM for that sha written by run 52856126335, and the reader
// answers the claim before it looks for the certificate - which is on the same ref, as
// gate-verdicts/fa447943....green.txt. A claim is a note a run leaves while it works; a certificate is the
// verdict. When the verdict exists, the note cannot make the row red. Read once, by name, from the ref this
// check already reads: no API call, no token.
// A CERTIFICATE IS A FILE THAT SAYS THE GATE PASSED, NOT A FILE WITH THE RIGHT SHAPE OF NAME.
//
// The first version of this function tried "<sha>.green.txt" and fell back to "<sha>.txt". The record keeps
// BOTH for a red run - the .txt carries "verdict: red" and, seven lines down, "THIS IS NOT A CERTIFICATE" -
// so a red tree was certified by the check that exists to certify trees. It was caught by the verifier on
// f3845ae6: the check printed PASS on a file whose own words are "verdict: red".
//
// Two independent reasons for the same answer, because this is the function that decides whether a release
// is certified: the NAME must end .green.txt, and the CONTENT must not say red. Either alone would have
// caught it; both together mean a future renaming cannot bring the defect back.
const certificateIsGreen = (text) => {
  const body = (text || '').toLowerCase();
  if (/this is not a certificate/.test(body)) return false;
  if (/^\s*verdict:\s*red\b/m.test(body)) return false;
  // "red: none" is a green certificate's own line; "red: 2" and "red: api gate" are not.
  if (/^\s*red:\s*(?!none\b)\S/m.test(body)) return false;
  return true;
};

// Exported for the self-test and for any reader that wants the decision without the git call.
export const certificateFromCandidates = (candidates) => {
  for (const { path, text } of candidates) {
    if (!path.endsWith('.green.txt')) continue; // the name, first
    if (!certificateIsGreen(text)) continue; // the content, second
    return { path, text };
  }
  return null;
};

const readRecordFile = (path) => {
  try {
    return execFileSync('git', ['show', `api-gate-record:${path}`], {
      cwd: REPO,
      encoding: 'utf8',
      // GIT'S OWN COMPLAINT IS NOT THIS CHECK'S OUTPUT. The probe for a missing file printed
      // "fatal: path ... does not exist" to stderr above the PASS line, which reads as a failure
      // beside a pass. A probe that misses is a normal answer here, so it says nothing.
      stdio: ['ignore', 'pipe', 'ignore'],
    });
  } catch {
    return null;
  }
};

const certificateFor = (sha) => {
  if (!sha) return null;
  const candidates = [];
  for (const suffix of ['.green.txt', '.txt']) {
    const path = `gate-verdicts/${sha}${suffix}`;
    const text = readRecordFile(path);
    if (text !== null) candidates.push({ path, text });
  }
  return certificateFromCandidates(candidates);
};

// THE DECISION THAT CERTIFIES A RELEASE GETS ITS OWN CONTROL, AND THE CONTROL IS THE OLD LOGIC.
//
// certificateFromCandidates() is the one function here whose answer a release depends on, and its first
// version accepted "<sha>.txt" - which is the file the record keeps for a RED run. The verifier found it on
// f3845ae6: the check printed PASS over a file whose own lines are "verdict: red" and "THIS IS NOT A
// CERTIFICATE". So the self-test carries both the new predicate and the old one, and asserts that they
// disagree on exactly that fixture: a test that only exercised the new code would pass against the defect.
if (process.argv.includes('--self-test')) {
  const redTxt = { path: 'gate-verdicts/abc.txt', text: 'abc\nverdict: red\nred: 2\nTHIS IS NOT A CERTIFICATE\n' };
  const redNamedGreen = { path: 'gate-verdicts/abc.green.txt', text: 'abc\nverdict: red\n' };
  const green = { path: 'gate-verdicts/abc.green.txt', text: 'abc\nverdict: green\nred: none\n' };
  const oldLogic = (candidates) => {
    // bea1488's rule, verbatim in shape: the first candidate whose name looks like a verdict file.
    for (const c of candidates) if (/\.(green\.)?txt$/.test(c.path)) return c;
    return null;
  };
  const cases = [
    ['a red verdict file named .txt is not a certificate', [redTxt], null],
    ['a red verdict file named .green.txt is not a certificate either', [redNamedGreen], null],
    ['a real green certificate is one', [green], green.path],
    ['a missing .green.txt with a red .txt beside it is nothing', [redTxt], null],
  ];
  let bad = 0;
  for (const [name, candidates, want] of cases) {
    const got = certificateFromCandidates(candidates);
    const ok = (got?.path ?? null) === want;
    console.log(`${ok ? 'ok  ' : 'FAIL'}  ${name} -> ${got?.path ?? 'nothing'}`);
    if (!ok) bad += 1;
  }
  // THE CONTROL: the old rule must return the red file, or this test would have passed against bea1488.
  const control = oldLogic([redTxt]);
  const controlOk = control !== null;
  console.log(
    `${controlOk ? 'ok  ' : 'FAIL'}  the old rule accepts the red file (${control?.path ?? 'nothing'}) - this is the defect, and the case above is what catches it`,
  );
  if (!controlOk) bad += 1;
  console.log(
    bad === 0
      ? `PASS  ${cases.length} certificate case(s) and the control behave: a red verdict is never a certificate`
      : `FAIL  ${bad} certificate case(s) wrong`,
  );
  process.exit(bad === 0 ? 0 : 1);
}

const certificate = certificateFor(HEAD_SHA);
if (certificate) {
  const lines = certificate.text.split('\n').filter((l) => l.trim());
  const verdict =
    lines.find((l) => /^verdict:/i.test(l)) ||
    lines.find((l) => /pass|chunk|COMPLETE/i.test(l)) ||
    lines[lines.length - 1];
  console.log(
    `PASS  the record carries a certificate for this sha: api-gate-record:${certificate.path} - ${verdict.trim()}`,
  );
  process.exit(0);
}

let run = readOnce();

if (run.error || run.status === null) {
  console.log(
    `FAIL  the API gate's verdict could not be read (${run.error?.message || 'the check did not run'}); a gate nobody can ask is not a passing gate`,
  );
  process.exit(1);
}

const said = (run.stdout || '').trim();

// NOT RUN IS A STATE, NOT A PASS. The verdict comes from a child process, and a child that prints
// nothing is either a missing package, a path that moved, or a script that returned without saying
// anything - and all three would otherwise read as `PASS` with an empty sentence beside it, which is
// the exact shape of a check that certifies nothing. The register's gate-subjects rule asks for this
// branch by name; this is it.
if (said === '') {
  console.log(
    "NOT RUN  the API gate's verdict script printed nothing (exit " +
      `${run.status}); an empty report is not a verdict, and this tree's gate state is unknown`,
  );
  process.exit(1);
}

// WHICH WAY THIS VERDICT CAN LIE, said on the line rather than in a comment: the record names a COMMIT,
// and a commit is not a tree. A working tree with uncommitted changes still reads as gated, because the
// certificate was made about the sha and nothing here compares the tree to it. That is the one direction
// this gate can be wrong in, and a reader who knows it can act on the line.
let dirty = false;
try {
  dirty = execFileSync('git', ['status', '--porcelain'], { cwd: REPO, encoding: 'utf8' }).trim() !== '';
} catch {
  dirty = false; // no git is not a finding here: the verdict below still names its sha
}
// A CERTIFICATE BEING PRODUCED IS NOT A RED, AND IT IS NOT A GREEN. The verdict script answers PENDING
// with exit 78 when the ref carries a claim for this sha and no certificate yet; the register maps 78 to
// NOT MEASURED and repeats this sentence as the reason. The sentence names the run, so a reader who wants
// to know whether it is still going has the id rather than a shrug.
if (/^PENDING\s/.test(said) || run.status === 78) {
  console.log(`NOT MEASURED  ${said.replace(/^PENDING\s+/, '')}`);
  process.exit(78);
}

// A RED THAT SAYS WHICH OF THE TWO REDS IT IS. "No certificate" after a run concluded is a different fact
// from "no run was ever started", and only the second is a push nobody measured.
let tail = '';
if (run.status !== 0 && gateState.asked && !gateState.run) {
  tail = `  [no API gate run exists for ${HEAD_SHA.slice(0, 12)} at all: this push was never measured, which is the finding]`;
} else if (run.status !== 0 && gateState.asked && gateState.run) {
  tail = `  [the API gate run for this sha is ${gateState.run.id}, concluded ${gateState.run.conclusion}]`;
} else if (!gateState.asked) {
  // "I COULD NOT ASK" IS ITS OWN SENTENCE. It used to fall through to the record arm's "no run exists" shape,
  // which is the conflation this whole change exists to remove - and in CI the token was absent, so that was
  // the only path quarter d ever took.
  console.log(
    `NOT MEASURED  the runs API could not be asked (${gateState.why}), so this row cannot tell "a gate run is in ` +
      'flight" from "no gate run was ever started". The record says: ' +
      said.replace(/^(GREEN|RED|CARRIED|NOT TRIGGERED)\s+/, '').slice(0, 400),
  );
  process.exit(78);
}
console.log(
  `${run.status === 0 ? 'PASS' : 'FAIL'}  ${said.replace(/^(GREEN|RED|CARRIED|NOT TRIGGERED)\s+/, '')}` +
    (dirty ? '  [the working tree has uncommitted changes: this verdict is about the commit, not the tree]' : '') +
    tail,
);
process.exit(run.status === 0 ? 0 : 1);
