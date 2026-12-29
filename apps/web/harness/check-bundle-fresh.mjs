import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, utimesSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { checkBundleFresh } from './bundle-fresh.mjs';
import {
  renderVersion,
  sourceCoverage,
  sourceFingerprint,
  stampAppStylesheet,
  writeBundleProvenance,
} from './bundle-provenance.mjs';

const root = mkdtempSync(join(tmpdir(), 'bundle-fresh-test-'));
const touch = (path, at) => {
  mkdirSync(join(path, '..'), { recursive: true });
  writeFileSync(path, 'x');
  utimesSync(path, at / 1000, at / 1000);
};
const output = join(root, 'dist');
const src = join(root, 'apps/web/src/page.tsx');
const testSrc = join(root, 'apps/web/src/page.test.tsx');
const uiSrc = join(root, 'packages/ui/src/popover.tsx');
const page = join(output, 'page.html');
const css = join(output, 'app.css');
const js = join(output, 'assets/page.js');

try {
  touch(src, 1_000);
  touch(testSrc, 9_000);
  touch(uiSrc, 1_000);
  touch(page, 2_000);
  touch(css, 2_000);
  touch(js, 2_000);
  assert.equal(checkBundleFresh({ root, out: output }).ok, true, 'fresh assets pass');

  // The old behavior rewrote page.html, which made a stale prebuilt JS bundle look fresh if only
  // the wrapper mtime was checked. This is the discriminating control for the report-lane defect.
  touch(uiSrc, 3_000);
  touch(css, 3_500);
  touch(page, 4_000);
  const stale = checkBundleFresh({ root, out: output });
  assert.equal(stale.ok, false, 'a recent wrapper cannot mask old compiled assets');
  assert.equal(stale.bundle.path, js, 'the failure identifies the stale JS asset');

  touch(css, 5_000);
  touch(js, 5_000);
  assert.equal(checkBundleFresh({ root, out: output }).ok, true, 'rebuilt assets pass');

  // Source provenance catches a hybrid even if its JS and wrapper are newer than the source
  // and its CSS was given a fresh timestamp. Model the exact variance lane failure: all emitted
  // bytes are freshly hashed, but the stylesheet still names the previous source tree.
  // THE FILE THIS TEST EDITS MUST BE ONE THE FINGERPRINT ACTUALLY COVERS. It used to edit
  // `harness/render.mjs`, which stopped being a bundle input when the fingerprint was narrowed to
  // the files `entry.tsx` imports (bundle-provenance.mjs:6-16) - so the edit changed nothing, the
  // two fingerprints came out equal, and the assertion failed with the SAME hash printed twice.
  // A self-test that edits an uncovered file does not test the fingerprint; it tests the file
  // picker, and it reports the result as a comparison bug. entry.tsx is a declared bundle input,
  // which is also what the scenario means: a harness source that the bundle imports.
  const harnessSource = join(root, 'apps/web/harness/entry.tsx');
  mkdirSync(join(root, 'apps/web/harness'), { recursive: true });
  writeFileSync(harnessSource, 'export const source = "tree one";\n');
  assert.ok(
    sourceCoverage(root).files > 0,
    'the fingerprint has no files at all: the scenario below would compare two empty hashes',
  );
  const oldFingerprint = sourceFingerprint(root);
  mkdirSync(output, { recursive: true });
  writeFileSync(
    join(output, 'app.css'),
    stampAppStylesheet('.old-tree { color: red; }', oldFingerprint),
  );
  writeFileSync(join(output, 'assets/page.js'), '/* freshly rebuilt JS */');
  writeFileSync(page, '<html>fresh wrapper</html>');
  const harnessBaseline = join(root, 'apps/web/harness/target-size.baseline.json');
  const generatedOutput = join(root, 'apps/web/harness/out');
  mkdirSync(generatedOutput, { recursive: true });
  writeFileSync(harnessBaseline, '{"under_floor": 1}\n');
  writeFileSync(join(generatedOutput, 'build.json'), '{"generated": "first"}\n');
  const renderVersionA = renderVersion(root, generatedOutput);
  writeFileSync(harnessBaseline, '{"under_floor": 2}\n');
  const renderVersionB = renderVersion(root, generatedOutput);
  assert.notEqual(renderVersionB, renderVersionA, 'harness data changes its render version');
  writeFileSync(join(generatedOutput, 'build.json'), '{"generated": "second"}\n');
  assert.equal(
    renderVersion(root, generatedOutput),
    renderVersionB,
    'generated output is excluded from the render version',
  );

  writeFileSync(harnessSource, 'export const source = "tree two";\n');
  const currentFingerprint = sourceFingerprint(root);
  const currentRenderVersion = renderVersion(root, generatedOutput);
  assert.notEqual(currentFingerprint, oldFingerprint, 'source edit changes source identity');
  const freshTime = (Date.now() + 2_000) / 1_000;
  for (const path of [join(output, 'app.css'), join(output, 'assets/page.js'), page]) {
    utimesSync(path, freshTime, freshTime);
  }
  assert.equal(
    checkBundleFresh({ root, out: output }).ok,
    true,
    'fresh CSS, JS, and wrapper timestamps pass mtime freshness despite the stale CSS source marker',
  );
  const provenanceOut = join(root, 'provenance');
  mkdirSync(join(provenanceOut, 'assets'), { recursive: true });
  writeFileSync(
    join(provenanceOut, 'app.css'),
    stampAppStylesheet('.fresh-tree { color: green; }', currentFingerprint),
  );
  writeFileSync(join(provenanceOut, 'assets/page.js'), '/* fresh JS */');
  const generatedStamp = writeBundleProvenance(provenanceOut, {
    commit: 'fixture-commit',
    tree: 'fixture-tree',
    dirty: false,
    fingerprint: currentFingerprint,
    renderVersion: currentRenderVersion,
  });
  assert.equal(generatedStamp.commit, 'fixture-commit', 'stamp records the source commit');
  assert.equal(generatedStamp.tree, 'fixture-tree', 'stamp records the source tree');
  assert.equal(generatedStamp.dirty, false, 'stamp records clean state');
  assert.equal(
    generatedStamp.renderVersion,
    currentRenderVersion,
    'stamp records the harness version',
  );
  assert.ok(generatedStamp.builtAt, 'stamp records when the bundle finished');

  const noGitOut = join(root, 'no-git-provenance');
  mkdirSync(join(noGitOut, 'assets'), { recursive: true });
  writeFileSync(
    join(noGitOut, 'app.css'),
    stampAppStylesheet('.no-git { color: gray; }', currentFingerprint),
  );
  writeFileSync(join(noGitOut, 'assets/page.js'), '/* fixture bundle */');
  const noGitStamp = writeBundleProvenance(noGitOut, {
    commit: null,
    tree: null,
    dirty: null,
    fingerprint: currentFingerprint,
    renderVersion: currentRenderVersion,
  });
  assert.equal(noGitStamp.commit, null, 'no Git commit is not guessed');
  assert.equal(noGitStamp.tree, null, 'no Git tree is not guessed');
  assert.equal(noGitStamp.dirty, null, 'unknown Git dirty state is not called clean');

  assert.throws(
    () => writeBundleProvenance(output, { fingerprint: currentFingerprint }),
    /app\.css was compiled from source/,
    'fresh JS and wrapper cannot bless CSS from another source tree',
  );

  const missing = checkBundleFresh({ root, out: join(root, 'missing') });
  assert.equal(missing.ok, false, 'missing bundle cannot pass');
  // THE POPULATION: this contract is a list of assertions, and the count of them is read from this file
  // rather than typed beside it, so it cannot drift from the checks that actually run. A sentence listing
  // seven scenarios with no number is a green over an unknown set, which the runner now refuses.
  const own = readFileSync(new URL(import.meta.url), 'utf8');
  const assertions = (own.match(/assert\.(?:equal|ok|throws|notEqual|deepEqual|match)\(/g) ?? [])
    .length;
  console.log(
    `bundle freshness contract: ${assertions} assertion(s) hold - fresh assets pass; newer source with rewritten wrapper fails on stale JS; rebuilt assets pass; fresh JS/wrapper cannot bless stale-source CSS; render version tracks harness content but excludes generated output; no-Git metadata stays unknown; missing bundle fails`,
  );
} finally {
  rmSync(root, { recursive: true, force: true });
}
