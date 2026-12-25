#!/usr/bin/env node
/**
 * The provenance table a pack prints, generated from the frames' own sidecars.
 *
 * WHY THIS EXISTS. The pack that was scored at 0df7ba7e printed a commit, a tree, a build
 * id and a source fingerprint that appeared on NO frame: the table had been typed from the
 * build that was current when the author started writing, the frames were shot after a
 * rebuild, and the header above the table agreed with the frames. A reviewer is told to
 * trust the table for the binding, so the table is the claim, and a claim typed by hand is
 * a claim that will be wrong again the next time a build lands between the typing and the
 * shutter.
 *
 * So: read every `.pack.json` in the pack, require them to agree, and print the table with
 * the count of frames that carry each value. A row that says "28 / 28" is a count, not an
 * assertion, and the script exits nonzero rather than printing a table for packs that
 * disagree - a table that silently picks one of two values is worse than no table.
 *
 * USAGE
 *   node harness/pack-provenance-table.mjs <pack-dir> [--branch-point <sha>]
 *
 * The base tree is the one field the harness does not write (`baseTree` is null in every
 * pack). It is NOT filled in from a nearby field: the caller names the branch point, the
 * script resolves its tree with git, and the row says which sha that tree came from.
 */
import { execFileSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const argv = process.argv.slice(2);
const dir = argv[0] && !argv[0].startsWith('--') ? argv[0] : '/downloads/runs/latest';
const rest = argv[0] && !argv[0].startsWith('--') ? argv.slice(1) : argv;
const at = rest.indexOf('--branch-point');
const branchPoint = at === -1 ? null : rest[at + 1];
// THE HEAD THE REPORT NAMES, CHECKED AGAINST THE SHA THE FRAMES CARRY. This is the question that came out of the
// stale-frame incident on 2026-12-20: a pack photographed the previous build while its report said the fix was in,
// and the image was believed because an image is the evidence of last resort. Asked by hand it is asked once; asked
// here it is asked of every pack, with the sha written down.
const headAt = rest.indexOf('--head');
const expectedHead = headAt === -1 ? null : rest[headAt + 1];

const packFiles = [];
const walk = (d) => {
  if (!existsSync(d)) return;
  for (const entry of readdirSync(d, { withFileTypes: true })) {
    const p = join(d, entry.name);
    if (entry.isDirectory()) walk(p);
    else if (entry.name.endsWith('.pack.json')) packFiles.push(p);
  }
};
walk(dir);
if (packFiles.length === 0) {
  // NOT APPLICABLE, NOT A RED: a machine with no pack has no subject for this table, and a row that exits 1 for
  // "nothing to read" cannot be green on a clean machine and gets deleted or quietly made to exit 0.
  console.log(
    `NOT APPLICABLE  no .pack.json under ${dir} - this machine is not where it runs; call it where packs exist`,
  );
  // THE POPULATION IS SAID OUT LOUD ON THIS PATH TOO. check:populations judges whether a gate can say
  // what it looked at; a gate that goes quiet when it has no subject reads exactly like one that never
  // printed. Zero frames bound here is a measurement of this machine, not a claim about the packs.
  console.log(`provenance: 0 frame(s) bound, 0 pack(s) under ${dir} - NOT APPLICABLE here`);
  process.exit(69);
}

const seen = new Map();
for (const f of packFiles) {
  const pack = JSON.parse(readFileSync(f, 'utf8'));
  const b = pack?.provenance?.bundle;
  if (!b || !b.sourceCommit || !b.sourceTree || !b.buildId || !b.sourceFingerprint) {
    console.error(`${f} carries no complete provenance block - refusing to print a table`);
    process.exit(1);
  }
  // A PACK THAT DECLARES ONE HEAD AND CARRIES ANOTHER IS THE STALE-BUILD DEFECT, INTERNALLY. `commit` is what the
  // pack says it is of; `provenance.bundle.sourceCommit` is what the frames were built from. When they disagree the
  // pack is evidence of a tree it does not name, and no reader can tell which half to believe.
  if (
    pack.commit &&
    !String(b.sourceCommit).startsWith(String(pack.commit)) &&
    !String(pack.commit).startsWith(String(b.sourceCommit))
  ) {
    console.error(
      `${f} declares commit ${pack.commit} and its frames carry ${b.sourceCommit} - a pack of one tree filed under another`,
    );
    process.exit(1);
  }
  const key = [
    b.sourceCommit,
    b.sourceTree,
    b.buildId,
    b.sourceFingerprint,
    String(pack.dirty),
  ].join('|');
  seen.set(key, (seen.get(key) ?? 0) + 1);
}
if (seen.size !== 1) {
  console.error(
    `the packs disagree: ${seen.size} distinct provenance tuples across ${packFiles.length} packs`,
  );
  for (const [k, n] of seen) console.error(`  ${n} pack(s): ${k}`);
  process.exit(1);
}
const [commit, tree, buildId, fingerprint, dirty] = [...seen.keys()][0].split('|');
const total = packFiles.length;
const row = (label, value) => `| ${label} | \`${value}\` | ${total} / ${total} |`;

let baseTree = null;
if (branchPoint) {
  // A BASE TREE THAT CANNOT BE RESOLVED IS NOT A TABLE WITHOUT ONE. The row would print "not named for this pack"
  // and read as a pack that simply omitted the field, when the truth is that git could not answer - so the run
  // refuses with NOT RUN (exit 78, the runner's could-not-run) instead of a table that quietly drops it.
  try {
    baseTree = execFileSync('git', ['rev-parse', `${branchPoint}^{tree}`], {
      encoding: 'utf8',
    }).trim();
  } catch (e) {
    console.error(
      `NOT RUN  --branch-point ${branchPoint} could not be resolved to a tree by git (${String(e && e.message).split('\n')[0]}) - the base tree is a field this script does not invent`,
    );
    process.exit(78);
  }
}

if (expectedHead) {
  const declared = [...seen.keys()][0].split('|')[0];
  if (!String(declared).startsWith(expectedHead) && !expectedHead.startsWith(String(declared))) {
    console.error(
      `the pack is of ${declared} and the report names ${expectedHead} - the frames are evidence about a tree the report does not claim`,
    );
    process.exit(1);
  }
}

console.log('| | value | frames carrying it |');
console.log('|---|---|---|');
console.log(row('Commit', commit));
console.log(row('Tree', tree));
console.log(row('Dirty', dirty));
console.log(row('Build id', buildId));
console.log(row('Source fingerprint', fingerprint));
console.log(
  baseTree
    ? `| **BaseTree** | **\`${baseTree}\`** - the tree of the branch point \`${branchPoint}\` | not a field the harness writes |`
    : '| **BaseTree** | not named for this pack | not a field the harness writes |',
);
console.log(`provenance: ${total} frame(s) bound to one tuple, ${seen.size} distinct tuple(s)`);
