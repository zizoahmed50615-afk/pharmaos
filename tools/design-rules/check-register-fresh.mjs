#!/usr/bin/env node
/**
 * tools/design-rules/check-register-fresh.mjs — is the BRANCH TIP certified by the register?
 *
 * WHY THIS EXISTS. On 31 Dec 2026 the register stopped refusing to publish a measurement whose sha had
 * stopped being the tip (design-gates.yml, aggregate-relevance): a record keyed by the sha it measured is
 * true evidence about that sha whether or not the tip has moved, and destroying it left three tips in a row
 * with four green quarters and no record at all (runs 52966778731 f01e5d8, a812a8ad, 53031742851 0cc45b3).
 * The other half of that ruling is this row: the question "may that record certify the CURRENT tip" moved
 * out of the aggregate and into a reader, and until a reader existed the new field was an answer nobody
 * consumed - the same defect one level up.
 *
 * WHAT IT ASKS, AND OF WHOM. The tip, of the branch (asked of GitHub when a token is available, so a run
 * whose own sha has been superseded asks about the tip rather than about itself); and the tip's record, of
 * register-record:register/<tip>.json. Four answers, four sentences, because they need different responses:
 *
 *   PASS           the tip has a record, the record says it was the tip when it was published, and it holds
 *                  rows. That is the only shape that certifies the tip.
 *   FAIL           the record for the tip says was_tip_at_publication=false (it measured the tip and was
 *                  published after the tip moved - so nothing measured the tip while it was the tip), or its
 *                  measured_sha is not the tip (a mis-keyed record), or it holds no rows.
 *   NOT MEASURED   no record exists for the tip yet, or its publication block is absent/unchecked so the
 *                  question cannot be answered. 78, which is not a pass and not a red.
 *   NOT RUN        the ref could not be read at all. A refusal that names the fetch, not a green.
 *
 * WHY IT IS NOT A ROW OF check:all. It reads the register-record ref and asks GitHub for the tip, so it
 * needs a fetched ref and a token; the runner has neither, and a row that ran there would answer "the ref is
 * not in this clone" on every push. It runs as a step of design-gates.yml's register job, and it is declared
 * outside the runner in tools/design-rules/check-gate-manifest.mjs with that reason.
 *
 * Usage:
 *   node tools/design-rules/check-register-fresh.mjs [--tip <40-hex>] [--ref register-record] [--repo .]
 *   node tools/design-rules/check-register-fresh.mjs --plant    # prove the classifier can fail, then pass
 *
 * Exit: 0 PASS, 1 FAIL, 78 NOT MEASURED, 2 bad arguments.
 */
import { execFileSync } from 'node:child_process';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const SHA = /^[0-9a-f]{40}$/;

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i === -1 ? fallback : process.argv[i + 1];
}

// AN UNKNOWN FLAG IS REFUSED, NOT IGNORED. Measured 1 Jan 2027: a verifier typed `--self-test` (the flag its
// sibling reader has) at this file, the flag did not exist, nothing said so, and the row ran the REAL check
// against the live ref and answered NOT MEASURED about the tip. The answer happened to be true; the fact that
// a CLI silently accepts a flag somebody typed is not - it makes the caller believe they exercised one thing
// while they exercised another, and it is how a --self-test gets quoted as evidence for behaviour it never
// ran. So: every argument is checked, an unknown one exits 2 with a sentence naming it and the accepted set,
// and a value-taking flag with no value does the same. --plant and --tip behave exactly as before.
const VALUE_FLAGS = ['--repo', '--ref', '--tip', '--archive'];
const SWITCH_FLAGS = ['--plant'];
const ACCEPTED = '--plant, --tip <40-hex>, --ref <name>, --repo <dir>, --archive <dir>';
const argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i += 1) {
  const token = argv[i];
  if (SWITCH_FLAGS.includes(token)) continue;
  if (VALUE_FLAGS.includes(token)) {
    const value = argv[i + 1];
    if (value === undefined || value.startsWith('--')) {
      console.error(
        `check-register-fresh: ${token} takes a value and none was given. Accepted flags: ${ACCEPTED}`,
      );
      process.exit(2);
    }
    i += 1;
    continue;
  }
  console.error(
    `check-register-fresh: unknown argument ${token === undefined ? '(empty)' : JSON.stringify(token)}. ` +
      `This reader accepts: ${ACCEPTED}. Nothing was measured - an unrecognised flag is refused rather than ` +
      `ignored, because a run that silently drops a flag reports an answer about a different question.`,
  );
  process.exit(2);
}

