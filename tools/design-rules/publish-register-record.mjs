#!/usr/bin/env node
/**
 * tools/design-rules/publish-register-record.mjs — the register's row table, in git, keyed by sha.
 *
 * WHY THIS EXISTS. The register can say "92 ran, 92 green" about a sha and, three days later, cannot
 * name one of the 92. The four quarter records are uploaded as artifacts with a retention window, and
 * the merged record is written to the runner's /tmp, which dies with the job. Everything else in this
 * repository that a reader has to be able to check a month later lives on a ref keyed by sha - the API
 * gate's certificate, the release record, the contrast record. The register's own evidence did not.
 * Part 0's done-condition is "the design register's four quarters green, no not-measured rows", and a
 * sentence nobody can check against a named row is a claim, not evidence.
 *
 * WHAT IT WRITES. Two files per sha on the ref, never overwriting another sha's:
 *   register/<sha>.json  the merged record, verbatim, exactly what check:register --merge-out wrote
 *   register/<sha>.md    the row table: every row, its verdict, its first line, the counts, and the
 *                        sha256 of the sorted green row names (the digest check:register prints)
 *
 * WHY A REF AND NOT A COMMIT ON THE BRANCH. A record commit on top of the sha it certifies moves the
 * tip away from the tree the record is about - the loop the API gate's certificate escaped the same
 * way. The ref is an archive of records, not a slot for the newest one: publishing a second sha adds
 * files to it and leaves the first sha's files where they are.
 *
 * THE REFUSALS ARE THE POINT, and they are the shapes that have already destroyed evidence in this
 * repository (30 Dec 2026, api-gate-record, twice): a ref that cannot be READ must never be treated as
 * an EMPTY ref, because the commit built on that mistake replaces the archive. So:
 *   - a fetch that fails while the remote HAS the ref is a refusal, never an empty start;
 *   - an empty start is taken only when `git ls-remote` confirms the ref does not exist;
 *   - the push is `--force-with-lease` against the parent this process read, so a concurrent writer
 *     makes this one fail rather than lose theirs;
 *   - a record that is missing, empty or unparseable is exit 78 (not measured), never a green publish.
 *
 * Usage:
 *   node tools/design-rules/publish-register-record.mjs --record <file> --sha <40-hex> [--ref register-record]
 *                                                        [--repo <dir>] [--check]
 *   --check   print the files it would write and the commit it would build; write and push nothing.
 *
 * Exit: 0 published or already published, 1 refused (unreadable ref, lease refused, push refused),
 * 2 bad arguments, 78 nothing to publish (missing or empty record).
 */
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { bucketOf } from './register-rows.mjs';

const SHA = /^[0-9a-f]{40}$/;

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i === -1 ? fallback : process.argv[i + 1];
}

