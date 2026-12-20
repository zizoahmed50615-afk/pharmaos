/**
 * Shell wiring: the parts that only exist as a line in another file.
 *
 * This repo has no DOM environment (see vitest.config.ts), so nothing here can
 * click a tab or mount the shell and assert what appeared. What it can do is
 * refuse to let the wiring disappear: the tab strip mounted in the shell, the
 * POS page taking its own tab's cart, and the dashboard mounting the counter
 * badges. Each assertion below fails if that line is removed - which is the
 * failure mode worth guarding, because a component nobody renders is a
 * library, not a feature.
 *
 * These are source assertions on purpose and they are named as such. The
 * behaviour behind each line is covered by its own test elsewhere.
 */

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const source = (relative: string) =>
  readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');

describe('shell wiring', () => {
  it('tabs.strip-is-mounted: the app shell renders the tab strip', () => {
    const layout = source('../app/(app)/layout.tsx');
    expect(layout).toContain("from '@/components/tab-bar'");
    expect(layout).toContain('<TabBar />');
  });

  it('tabs.pos-page-uses-its-own-tab: the sale screen keys its cart by its tab', () => {
    const page = source('../app/(app)/pos/page.tsx');
    expect(page).toContain('useTabCart(POS_HREF)');
    // The plain store hook would take the default key and skip the dirty sync.
    expect(page).not.toContain('useCart(');
  });

  it('home.badges-are-mounted: the dashboard draws a badge per visible counter', () => {
    const page = source('../app/(app)/page.tsx');
    expect(page).toContain("from '@/components/counter-badge'");
    // Since his mock-up of 16 Dec the dashboard is six blocks of his buttons, so
    // the counters come from lib/home-tiles.ts rather than from a flat grid of
    // navigation items. The requirement is unchanged: every counter the role may
    // see is mounted, with its branch.
    expect(page).toContain('COUNTERS.find');
    expect(page).toContain('<CounterBadge');
    expect(page).toContain('branchId={branchId}');
  });
});