const repo = arg('--repo', '.');
const ref = arg('--ref', 'register-record');
const explicitTip = arg('--tip');

const git = (args) =>
  execFileSync('git', ['-C', repo, ...args], {
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  }).trim();

const gitQuiet = (args) => {
  try {
    return git(args);
  } catch {
    return null;
  }
};

// THE TIP, ASKED OF GITHUB FIRST. A run's own sha is not the tip the moment the branch moves, and the whole
// point of this row is the difference between the two. --tip and JUDGED_SHA come first so a plant and a
// caller can name the subject explicitly; GITHUB_SHA is the last resort, and it is named as such in the
// sentence when it is used.
function resolveTip() {
  if (explicitTip) return { sha: explicitTip, from: '--tip' };
  if (process.env.JUDGED_SHA) return { sha: process.env.JUDGED_SHA, from: 'JUDGED_SHA' };
  const token = process.env.GH_TOKEN || process.env.GITHUB_TOKEN || '';
  const slug = process.env.GITHUB_REPOSITORY || '';
  const branch = process.env.GITHUB_REF_NAME || '';
  if (token && slug && branch) {
    try {
      const out = execFileSync(
        'gh',
        ['api', `repos/${slug}/git/ref/heads/${branch}`, '--jq', '.object.sha'],
        {
          encoding: 'utf8',
          stdio: ['ignore', 'pipe', 'pipe'],
        },
      ).trim();
      if (SHA.test(out)) return { sha: out, from: `the tip of ${branch}, asked of GitHub` };
    } catch {
      // fall through: a tip nobody could read is answered by the record's own field, and said so below
    }
  }
  if (process.env.GITHUB_SHA && SHA.test(process.env.GITHUB_SHA)) {
    return {
      sha: process.env.GITHUB_SHA,
      from: 'GITHUB_SHA (the tip could not be asked, so this is the run own sha)',
    };
  }
  const head = gitQuiet(['rev-parse', 'HEAD']);
  return {
    sha: head || '',
    from: 'HEAD (the tip could not be asked, so this is the checkout own sha)',
  };
}

// THE CLASSIFIER, IN ONE PLACE, SO THE PLANT AND THE RUN CANNOT DISAGREE. It takes the record body and the
// tip and returns [code, sentence]. Everything about the record is decided here; nothing above it decides.
export function classify(record, tip) {
  if (!record || typeof record !== 'object') {
    return [
      78,
      `the record for ${tip.slice(0, 12)} does not parse, so whether it certifies the tip cannot be answered`,
    ];
  }
  const rows = Array.isArray(record.steps) ? record.steps : [];
  if (rows.length === 0) {
    return [
      1,
      `the record for ${tip.slice(0, 12)} holds no rows: a register that measured nothing cannot certify a tip`,
    ];
  }
  const pub = record.publication;
  if (!pub || typeof pub !== 'object') {
    return [
      78,
      `the record for ${tip.slice(0, 12)} carries no publication block (it was written before 31 Dec 2026, when the ` +
        `aggregate still refused to publish a superseded measurement), so whether it was the tip cannot be answered`,
    ];
  }
  const measured = String(pub.measured_sha || '');
  if (measured !== tip) {
    return [
      1,
      `the record keyed by ${tip.slice(0, 12)} says it measured ${measured.slice(0, 12) || 'no stated sha'}: the file ` +
        `names one commit and the tip is another, so nothing here certifies the tip`,
    ];
  }
  // TYPED ON NEW RECORDS, SPELLED ON OLD ONES, AND THE READER TAKES BOTH (2 Jan 2027). The record used to carry
  // was_tip_at_publication as the STRING "true"/"false"/"unchecked", so a reader comparing to boolean false - or
  // to the absence of the field - got the wrong answer in both cases. The publisher now writes a boolean, or
  // null when the tip could not be read. The twelve records already on the ref were written the old way and
  // must not become unreadable, so the normalisation lives here, once, and every branch below reads the
  // normalised value rather than the raw field.
  const triState = (value) => {
    if (typeof value === 'boolean') return value;
    if (value === 'true') return true;
    if (value === 'false') return false;
    return null;
  };
  const wasTip = triState(pub.was_tip_at_publication);
  if (wasTip === false) {
    return [
      1,
      `the record for ${tip.slice(0, 12)} was published when the tip was ${String(pub.tip_at_publication || 'another commit').slice(0, 12)} ` +
        `(was_tip_at_publication=false): this sha was measured, and nothing measured it while it was the tip`,
    ];
  }
  if (wasTip !== true) {
    const shown =
      pub.was_tip_at_publication === undefined
        ? 'nothing'
        : JSON.stringify(pub.was_tip_at_publication);
    return [
      78,
      `the record for ${tip.slice(0, 12)} says was_tip_at_publication=${shown}: the tip could not be read when it ` +
        `was published, so this row cannot certify the tip from it`,
    ];
  }
  return [
    0,
    `the tip ${tip.slice(0, 12)} has a register record, published while it was the tip, over ${rows.length} row(s)`,
  ];
}