// --self-test: THE PROOF THAT PUBLISHING DOES NOT TOUCH THE CLONE IT PUBLISHES FROM.
//
// The defect this replaced was invisible from inside the publisher: read-tree/update-index/write-tree act on
// GIT_INDEX_FILE, and with no override that is the calling clone's index. So the probe is a clone in a known
// dirty state, a publish run against it, and the two facts a caller cares about - `git status --porcelain` and
// HEAD - read before and after. It also reads the tree the run would commit and requires exactly the two
// record paths, which is the leak-in half of the same defect.
if (process.argv.includes('--self-test')) {
  const { execFileSync: run } = await import('node:child_process');
  const base = mkdtempSync(join(tmpdir(), 'publish-selftest-'));
  const origin = join(base, 'origin.git');
  const work = join(base, 'work');
  const g = (cwd, args) => run('git', ['-C', cwd, ...args], { encoding: 'utf8' }).trim();
  let failures = 0;
  const check = (name, ok, detail = '') => {
    if (!ok) failures += 1;
    console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${name}${detail ? ` - ${detail}` : ''}`);
  };
  try {
    run('git', ['init', '--quiet', '--bare', origin], { encoding: 'utf8' });
    run('git', ['clone', '--quiet', origin, work], { encoding: 'utf8' });
    g(work, ['config', 'user.email', 'selftest@example.invalid']);
    g(work, ['config', 'user.name', 'selftest']);
    writeFileSync(join(work, 'tracked.txt'), 'committed\n');
    g(work, ['add', 'tracked.txt']);
    g(work, ['commit', '--quiet', '-m', 'the tree the clone starts from']);
    g(work, ['push', '--quiet', 'origin', 'HEAD:refs/heads/main']);
    // A DIRTY CLONE, IN ALL THREE STATES A REAL ONE CAN BE IN: an unstaged edit, a staged new file, and an
    // untracked one. If the publisher touches the index, the staged file is what it destroys first.
    writeFileSync(join(work, 'tracked.txt'), 'edited, not staged\n');
    writeFileSync(join(work, 'staged.txt'), 'staged, not committed\n');
    g(work, ['add', 'staged.txt']);
    writeFileSync(join(work, 'untracked.txt'), 'untracked\n');
    const statusBefore = g(work, ['status', '--porcelain']);
    const headBefore = g(work, ['rev-parse', 'HEAD']);
    const record = join(base, 'record.json');
    writeFileSync(
      record,
      JSON.stringify({
        commit: 'a'.repeat(40),
        started_at: '2027-01-01T00:00:00Z',
        finished_at: '2027-01-01T00:01:00Z',
        steps: [{ step: 'check:skills', status: 'pass', first_line: 'PASS  skills: 36 skill file(s)' }],
      }),
    );
    const out = run(process.execPath, [
      fileURLToPath(import.meta.url),
      '--repo', work,
      '--record', record,
      '--sha', 'b'.repeat(40),
      '--check',
    ], { encoding: 'utf8' });
    const statusAfter = g(work, ['status', '--porcelain']);
    const headAfter = g(work, ['rev-parse', 'HEAD']);
    check('the caller\'s working tree is unchanged', statusBefore === statusAfter, `${statusBefore.split('\n').length} line(s) before, ${statusAfter.split('\n').length} after`);
    check('the caller\'s HEAD is unchanged', headBefore === headAfter, `${headBefore.slice(0, 8)} before, ${headAfter.slice(0, 8)} after`);
    check('the staged file is still staged', g(work, ['diff', '--cached', '--name-only']).includes('staged.txt'));
    const commit = /would commit ([0-9a-f]{40})/.exec(out)?.[1];
    check('the run said which commit it would publish', Boolean(commit), commit ? commit.slice(0, 8) : 'no line found');
    if (commit) {
      const paths = g(work, ['ls-tree', '-r', '--name-only', commit]).split('\n').filter(Boolean).sort();
      check(
        'the record tree carries exactly the two record paths',
        paths.length === 2 && paths.every((p) => p.startsWith('register/')),
        paths.join(', '),
      );
      let exists = true;
      try {
        g(work, ['cat-file', '-e', `${commit}^{commit}`]);
      } catch {
        exists = false;
      }
      check('the commit the run would publish exists in the clone', exists, commit.slice(0, 8));
    }
    // THE ARM THAT WOULD HAVE CAUGHT THE 2 JAN DEFECT: a SECOND record on a ref that already carries one.
    // The old check demanded exactly the two record paths, which is only true on an empty ref, so this arm
    // is the difference between "the publisher works" and "the publisher works once".
    run(process.execPath, [
      fileURLToPath(import.meta.url), '--repo', work, '--record', record, '--sha', 'b'.repeat(40),
    ], { encoding: 'utf8' });
    const second = run(process.execPath, [
      fileURLToPath(import.meta.url), '--repo', work, '--record', record, '--sha', 'c'.repeat(40), '--check',
    ], { encoding: 'utf8' });
    const secondCommit = /would commit ([0-9a-f]{40})/.exec(second)?.[1];
    check('a second record on a non-empty ref is published, not refused', Boolean(secondCommit), secondCommit ? secondCommit.slice(0, 8) : second.trim().slice(0, 120));
    if (secondCommit) {
      const paths = g(work, ['ls-tree', '-r', '--name-only', secondCommit]).split('\n').filter(Boolean).sort();
      check('the second record carries the archive plus its own two paths', paths.length === 4, `${paths.length} path(s)`);
    }
    // AND THE REFUSAL STILL HAS ITS TEETH. Both directions on the comparator the check calls, so an
    // unexpected path is named rather than asserted, and a missing one is named too.
    const refuseExtra = compareTreePaths(
      ['register/a.json', 'register/a.md', 'register/b.json', 'register/stale.json'],
      ['register/a.json', 'register/a.md'],
      ['register/b.json'],
    );
    check('a stale path outside parent-plus-record refuses', !refuseExtra.ok, refuseExtra.ok ? 'it passed' : `named ${refuseExtra.unexpected.join(', ')}`);
    check('the refusal names the stale path', refuseExtra.unexpected.join(',') === 'register/stale.json', refuseExtra.unexpected.join(','));
    const refuseMissing = compareTreePaths(
      ['register/a.json', 'register/a.md', 'register/b.json'],
      ['register/a.json', 'register/a.md'],
      ['register/b.json', 'register/b.md'],
    );
    check('a missing record path refuses', !refuseMissing.ok, refuseMissing.ok ? 'it passed' : `named ${refuseMissing.missing.join(', ')}`);
    check('the refusal names the missing path', refuseMissing.missing.join(',') === 'register/b.md', refuseMissing.missing.join(','));
  } finally {
    rmSync(base, { recursive: true, force: true });
  }
  console.log(failures === 0 ? 'self-test passed: publishing leaves the caller\'s clone exactly as it found it' : `self-test FAILED on ${failures} case(s)`);
  process.exit(failures === 0 ? 0 : 1);
}

const recordPath = arg('--record');
const sha = arg('--sha');
const ref = arg('--ref', 'register-record');
const repo = arg('--repo', '.');
const checkOnly = process.argv.includes('--check');
// REPUBLISHING IS A CORRECTION, NOT A RETRY. On 31 Dec 2026 this publisher wrote a record for 1dcde37d
// that said "2 row(s) did not pass" while the verdict that produced it exited 0 with "0 not PASS" - the
// publisher had its own copy of the classification and did not consult the environment declaration. The
// record is the durable half of that run, so it has to be corrected rather than superseded by a later sha:
// the baseline is declared on that sha. --republish allows exactly one thing the default refuses - rewriting
// THE SAME SHA'S OWN record when the content differs - and says so in the commit message.
const republish = process.argv.includes('--republish');

if (!recordPath || !sha) {
  console.error('publish-register-record: --record and --sha are required');
  process.exit(2);
}
if (!SHA.test(sha)) {
  console.error(`publish-register-record: --sha takes a 40-character lowercase commit, not "${sha}"`);
  process.exit(2);
}

// A RECORD THAT IS NOT THERE IS NOT AN EMPTY RECORD. 78 is this tree's "not measured", and a publish
// that reported success for a file it never read is the defect class this whole file is about.
if (!existsSync(recordPath)) {
  console.error(
    `publish-register-record: NOT MEASURED - no record at ${recordPath}. Nothing to publish, and a ref that is written from nothing is a claim about a run that did not happen`,
  );
  process.exit(78);
}
let record;
try {
  record = JSON.parse(readFileSync(recordPath, 'utf8'));
} catch (error) {
  console.error(`publish-register-record: NOT MEASURED - the record at ${recordPath} does not parse: ${error.message}`);
  process.exit(78);
}
const rows = Array.isArray(record.steps) ? record.steps : [];
if (rows.length === 0) {
  console.error(
    `publish-register-record: NOT MEASURED - the record at ${recordPath} holds no rows. A register with no rows measured nothing, and publishing it would put a green-looking file on the ref`,
  );
  process.exit(78);
}

// THE VERDICT PER ROW COMES FROM THE SAME MODULE THE AGGREGATE USES. This file had its own copy, and on
// 31 December 2026 the copy disagreed with the verdict that wrote the record: the aggregate excluded the
// four rows declared measurable only in `local` and exited 0, while this publisher mapped their 78 and 69
// to NOT MEASURED and ABSTAINED and wrote "2 row(s) did not pass" into the durable file. The durable one
// was wrong, and it is the one a reader a month from now fetches. So the rule is imported, not repeated.
const judged = rows.map((row) => {
  const bucket = bucketOf(row);
  return { row, verdict: bucket.label, reason: bucket.reason };
});
const green = judged.filter((r) => r.verdict === 'PASS').map((r) => String(r.row.step)).sort();
const digest = createHash('sha256').update(green.join('\n')).digest('hex');
const counts = judged.reduce((acc, r) => ({ ...acc, [r.verdict]: (acc[r.verdict] ?? 0) + 1 }), {});
const countLine = Object.entries(counts)
  .map(([k, v]) => `${v} ${k}`)
  .join(', ');
const reds = judged.filter((r) => !['PASS', 'ABSTAINED', 'NOT MEASURABLE HERE'].includes(r.verdict));

const escapeCell = (text) =>
  String(text ?? '')
    .replace(/\s+/g, ' ')
    .replace(/\|/g, '\\|')
    .slice(0, 160);

const table = [
  `# The register's row table for \`${sha}\``,
  '',
  `Written by \`tools/design-rules/publish-register-record.mjs\` from the merged record the four quarter`,
  `jobs produced. The record itself is beside this file as \`register/${sha}.json\`.`,
  '',
  `- rows: **${rows.length}** (${countLine || 'no verdicts'})`,
  `- sha256 of the sorted green row names: \`${digest}\``,
  `- commit the register measured: \`${record.commit ?? 'not stated in the record'}\``,
  `- started ${record.started_at ?? 'not stated'} / finished ${record.finished_at ?? 'not stated'}`,
  `- excluded as aggregates: ${(record.excluded ?? []).join(', ') || 'none'}`,
  '',
  reds.length === 0
    ? 'Every row passed or declared itself not applicable.'
    : `**${reds.length} row(s) did not pass**: ${reds.map((r) => r.row.step).join(', ')}.`,
  '',
  // THE MEASURED COLUMN IS THE POINT OF THE RECORD. A row's verdict says it passed; this says what it counted,
  // when it counted anything. The per-state numbers travel in the JSON beside this file, because a table cell is
  // the wrong place for twenty of them - and a row that printed no number shows an empty cell rather than a
  // zero, because zero is a measurement and absence is not.
  '| row | verdict | measured | first line |',
  '| --- | --- | --- | --- |',
  ...judged.map((r) => {
    const m = r.row.measured;
    const measured = m
      ? escapeCell(`${m.value}${m.of !== null && m.of !== undefined ? ` of ${m.of}` : ''}`)
      : '';
    return `| \`${escapeCell(r.row.step)}\` | ${r.verdict} | ${measured} | ${escapeCell(r.row.first_line)} |`;
  }),
  '',
].join('\n');

const dir = mkdtempSync(join(tmpdir(), 'register-record-'));
mkdirSync(join(dir, 'register'), { recursive: true });
const jsonOut = join(dir, 'register', `${sha}.json`);
const mdOut = join(dir, 'register', `${sha}.md`);
writeFileSync(jsonOut, readFileSync(recordPath));
writeFileSync(mdOut, table);
const jsonRel = `register/${sha}.json`;
const mdRel = `register/${sha}.md`;

const git = (args, options = {}) =>
  execFileSync('git', ['-C', repo, ...args], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], ...options }).trim();

