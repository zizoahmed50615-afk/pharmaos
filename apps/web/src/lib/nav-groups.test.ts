/**
 * One grouping, and every route in exactly one place (plan item 3, round 1).
 */
import { describe, expect, it } from 'vitest';

import { NAV_ITEMS } from './nav';
import { NAV_GROUPS, groupOf, iconOf, sectionOf, type NavGroup } from './nav-groups';

describe('nav groups: the one definition', () => {
  it('groups.one-section-per-route: no route is claimed by two sections', () => {
    const seen = new Map<string, string>();
    for (const group of NAV_GROUPS) {
      for (const item of group.items) {
        const already = seen.get(item.href);
        expect(already, `${item.href} is in ${already} and ${group.key}`).toBeUndefined();
        seen.set(item.href, group.key);
      }
    }
  });

  it('groups.every-link-is-a-real-route: a section cannot point at a screen that does not exist', () => {
    const routes = new Set(NAV_ITEMS.map((i) => i.href));
    for (const group of NAV_GROUPS) {
      for (const item of group.items) {
        expect(routes.has(item.href), `${group.key} points at ${item.href}`).toBe(true);
      }
    }
  });

  it('groups.section-of-each-sidebar-route: the tab colour of every listed screen is known', () => {
    for (const group of NAV_GROUPS) {
      for (const item of group.items) {
        expect(sectionOf(item.href)).toBe(group.key);
      }
    }
  });

  it('groups.home-is-its-own-section: the dashboard does not borrow the first section', () => {
    expect(sectionOf('/')).toBe('home');
    expect(groupOf('/')?.items).toHaveLength(1);
  });

  it('groups.a-nested-route-keeps-its-parent-section: /settings/branches is still admin', () => {
    expect(sectionOf('/settings/branches')).toBe('app');
    expect(sectionOf('/catalog/trust')).toBe('items');
  });

  it('groups.a-lookalike-path-is-not-a-match: /pos-anything is not the POS', () => {
    expect(sectionOf('/pos-anything')).toBeNull();
    expect(sectionOf('/pos/')).toBe('sales');
  });

  it('groups.the-nearest-parent-wins: a deeper item in another section takes the route', () => {
    // No two shipped sections overlap today, so the rule is proven on a
    // synthetic pair: without it, /catalog/trust would take whichever section
    // happened to be listed first.
    // The deeper item is listed FIRST on purpose: without the longest-match
    // rule the shallower one listed after it wins, which is the bug.
    const groups: NavGroup[] = [
      { key: 'app', labelKey: '', items: [{ href: '/catalog/trust', icon: 'health' }] },
      { key: 'sales', labelKey: '', items: [{ href: '/catalog', icon: 'catalog' }] },
    ];
    expect(sectionOf('/catalog/trust', groups)).toBe('app');
    expect(sectionOf('/catalog', groups)).toBe('sales');
  });

  it('groups.an-unknown-route-has-no-section: a new screen without a group is visibly ungrouped', () => {
    expect(sectionOf('/not-a-screen')).toBeNull();
    expect(groupOf('/not-a-screen')).toBeNull();
  });

  it('groups.every-route-is-in-a-section: nothing the shell declares is unreachable', () => {
    // Found in item 7 round 5: five routes (/catalog/trust, /setup, /roles,
    // /settings/branches, /tills) were declared in NAV_ITEMS and listed in no
    // section, so neither the sidebar nor the top bar could render them. Both
    // surfaces walk the sections, so an ungrouped route simply disappears.
    const grouped = new Set(NAV_GROUPS.flatMap((group) => group.items.map((item) => item.href)));
    const missing = NAV_ITEMS.filter((item) => !grouped.has(item.href)).map((item) => item.href);
    expect(missing).toEqual([]);
  });

  it('groups.one-icon-accessor: every declared route keeps the icon its section gives it', () => {
    // The icon map used to be built twice, in the sidebar and in the icon rail
    // (plan item 8's file list: "move it to a shared file or extend it").
    for (const group of NAV_GROUPS) {
      for (const item of group.items) {
        expect(iconOf(item.href), `${item.href}`).toBe(item.icon);
      }
    }
    expect(iconOf('/no-such-route')).toBeNull();
    expect(iconOf('/pos/')).toBeNull();
  });
});