const PLANT_RECORD = { steps: [{ step: 'check:money', code: 0 }] };
const plantCases = [
  [
    'a record published while its sha was the tip: PASS',
    PLANT_RECORD,
    {
      ...PLANT_RECORD,
      publication: { measured_sha: 'a'.repeat(40), was_tip_at_publication: 'true' },
    },
    'a'.repeat(40),
    0,
  ],
  [
    'the same record, published after the tip moved: FAIL',
    PLANT_RECORD,
    {
      ...PLANT_RECORD,
      publication: {
        measured_sha: 'a'.repeat(40),
        was_tip_at_publication: 'false',
        tip_at_publication: 'b'.repeat(40),
      },
    },
    'a'.repeat(40),
    1,
  ],
  [
    'a record keyed by one sha that measured another: FAIL',
    PLANT_RECORD,
    {
      ...PLANT_RECORD,
      publication: { measured_sha: 'b'.repeat(40), was_tip_at_publication: 'true' },
    },
    'a'.repeat(40),
    1,
  ],
  [
    'the tip could not be read at publication: NOT MEASURED',
    PLANT_RECORD,
    {
      ...PLANT_RECORD,
      publication: { measured_sha: 'a'.repeat(40), was_tip_at_publication: 'unchecked' },
    },
    'a'.repeat(40),
    78,
  ],
  [
    'a record with no publication block: NOT MEASURED',
    PLANT_RECORD,
    { ...PLANT_RECORD },
    'a'.repeat(40),
    78,
  ],
  [
    'a record with no rows: FAIL',
    { steps: [] },
    { steps: [], publication: { measured_sha: 'a'.repeat(40), was_tip_at_publication: 'true' } },
    'a'.repeat(40),
    1,
  ],
  // THE SAME THREE ANSWERS IN THE TYPE THE PUBLISHER WRITES NOW (2 Jan 2027). The spelled cases above stay
  // because the twelve records on the ref are spelled; these are the shapes a reader will meet next.
  [
    'typed: published while it was the tip: PASS',
    PLANT_RECORD,
    {
      ...PLANT_RECORD,
      publication: { measured_sha: 'a'.repeat(40), was_tip_at_publication: true },
    },
    'a'.repeat(40),
    0,
  ],
  [
    'typed: published after the tip moved: FAIL',
    PLANT_RECORD,
    {
      ...PLANT_RECORD,
      publication: {
        measured_sha: 'a'.repeat(40),
        was_tip_at_publication: false,
        tip_at_publication: 'b'.repeat(40),
      },
    },
    'a'.repeat(40),
    1,
  ],
  [
    'typed: the tip could not be read at publication: NOT MEASURED',
    PLANT_RECORD,
    {
      ...PLANT_RECORD,
      publication: { measured_sha: 'a'.repeat(40), was_tip_at_publication: null },
    },
    'a'.repeat(40),
    78,
  ],
];

