/**
 * The primitive layer is reached through ONE door, and the door is the barrel.
 *
 * packages/ui is the design system: every screen draws its buttons, inputs, modals
 * and tables from it, and the point of a primitive is that one fix reaches every
 * screen. That stops being true the moment a screen imports the file instead of the
 * package - `from '@pharmaos/ui/src/button'` works, compiles, and quietly forks the
 * primitive, because the next change to button.tsx does not have to be the one that
 * screen needs. The same thing happens in the other direction: a primitive added to
 * packages/ui/src and never exported from index.ts is a component no screen can use
 * through the door, so the first caller deep-imports it and the fork is born.
 *
 * Both halves are checked here, over the whole tree rather than a sample, and the
 * counts are asserted: a scanner that found no files would otherwise report a clean
 * tree, which is the failure this test is written against.
 *
 * Mutation: `import { Button } from '@pharmaos/ui/src/button'` in any app file fails
 * the deep-import assertion naming that file; a new primitive file with no line in
 * index.ts fails the export assertion naming the primitive.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const REPO = join(here, '../../../..');
const UI = join(REPO, 'packages/ui/src');
const APPS = [join(REPO, 'apps/web/src'), join(REPO, 'apps/mobile/src')];

function walk(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'node_modules' || entry === '.next') continue;
      walk(full, out);
    } else if (/\.(ts|tsx)$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

/**
 * The specifiers a file imports from, as written.
 *
 * Comments are stripped first: this file's own docblock names the deep import it
 * forbids, and a rule that reads prose is a rule that accuses the documentation of
 * the defect it describes.
 */
function importsOf(file: string): string[] {
  const text = readFileSync(file, 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
    .replace(/(^|[^:])\/\/[^\n]*/g, '$1 ');
  return [
    ...[...text.matchAll(/\bfrom\s+'([^']+)'/g)].map((m) => m[1] as string),
    ...[...text.matchAll(/\bimport\s*\(\s*'([^']+)'\s*\)/g)].map((m) => m[1] as string),
  ];
}

const indexSource = readFileSync(join(UI, 'index.ts'), 'utf8');
/** Every module the barrel re-exports from: the door's list. */
const barrelModules = new Set(
  [...indexSource.matchAll(/from '\.\/([\w-]+)'/g)].map((m) => m[1] as string),
);

const primitiveFiles = readdirSync(UI)
  .filter((name) => name.endsWith('.tsx') && !name.includes('.test.'))
  .map((name) => name.replace(/\.tsx$/, ''));

describe('packages/ui: one door in, no forks', () => {
  it('ui.barrel-is-readable: the export list was actually parsed', () => {
    // Every assertion below compares against this list. An empty list would make the
    // "every primitive is exported" test pass by finding nothing to compare.
    expect(barrelModules.size).toBeGreaterThanOrEqual(20);
    expect(primitiveFiles.length).toBeGreaterThanOrEqual(15);
  });

  it('ui.every-primitive-is-exported: no component exists only as a file', () => {
    const orphaned = primitiveFiles.filter((name) => !barrelModules.has(name));
    expect(orphaned).toEqual([]);
  });

  it('ui.barrel-exports-only-real-modules: no dead line in index.ts', () => {
    const existing = new Set([
      ...primitiveFiles,
      ...readdirSync(UI)
        .filter((name) => name.endsWith('.ts') && !name.includes('.test.') && name !== 'index.ts')
        .map((name) => name.replace(/\.ts$/, '')),
    ]);
    const dead = [...barrelModules].filter((name) => !existing.has(name));
    expect(dead).toEqual([]);
  });

  it('ui.no-deep-imports: every consumer comes through @pharmaos/ui', () => {
    const offenders: string[] = [];
    let scanned = 0;
    for (const root of APPS) {
      for (const file of walk(root)) {
        scanned += 1;
        for (const specifier of importsOf(file)) {
          if (/^@pharmaos\/ui\/./.test(specifier)) {
            offenders.push(`${relative(REPO, file).split('\\').join('/')} -> ${specifier}`);
          }
        }
      }
    }
    // A walk that visited nothing proves nothing.
    expect(scanned).toBeGreaterThan(200);
    expect(offenders).toEqual([]);
  });
});
