/**
 * One grouping, not two (plan items 3 and 7).
 *
 * The sections used to live inside the sidebar. The tab strip needs the same
 * knowledge to colour a tab, the top-bar menus need it to build their menus, and
 * the icon rail needs it for icons and tones - so the list is lib/nav-groups.ts
 * and every surface reads it. A second copy is how two surfaces drift apart, and
 * the drift shows up as a tab whose colour is wrong for one screen only.
 *
 * Since his mock-up of 16 Dec the shell has no text sidebar at all, so the file
 * this test reads is the top bar's menu model; the rule is unchanged.
 */
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), 'utf8');

describe('navigation single source', () => {
  it('nav.one-grouping: the menus and the rail read the shared sections', () => {
    const menus = read('../lib/topbar-menus.ts');
    const rail = read('../lib/rail-items.ts');
    expect(menus).toContain("'./nav-groups'");
    expect(menus).toContain('NAV_GROUPS');
    // The rail reads the same file through its accessors (iconOf/toneOf) rather
    // than walking the groups itself.
    expect(rail).toContain("'./nav-groups'");
    expect(rail).toMatch(/iconOf|toneOf|NAV_GROUPS/);
  });

  it('nav.no-second-copy: no surface defines its own sections', () => {
    for (const path of ['../lib/topbar-menus.ts', '../lib/rail-items.ts', './top-menus.tsx']) {
      const source = read(path);
      expect(source).not.toMatch(/const\s+GROUPS\s*[:=]/);
      expect(source).not.toMatch(/nav\.group\./);
    }
  });

  it('nav.no-text-sidebar: the column he rejected is gone, not hidden', () => {
    expect(existsSync(fileURLToPath(new URL('./sidebar.tsx', import.meta.url)))).toBe(false);
    expect(existsSync(fileURLToPath(new URL('./sidebar-nav.tsx', import.meta.url)))).toBe(false);
    expect(read('../app/(app)/layout.tsx')).not.toContain('Sidebar');
  });
});