// READ THE REF, AND TREAT "I CANNOT READ IT" AS A REFUSAL. This is the line that has already deleted
// api-gate-record twice in this repository: a failed fetch swallowed into `|| true`, then a record
// commit built on HEAD, then a force-push over the archive.
function readParent() {
  try {
    git(['fetch', '--no-tags', 'origin', `+refs/heads/${ref}:refs/remotes/origin/${ref}`]);
  } catch (error) {
    const said = String(error.stderr ?? error.message ?? '').trim().split('\n').slice(-1)[0];
    let exists = false;
    try {
      git(['ls-remote', '--exit-code', '--heads', 'origin', `refs/heads/${ref}`]);
      exists = true;
    } catch {
      exists = false;
    }
    if (exists) {
      console.error(
        `publish-register-record: REFUSING - refs/heads/${ref} exists on the remote but this checkout could not fetch it, so publishing now would build a commit on nothing and force it over the archive. git said: ${said}`,
      );
      process.exit(1);
    }
    console.log(`refs/heads/${ref} does not exist on the remote yet, so this is its first record: the commit starts from an empty tree`);
    return '';
  }
  try {
    return git(['rev-parse', '--verify', '--quiet', `refs/remotes/origin/${ref}`]);
  } catch {
    return '';
  }
}

