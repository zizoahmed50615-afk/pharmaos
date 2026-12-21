import { createHash } from 'node:crypto';
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs';
import { join, relative, resolve, sep } from 'node:path';

const SOURCE_ROOTS = ['apps/web/src', 'packages/ui/src', 'packages/shared/src', 'apps/desktop/src'];
// THE HARNESS IS A DIRECTORY OF INSTRUMENTS WITH A HANDFUL OF FILES THE BUNDLE ACTUALLY IMPORTS. Hashing the
// whole directory made editing a check script, a state declaration, `dialogs.json` or this file's own notes
// invalidate the bundle - so a gate refused on a change that could not alter one byte of what it was about to
// measure, and the lesson a person takes from that is "rebuild reflexively", not "read the refusal". These are
// the files `entry.tsx` imports plus the shims it swaps in; everything else under harness/ is not bundle input.
const HARNESS_BUNDLE_INPUTS = [
  'apps/web/harness/entry.tsx',
  'apps/web/harness/fixtures.ts',
  'apps/web/harness/shortages-fixtures.ts',
  'apps/web/harness/rendered-node.mjs',
];
const HARNESS_BUNDLE_DIRS = ['apps/web/harness/shims', 'apps/web/harness/fixtures'];
const SOURCE_CONFIG_FILES = [
  'apps/web/package.json',
  'apps/web/next.config.ts',
  'package.json',
  'pnpm-lock.yaml',
  'pnpm-workspace.yaml',
];
const SOURCE_FILE = /\.(tsx?|mjs|css)$/;
const APP_CSS_MARKER = /\/\* pharmaos-source-fingerprint:([a-f0-9]{64}) \*\//;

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

function sourceFiles(root) {
  const files = [
    ...SOURCE_ROOTS.flatMap((path) => walkFiles(join(root, path))),
    ...HARNESS_BUNDLE_INPUTS.map((path) => join(root, path)).filter((path) => {
      try {
        return statSync(path).isFile();
      } catch {
        return false;
      }
    }),
    ...HARNESS_BUNDLE_DIRS.flatMap((path) => walkFiles(join(root, path))),
    ...SOURCE_CONFIG_FILES.map((path) => join(root, path)).filter((path) => {
      try {
        return statSync(path).isFile();
      } catch {
        return false;
      }
    }),
  ];
  return [...new Set(files)]
    .filter((path) => SOURCE_FILE.test(path) || path.endsWith('.json') || path.endsWith('.yaml'))
    .sort();
}

/** What the fingerprint is made of: how many files, and the populations they came from.
 *
 *  A REFUSAL THAT NAMES ITS POPULATION CAN BE ARGUED WITH. The sentence used to say "the bundle was built from
 *  different source" and nothing else, so a reader could not tell whether their edit was even in scope. This is
 *  printed beside the fingerprints, and it is the number that would have shown the harness was in the hash.
 */
export function sourceCoverage(root) {
  root = resolve(root);
  const files = sourceFiles(root);
  const harness = files.filter((path) => path.startsWith(join(root, 'apps/web/harness'))).length;
  return {
    files: files.length,
    harness,
    populations: [
      ...SOURCE_ROOTS,
      ...HARNESS_BUNDLE_INPUTS,
      ...HARNESS_BUNDLE_DIRS,
      ...SOURCE_CONFIG_FILES,
    ],
  };
}

export function sourceFingerprint(root) {
  root = resolve(root);
  const files = sourceFiles(root);
  if (files.length === 0) throw new Error(`bundle provenance: no source files under ${root}`);
  const hash = createHash('sha256');
  for (const path of files) {
    hash.update(path.slice(root.length));
    hash.update('\0');
    hash.update(readFileSync(path));
    hash.update('\0');
  }
  return hash.digest('hex');
}

export function renderVersion(root, out) {
  root = resolve(root);
  out = resolve(out);
  const harness = join(root, 'apps/web/harness');
  const files = walkFiles(harness)
    .filter((path) => {
      const absolute = resolve(path);
      return absolute !== out && !absolute.startsWith(`${out}${sep}`);
    })
    .sort();
  if (files.length === 0) throw new Error(`bundle provenance: no harness files under ${harness}`);
  const hash = createHash('sha256');
  for (const path of files) {
    hash.update(relative(root, path));
    hash.update('\0');
    hash.update(readFileSync(path));
    hash.update('\0');
  }
  return hash.digest('hex');
}

