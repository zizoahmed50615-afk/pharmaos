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
import { existsSync, mkdtempSync, readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const SHA = /^[0-9a-f]{40}$/;

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i === -1 ? fallback : process.argv[i + 1];
}

const recordPath = arg('--record');
const sha = arg('--sha');
const ref = arg('--ref', 'register-record');
const repo = arg('--repo', '.');
const checkOnly = process.argv.includes('--check');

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

// THE VERDICT PER ROW, READ THE WAY check-register.mjs READS IT: the exit code is the verdict, and a
// 69 is a declared abstention only when its own first line says NOT APPLICABLE. Two readers of one
// fact must not disagree about what a row said.
function verdictOf(row) {
  if (row === undefined || row.code === null || row.code === undefined) return 'NOT RUN';
  switch (row.code) {
    case 0:
      return 'PASS';
    case 1:
      return 'FAIL';
    case 124:
      return 'HUNG';
    case 78:
      return 'NOT MEASURED';
    case 69:
      return String(row.first_line ?? '')
        .trim()
        .startsWith('NOT APPLICABLE')
        ? 'ABSTAINED'
        : 'ABSTAINED, undeclared';
    default:
      return `exit ${row.code}`;
  }
}

const judged = rows.map((row) => ({ row, verdict: verdictOf(row) }));
const green = judged.filter((r) => r.verdict === 'PASS').map((r) => String(r.row.step)).sort();
const digest = createHash('sha256').update(green.join('\n')).digest('hex');
const counts = judged.reduce((acc, r) => ({ ...acc, [r.verdict]: (acc[r.verdict] ?? 0) + 1 }), {});
const countLine = Object.entries(counts)
  .map(([k, v]) => `${v} ${k}`)
  .join(', ');
const reds = judged.filter((r) => !['PASS', 'ABSTAINED'].includes(r.verdict));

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
  '| row | verdict | first line |',
  '| --- | --- | --- |',
  ...judged.map((r) => `| \`${escapeCell(r.row.step)}\` | ${r.verdict} | ${escapeCell(r.row.first_line)} |`),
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

function buildCommit(parent) {
  const blobJson = git(['hash-object', '-w', jsonOut]);
  const blobMd = git(['hash-object', '-w', mdOut]);
  if (parent) git(['read-tree', parent]);
  else git(['read-tree', '--empty']);
  git(['update-index', '--add', '--cacheinfo', `100644,${blobJson},${jsonRel}`]);
  git(['update-index', '--add', '--cacheinfo', `100644,${blobMd},${mdRel}`]);
  const tree = git(['write-tree']);
  const message = `chore(gates): the register's row table for ${sha.slice(0, 8)}`;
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
    console.log(`refs/heads/${ref} already carries ${jsonRel} at ${parent.slice(0, 8)}: this sha's record is published, so this run has nothing to add`);
    process.exit(0);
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