// THE RECORD COMMIT IS BUILT ON A PRIVATE INDEX, NOT ON THE CALLER'S.
//
// read-tree / update-index / write-tree all act on GIT_INDEX_FILE, which defaults to the calling clone's
// index. So every publish left that clone's index and HEAD describing a register-record tree: on 31 Dec 2026
// run #27 did `git add docs/BASELINE.md && git commit` on top of a poisoned index and produced a commit
// carrying three files and 781,404 deletions against main - a commit that would have emptied the repository,
// and GitHub called it mergeable=true. The publisher never needed the caller's index: it needs a scratch one
// for the length of one function.
//
// The scratch file is in a temp directory of its own, it is passed through GIT_INDEX_FILE on every call that
// touches the index, and it is removed afterwards. commit-tree does not read an index at all.
// THE TREE THIS RUN PUBLISHES IS THE ARCHIVE PLUS THIS RECORD, AND THE ARCHIVE IS NOT EMPTY. The check
// below used to demand that the new tree carry EXACTLY the two record paths, which is true only when the
// ref is empty - so from the moment the ref held its first record it refused every publish after it, and
// it refused the correct input with a message blaming "the caller's tree" for paths that were the
// archive's own records (measured 2 Jan 2027: the ref carried 18 paths, 18 + 2 = the 20 in the refusal).
// What must hold is: listed === parent's paths UNION {this record's two}. Anything outside that is a stale
// entry, a parent read from the wrong place or a reintroduced shared index, and it still refuses - and it
// now names the paths it did not expect instead of asserting a cause it cannot see.
export function compareTreePaths(listed, parentPaths, want) {
  const expected = new Set([...parentPaths, ...want]);
  const unexpected = listed.filter((p) => !expected.has(p)).sort();
  const missing = [...expected].filter((p) => !listed.includes(p)).sort();
  return { ok: unexpected.length === 0 && missing.length === 0, unexpected, missing };
}

