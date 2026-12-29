/**
 * Automated Internal Links Guard (check:links).
 *
 * Prevents raw `<a href="/...">` tags for internal navigation, which trigger
 * full-page reloads and drop client-side Zustand / React Query state.
 * Use `Link` from `next/link` instead.
 *
 * Run via: `pnpm check:links` or `pnpm --filter @pharmaos/web check:links`.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, '../../..');

const problems = [];

function walk(dir, exts, out = []) {
  if (!statSync(dir, { throwIfNoEntry: false })) return out;
  for (const entry of readdirSync(dir)) {
    const full = path.join(dir, entry);
    if (entry === 'node_modules' || entry === '.next' || entry === 'dist' || entry === '.turbo') {
      continue;
    }
    const st = statSync(full);
    if (st.isDirectory()) walk(full, exts, out);
    else if (exts.some((ext) => entry.endsWith(ext))) out.push(full);
  }
  return out;
}

function rel(file) {
  return path.relative(repoRoot, file).split(path.sep).join('/');
}

function stripComments(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, ' '))
    .replace(/(^|[^:'"`\\])\/\/[^\n]*/g, '$1');
}

function isTestFile(filePath) {
  return /\.(test|spec)\.[tj]sx?$/.test(filePath);
}

const RAW_INTERNAL_ANCHOR_RE = /<a\b[^>]*\bhref\s*=\s*(?:["']\/(?!\/)|\{\s*["'`]\/(?!\/))/g;

const sourceDirs = [path.join(repoRoot, 'apps/web/src'), path.join(repoRoot, 'packages/ui/src')];

for (const dir of sourceDirs) {
  // A WALK THAT FINDS NOTHING IS NOT A PASS. This check reports what it finds in a
  // directory, so an empty directory - a moved folder, a renamed extension, a path
  // that stopped existing - made it print OK over nothing at all. It now refuses.
  const walked1 = walk(dir, ['.tsx']);
  if (walked1.length === 0) {
    console.error(`REFUSING: walk(dir) found no matching file, so this check would pass over nothing`);
    process.exit(2);
  }
  for (const file of walked1) {
    if (isTestFile(file)) continue;
    const r = rel(file);
    const cleaned = stripComments(readFileSync(file, 'utf8'));
    const lines = cleaned.split('\n');

    for (let i = 0; i < lines.length; i++) {
      // Check current line and 2-line window for multiline <a ... href="/...">
      const windowText = lines.slice(i, Math.min(lines.length, i + 3)).join(' ');
      if (lines[i].includes('<a') && RAW_INTERNAL_ANCHOR_RE.test(windowText)) {
        RAW_INTERNAL_ANCHOR_RE.lastIndex = 0;
        problems.push(
          `${r}:${i + 1}: Use next/link <Link> instead of raw <a href="/..."> for internal routes`,
        );
      }
      RAW_INTERNAL_ANCHOR_RE.lastIndex = 0;
    }
  }
}

if (problems.length > 0) {
  console.error(`[check-links] Found ${problems.length} issue(s):`);
  for (const p of problems) console.error(`  - ${p}`);
  process.exit(1);
}

console.log('[check-links] OK — internal routes use next/link.');