if (process.argv.includes('--plant')) {
  let failed = 0;
  for (const [name, , record, tip, want] of plantCases) {
    const [got, sentence] = classify(record, tip);
    const ok = got === want;
    if (!ok) failed += 1;
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}  (exit ${got}, wanted ${want}) - ${sentence}`);
  }
  console.log(
    failed === 0
      ? `PLANT PASS  ${plantCases.length} arms, each classified where it should be`
      : `PLANT FAIL  ${failed} arm(s)`,
  );
  process.exit(failed === 0 ? 0 : 1);
}

// THE ARCHIVE MUST STAY READABLE. A type change is a change to a file format, and the twelve records already
// published are in the old one. This flag classifies every record in a directory against the sha in its
// filename, so "they still parse" is an observation over the real files rather than a hope about the reader.
const archiveAt = process.argv.indexOf('--archive');
if (archiveAt !== -1) {
  const dir = argv[argv.indexOf('--archive') + 1];
  if (!dir) {
    console.log('--archive needs a directory of <sha>.json records');
    process.exit(2);
  }
  let files = [];
  try {
    files = readdirSync(dir)
      .filter((f) => f.endsWith('.json'))
      .sort();
  } catch (error) {
    console.log(`NOT RUN  ${dir} cannot be read (${error.message})`);
    process.exit(1);
  }
  if (files.length === 0) {
    console.log(`NOT RUN  ${dir} holds no *.json records, so there is nothing to prove readable`);
    process.exit(1);
  }
  let bad = 0;
  const seen = new Map();
  for (const file of files) {
    const sha = file.replace(/\.json$/, '');
    let record = null;
    let parsed = true;
    try {
      record = JSON.parse(readFileSync(join(dir, file), 'utf8'));
    } catch {
      parsed = false;
    }
    if (!parsed) {
      bad += 1;
      console.log(`UNREADABLE  ${file} does not parse`);
      continue;
    }
    const [code, sentence] = classify(record, sha);
    if (![0, 1, 78].includes(code)) bad += 1;
    seen.set(code, (seen.get(code) ?? 0) + 1);
    console.log(
      `${code === 0 ? 'PASS' : code === 1 ? 'FAIL' : 'NOT MEASURED'}  ${file.slice(0, 16)}  ${sentence}`,
    );
  }
  const tally = [...seen.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([code, n]) => `${code} x ${n}`)
    .join(', ');
  console.log(`ARCHIVE ${files.length} record(s) read, every one parsed and classified (${tally})`);
  process.exit(bad === 0 ? 0 : 1);
}

const tip = resolveTip();
if (!SHA.test(tip.sha)) {
  console.log(
    `NOT RUN  no tip could be resolved (--tip, JUDGED_SHA, the GitHub ref API and HEAD all failed), so there is nothing to ask the register about`,
  );
  process.exit(1);
}

// THE REF IS THE ONLY SOURCE. A reader that falls back to a branch copy would certify from a file that has
// not been written since the register moved to the ref, which is the failure this repository has already
// paid for twice on api-gate-record.
if (gitQuiet(['rev-parse', '--verify', '--quiet', `refs/heads/${ref}`]) === null) {
  console.log(
    `NOT RUN  the ref ${ref} is not in this clone, so the register cannot be read at all. Fetch it by name: ` +
      `git fetch --no-tags origin +refs/heads/${ref}:refs/heads/${ref}`,
  );
  process.exit(1);
}

const path = `register/${tip.sha}.json`;
const body = gitQuiet(['show', `${ref}:${path}`]);
if (body === null) {
  console.log(
    `NOT MEASURED  ${ref} holds no ${path}: the tip ${tip.sha.slice(0, 12)} (from ${tip.from}) has no register record yet. ` +
      `Since 31 Dec 2026 a superseded run publishes its measurement too, so the record arrives when the run that measured ` +
      `this sha finishes its aggregate - re-run this row after it has`,
  );
  process.exit(78);
}

let record;
try {
  record = JSON.parse(body);
} catch {
  record = null;
}
const [code, sentence] = classify(record, tip.sha);
const label = code === 0 ? 'PASS' : code === 78 ? 'NOT MEASURED' : 'FAIL';
console.log(`${label}  ${sentence}  [${ref}:${path}; tip from ${tip.from}]`);
process.exit(code);