function buildCommit(parent) {
  const blobJson = git(['hash-object', '-w', jsonOut]);
  const blobMd = git(['hash-object', '-w', mdOut]);
  const indexDir = mkdtempSync(join(tmpdir(), 'register-index-'));
  const indexFile = join(indexDir, 'index');
  const onIndex = { env: { ...process.env, GIT_INDEX_FILE: indexFile } };
  let tree;
  try {
    if (parent) git(['read-tree', parent], onIndex);
    else git(['read-tree', '--empty'], onIndex);
    git(['update-index', '--add', '--cacheinfo', `100644,${blobJson},${jsonRel}`], onIndex);
    git(['update-index', '--add', '--cacheinfo', `100644,${blobMd},${mdRel}`], onIndex);
    // WRITE-TREE READS THE INDEX, SO IT HAPPENS BEFORE THE SCRATCH FILE IS REMOVED. It is inside the try for
    // the same reason: a failure here must not leave the temp directory behind.
    tree = git(['write-tree'], onIndex);
  } finally {
    rmSync(indexDir, { recursive: true, force: true });
  }
  // A PRIVATE INDEX STOPS THE LEAK OUT; THIS STOPS THE LEAK IN. If the tree this run would publish carries
  // anything but the two record paths, then whatever produced it was not the two hash-object blobs above -
  // a stale entry, a parent read from the wrong place, or a future edit that reintroduces the shared index.
  // Refused rather than published, because the ref is the durable half of the evidence.
  const listed = git(['ls-tree', '-r', '--name-only', tree])
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .sort();
  const want = [jsonRel, mdRel];
  const parentPaths = parent
    ? git(['ls-tree', '-r', '--name-only', parent])
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean)
    : [];
  const verdict = compareTreePaths(listed, parentPaths, want);
  if (!verdict.ok) {
    const parts = [];
    if (verdict.unexpected.length) {
      parts.push(`it carries ${verdict.unexpected.length} path(s) this commit does not add (${verdict.unexpected.slice(0, 5).join(', ')}${verdict.unexpected.length > 5 ? ', ...' : ''})`);
    }
    if (verdict.missing.length) {
      parts.push(`it is missing ${verdict.missing.length} path(s) this commit was meant to add (${verdict.missing.join(', ')})`);
    }
    console.error(
      `publish-register-record: REFUSING - the tree for ${sha.slice(0, 8)} should be the ${parentPaths.length} ` +
        `path(s) already on ${ref} plus ${want.join(' and ')}, and ${parts.join('; ')}. Nothing was pushed: ` +
        'a record commit that carries anything else is the defect the private index was written to remove.',
    );
    process.exit(1);
  }
  const message = republish && parent
    ? `chore(gates): correct the register's row table for ${sha.slice(0, 8)} - the publisher classifies with the aggregate's rule now`
    : `chore(gates): the register's row table for ${sha.slice(0, 8)}`;
  const who = ['-c', 'user.name=register-record[bot]', '-c', 'user.email=register-record@users.noreply.github.com'];
  return parent
    ? git([...who, 'commit-tree', tree, '-p', parent, '-m', message])
    : git([...who, 'commit-tree', tree, '-m', message]);
}