export function stampAppStylesheet(css, fingerprint) {
  if (!/^[a-f0-9]{64}$/.test(fingerprint)) {
    throw new Error(`bundle provenance: invalid app stylesheet source fingerprint ${fingerprint}`);
  }
  return `/* pharmaos-source-fingerprint:${fingerprint} */\n${css}`;
}

export function appStylesheetSourceFingerprint(css) {
  return String(css).match(APP_CSS_MARKER)?.[1] ?? null;
}

export function assertAppStylesheetSource(out, fingerprint) {
  const path = join(resolve(out), 'app.css');
  let css;
  try {
    css = readFileSync(path, 'utf8');
  } catch (error) {
    throw new Error(`bundle provenance: cannot read app stylesheet ${path}: ${error.message}`);
  }
  const recorded = appStylesheetSourceFingerprint(css);
  if (!recorded) {
    throw new Error(`bundle provenance: app.css has no source-fingerprint marker at ${path}`);
  }
  if (recorded !== fingerprint) {
    throw new Error(
      `bundle provenance: app.css was compiled from source ${recorded}, current source is ${fingerprint}`,
    );
  }
  return recorded;
}

function artifactFiles(out) {
  const assets = join(out, 'assets');
  const files = [join(out, 'app.css'), ...walkFiles(assets)].filter((path) => {
    try {
      return statSync(path).isFile();
    } catch {
      return false;
    }
  });
  return files.sort();
}

export function bundleDigest(out) {
  out = resolve(out);
  const files = artifactFiles(out);
  if (files.length < 2 || !files.some((path) => path.startsWith(join(out, 'assets') + '/'))) {
    throw new Error(`bundle provenance: missing app.css or emitted assets under ${out}`);
  }
  const hash = createHash('sha256');
  for (const path of files) {
    hash.update(relative(out, path));
    hash.update('\0');
    hash.update(readFileSync(path));
    hash.update('\0');
  }
  return { buildId: hash.digest('hex'), files: files.map((path) => relative(out, path)) };
}

export function writeBundleProvenance(out, source) {
  const stylesheetSourceFingerprint = assertAppStylesheetSource(out, source.fingerprint);
  const artifacts = bundleDigest(out);
  const sourceDirty = typeof source.dirty === 'boolean' ? source.dirty : null;
  const provenance = {
    schema: 1,
    buildId: artifacts.buildId,
    artifacts: artifacts.files,
    sourceCommit: source.commit || null,
    sourceTree: source.tree || null,
    sourceDirty,
    sourceFingerprint: source.fingerprint,
    stylesheetSourceFingerprint,
    commit: source.commit || null,
    tree: source.tree || null,
    dirty: sourceDirty,
    builtAt: new Date().toISOString(),
    renderVersion: source.renderVersion || null,
  };
  writeFileSync(join(out, 'build.json'), `${JSON.stringify(provenance, null, 2)}\n`);
  return provenance;
}

export function readBundleProvenance(out) {
  const path = join(resolve(out), 'build.json');
  let provenance;
  try {
    provenance = JSON.parse(readFileSync(path, 'utf8'));
  } catch (error) {
    throw new Error(`bundle provenance unavailable at ${path}: ${error.message}`);
  }
  const actual = bundleDigest(out);
  if (provenance.buildId !== actual.buildId) {
    throw new Error(
      `bundle provenance mismatch: build.json says ${provenance.buildId}, current assets are ${actual.buildId}`,
    );
  }
  const stylesheetSourceFingerprint = assertAppStylesheetSource(out, provenance.sourceFingerprint);
  if (provenance.stylesheetSourceFingerprint !== stylesheetSourceFingerprint) {
    throw new Error(
      `bundle provenance mismatch: build.json says app.css source ${provenance.stylesheetSourceFingerprint || 'unknown'}, ` +
        `app.css says ${stylesheetSourceFingerprint}`,
    );
  }
  return provenance;
}

export function matchesNamedTree({ provenance, commit, fingerprint, treeLabel }) {
  if (!provenance || provenance.sourceFingerprint !== fingerprint) return false;
  if (commit && commit !== 'unknown' && provenance.sourceCommit !== commit) return false;
  if (!treeLabel) return true;
  if (commit && commit !== 'unknown' && commit.startsWith(treeLabel)) return true;
  return treeLabel === `tree-${fingerprint.slice(0, 8)}` || treeLabel === fingerprint;
}
