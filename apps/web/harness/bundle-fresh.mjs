// Refuse to measure a prebuilt page whose compiled assets predate the source it claims to show.
// Comparing only page.html is not enough: render.mjs can rewrite that wrapper while reusing an
// old JS asset. Check the actual local files loaded by the page, plus the committed build identity.
import { readdirSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';

import { readBundleProvenance, sourceCoverage, sourceFingerprint } from './bundle-provenance.mjs';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const DEFAULT_ROOT = resolve(HERE, '../../..');

const SOURCE_DIRS = [
  ['apps/web/src', /\.(tsx?|css)$/, /\.test\.(tsx?|ts)$/],
  ['apps/web/harness', /\.tsx$/, null],
  ['packages/ui/src', /\.(tsx?|css)$/, /\.test\.(tsx?|ts)$/],
  ['packages/shared/src', /\.(tsx?|css)$/, /\.test\.(tsx?|ts)$/],
];

function walkFiles(directory) {
  let entries;
  try {
    entries = readdirSync(directory, { withFileTypes: true });
  } catch {
    return [];
  }
  return entries.flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return walkFiles(path);
    return entry.isFile() ? [path] : [];
  });
}

function newestSource(root) {
  let newest = { at: 0, path: '' };
  for (const [relative, pattern, skip] of SOURCE_DIRS) {
    for (const path of walkFiles(join(root, relative))) {
      if (!pattern.test(path) || (skip && skip.test(path))) continue;
      const at = statSync(path).mtimeMs;
      if (at > newest.at) newest = { at, path };
    }
  }
  return newest;
}

function bundleFiles(out) {
  const paths = [join(out, 'page.html'), join(out, 'app.css'), ...walkFiles(join(out, 'assets'))];
  return [...new Set(paths)].filter((path) => {
    try {
      return statSync(path).isFile();
    } catch {
      return false;
    }
  });
}

export function checkBundleFresh({
  root = DEFAULT_ROOT,
  out = process.env.HARNESS_OUT ?? '/tmp/harness/dist',
} = {}) {
  root = resolve(root);
  out = resolve(out);
  const sources = newestSource(root);
  const files = bundleFiles(out);
  const required = [join(out, 'page.html'), join(out, 'app.css')];
  const missing = required.filter((path) => !files.includes(path));
  if (!files.some((path) => path.startsWith(join(out, 'assets') + '/'))) {
    missing.push(join(out, 'assets/*'));
  }
  if (missing.length) {
    return {
      ok: false,
      reason: 'missing bundle file(s)',
      missing,
      source: sources,
      bundle: null,
      files,
    };
  }
  const oldestBundle = files
    .map((path) => ({ path, at: statSync(path).mtimeMs }))
    .sort((a, b) => a.at - b.at)[0];
  // CONTENT DECIDES WHEN THE BUNDLE CAN SAY WHAT IT WAS BUILT FROM. The mtime comparison below refuses a
  // bundle whenever a source file is newer on disk, and a checkout, a rebase or a branch switch rewrites
  // mtimes without changing a byte - on 2026-12-19 that produced fourteen red rows across three runs, all
  // of them the same non-defect. When build.json carries a fingerprint of the sources it was built from,
  // the comparison is against that instead: a checkout no longer invalidates a bundle, and a real edit
  // still does. A bundle with no stamp falls back to mtime, because then there is nothing better to trust.
  let stamped = null;
  try {
    stamped = readBundleProvenance(out);
  } catch {
    stamped = null;
  }
  if (stamped?.sourceFingerprint) {
    let current = null;
    try {
      current = sourceFingerprint(root);
    } catch {
      current = null;
    }
    if (current && current === stamped.sourceFingerprint) {
      return {
        ok: true,
        reason: null,
        source: sources,
        bundle: oldestBundle,
        files,
        freshBy: 'fingerprint',
      };
    }
    if (current && current !== stamped.sourceFingerprint) {
      return {
        ok: false,
        // WHAT THE FINGERPRINT IS MADE OF, printed with the refusal so a reader can tell whether their edit was
        // ever in scope. A refusal that cannot be argued with is a refusal people work around.
        coverage: sourceCoverage(root),
        reason: 'the bundle was built from different source than this tree',
        source: sources,
        bundle: oldestBundle,
        files,
        freshBy: 'fingerprint',
        stampedFingerprint: stamped.sourceFingerprint,
        currentFingerprint: current,
      };
    }
  }
  const stale = sources.at > oldestBundle.at;
  return {
    ok: !stale,
    reason: stale ? 'bundle asset is older than relevant source' : null,
    source: sources,
    bundle: oldestBundle,
    files,
    freshBy: 'mtime',
  };
}

export function assertFreshBundle(options = {}) {
  const result = checkBundleFresh(options);
  if (!result.ok) {
    if (result.reason === 'missing bundle file(s)') {
      console.log(
        `NOT RUN: ${result.reason}: ${result.missing.join(', ')}. Build the page before capturing.`,
      );
    } else if (result.reason === 'bundle asset is older than relevant source') {
      console.log(
        `NOT RUN: a bundle asset is older than the source it is meant to show.\n` +
          `  oldest bundle asset  ${new Date(result.bundle.at).toISOString()}  ${result.bundle.path}\n` +
          `  newest source        ${new Date(result.source.at).toISOString()}  ${result.source.path}\n` +
          `  A newer page.html wrapper cannot make an old JS/CSS asset current. Rebuild the bundle before capturing.`,
      );
    } else {
      // THE SENTENCE HAS TO COME FROM THE COMPARISON THAT FIRED. This branch used to print the mtime message
      // for every reason that was not "missing", so a fingerprint mismatch - the bundle built from DIFFERENT
      // source, which is not a clock question at all - printed two timestamps in which the asset was 33 seconds
      // NEWER than the source, under a sentence saying it was older. A guard whose printed reason does not
      // follow from its printed numbers teaches people to rebuild without reading, and a guard nobody reads
      // cannot catch the case where it is right.
      console.log(
        `NOT RUN: ${result.reason}.\n` +
          `  bundle built from fingerprint  ${result.stampedFingerprint ?? '(none recorded)'}\n` +
          `  this tree's fingerprint        ${result.currentFingerprint ?? '(none computed)'}\n` +
          `  the fingerprint covers         ${result.coverage?.files ?? '?'} file(s), ${result.coverage?.harness ?? '?'} of them under apps/web/harness\n` +
          `  populations                    ${(result.coverage?.populations ?? []).join(', ')}\n` +
          `  The bundle is not of this source, and no timestamp can make it so. Rebuild the bundle before capturing.`,
      );
    }
    // 78 IS EX_CONFIG, NOT A RED. A stale bundle is a missing precondition: the gate has nothing to
    // measure, and reporting it as a defect in the product is the same mistake as reporting a test that
    // died at setup as a failing test. The runner prints NOT-RUN with this sentence and still fails the
    // run, so nothing is lost; check:populations counts it as could-not-run instead of MISSING, which is
    // the difference between "this gate cannot speak on this tree" and "this gate is wired wrong".
    process.exit(78);
  }
  return result;
}