const parent = readParent();
if (parent) {
  let published = false;
  try {
    git(['cat-file', '-e', `${parent}:${jsonRel}`]);
    published = true;
  } catch {
    published = false;
  }
  if (published) {
    const existing = git(['cat-file', '-p', `${parent}:${jsonRel}`]);
    if (existing === jsonOut) {
      console.log(`refs/heads/${ref} already carries ${jsonRel} at ${parent.slice(0, 8)}, and its content is identical to what this run would write: nothing to add`);
      process.exit(0);
    }
    if (!republish) {
      console.log(`refs/heads/${ref} already carries ${jsonRel} at ${parent.slice(0, 8)}: this sha's record is published, so this run has nothing to add (pass --republish to correct it in place)`);
      process.exit(0);
    }
    let oldRows = '?';
    let oldPass = '?';
    try {
      const oldRecord = JSON.parse(existing);
      oldRows = (oldRecord.steps ?? []).length;
      oldPass = (oldRecord.steps ?? []).filter((row) => bucketOf(row).label === 'PASS').length;
    } catch {
      // an unparsable published record is exactly the case a correction exists for
    }
    console.log(
      `REPUBLISHING ${jsonRel} on ${ref}: the published record said ${oldRows} rows / ${oldPass} pass; this run writes ${rows.length} rows / ${green.length} pass. Same sha, corrected classification, commit message names why.`,
    );
  }
}

const commit = buildCommit(parent);

if (checkOnly) {
  console.log(`would write ${jsonRel} and ${mdRel}`);
  console.log(`would commit ${commit} on ${parent || 'an empty tree'} and push to refs/heads/${ref}`);
  console.log(`rows: ${rows.length} (${countLine || 'no verdicts'}); digest ${digest}`);
  process.exit(0);
}

try {
  // --no-verify: this is not a person pushing a tree. The repository's pre-push hook runs the
  // register's cheap gates and refuses when they cannot run, and on a runner without node_modules or
  // the Python toolchain they cannot - measured 30 Dec 2026 on the release record, where the hook
  // refused the record push itself. Named here rather than hidden in an environment variable.
  git(['push', '--no-verify', `--force-with-lease=refs/heads/${ref}:${parent}`, 'origin', `${commit}:refs/heads/${ref}`]);
} catch (error) {
  const said = String(error.stderr ?? error.message ?? '').trim();
  if (/stale info|failed to push some refs|\[rejected\]/.test(said)) {
    console.error(
      `publish-register-record: REFUSING - the lease on refs/heads/${ref} was refused, which means another run published a record after this one read the ref. Nothing was overwritten. git said: ${said.split('\n').slice(-1)[0]}`,
    );
    process.exit(1);
  }
  console.error(`publish-register-record: the push to refs/heads/${ref} failed. git said: ${said}`);
  process.exit(1);
}

console.log(
  `published ${jsonRel} and ${mdRel} to refs/heads/${ref} at ${commit} (parent ${parent ? parent.slice(0, 8) : 'none, first record'})`,
);
console.log(`rows: ${rows.length} (${countLine || 'no verdicts'}); sha256 of the sorted green row names ${digest}`);
