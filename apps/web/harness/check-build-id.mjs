// Build-id gate: the artefact names the source it came from, and a certified artefact is not dirty.
//
// WHY THIS EXISTS. Next generates `.next/BUILD_ID` at random unless `generateBuildId` is set, and on
// 2026-12-19 the same commit built on two boxes produced `_TU8JCgJDM8u3yXaX8InW` and
// `6tLAurOHJIBjdprydd1m6`. Every pack and manifest that quoted the id quoted a value that would have
// been different anyway, so "this frame came from this tree" was a claim a reader had to trust.
//
// `next.config.ts` now derives the id from the commit: the first 12 characters of HEAD, plus `-dirty`
// when the tracked working tree has changes. This gate checks the artefact against the tree it is
// standing in, which is the assertion that makes the id an anchor rather than a label:
//
//   cat .next/BUILD_ID   ==   git rev-parse --short=12 HEAD
//
// and a `-dirty` id fails, because a certified artefact must not come from a modified working tree.
//
// Usage: node harness/check-build-id.mjs
// Exit:  0 the artefact names this commit; 1 it names something else, or it is dirty; 2 no build here.

import { execSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB_DIR = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const BUILD_ID = resolve(WEB_DIR, '.next/BUILD_ID');

const git = (args) =>
  execSync(`git ${args}`, {
    cwd: WEB_DIR,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'ignore'],
  }).trim();

if (!existsSync(BUILD_ID)) {
  console.error(
    'NOT RUN: there is no .next/BUILD_ID in this tree, so there is no artefact to check. Run a build ' +
      'before the gate - a build-id check on an unbuilt tree reports nothing about anything.',
  );
  // 78 is EX_CONFIG: the runner reports COULD NOT RUN rather than a red, because an unbuilt tree is a
  // missing precondition and not a defect in the code.
  process.exit(78);
}

const id = readFileSync(BUILD_ID, 'utf8').trim();
let head;
try {
  head = git('rev-parse --short=12 HEAD');
} catch {
  console.error(
    'NOT RUN: this tree has no git, so the commit the artefact claims cannot be resolved. A build from a ' +
      'source drop writes `nogit` as its id, and that is the honest answer rather than a passing one.',
  );
  process.exit(2);
}

if (id.endsWith('-dirty')) {
  console.error(
    `FAIL: the artefact was built from a modified working tree (.next/BUILD_ID = ${id}). A certified ` +
      `artefact must be built from the commit it names; commit or stash the changes and build again.`,
  );
  process.exit(1);
}

if (id !== head) {
  console.error(
    `FAIL: the artefact names ${id} and this tree is at ${head}. Either the build is stale (rebuild it) or ` +
      'the tree moved after the build (rebuild it). A pack that quotes a build id the tree cannot reproduce ' +
      'is a pack nobody can check.',
  );
  process.exit(1);
}

console.log(
  `build-id: .next/BUILD_ID ${id} matches HEAD ${head}, and the tree was clean when it was built`,
);
process.exit(0);
