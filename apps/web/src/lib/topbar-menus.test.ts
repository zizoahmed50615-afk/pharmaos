/**
 * The menus are the sidebar's grouping, seen from the top bar (plan item 7, round 1).
 */
import {
  PERMISSIONS,
  hasPermission,
  setEffectivePermissions,
  systemRoleHasPermission,
} from '@pharmaos/shared';
import { describe, expect, it } from 'vitest';

import { NAV_ITEMS } from './nav';
import { NAV_GROUPS } from './nav-groups';
import { homeHrefForRole, menusForRole } from './topbar-menus';

const ROLES = [
  'super_admin',
  'branch_manager',
  'pharmacist',
  'cashier',
  'data_entry',
  'viewer',
] as const;

/** The rail and the menus gate on the SESSION's permission set, so a test that asks about a role has to put that
 * role's set in place first - the way the shell does when the session loads. Derived from the static matrix. */
const asRole = (role: string | null) =>
  setEffectivePermissions(
    role ? Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)) : [],
  );

describe('top bar menus: one source, three rules', () => {
  it('menus.cover-every-route-once: nothing is dropped and nothing is duplicated', () => {
    for (const role of ROLES) {
      asRole(role);
      const inMenus = menusForRole(role).flatMap((m) => m.items.map((i) => i.href));
      const home = homeHrefForRole(role);
      const seen = [...inMenus, ...(home ? [home] : [])];
      expect(new Set(seen).size, `${role} shows a route twice`).toBe(seen.length);
      for (const href of seen) {
        expect(
          NAV_ITEMS.some((n) => n.href === href),
          `${role}: ${href} is not a route`,
        ).toBe(true);
      }
    }
  });

  it('menus.no-empty-menu-in-any-permission-state: a cashier sees menus, not placeholders', () => {
    // The owner's ruling of 16 Dec: a menu with no route behind it is DRAWN and
    // inert (شئون عاملين), so the rule is no longer "never empty" - it is "empty
    // only when the section declares no routes at all, and then it is marked
    // inert". An empty menu that is not marked inert would be a bug.
    for (const role of ROLES) {
      asRole(role);
      for (const menu of menusForRole(role)) {
        const group = NAV_GROUPS.find((g) => g.key === menu.key);
        if (menu.items.length === 0) {
          expect(group?.items.length, `${role}: ${menu.key} is empty but has routes`).toBe(0);
          expect(menu.inert, `${role}: ${menu.key} is empty and not marked inert`).toBe(true);
        }
      }
    }
    // THE STAFF SECTION IS LIVE NOW. It was drawn inert for every role because it had no route;
    // the employee page landed, so it is a menu with items for the roles that may open it, and
    // absent for the ones that may not - which is the same rule the empty-menu loop above states.
    for (const role of ROLES) {
      asRole(role);
      const hr = menusForRole(role).find((m) => m.key === 'hr');
      if (!hr) continue; // not offered to this role at all: absent, which is the rule
      expect(
        hr.inert ?? false,
        `${role}: the staff section has a route, so it cannot be inert`,
      ).toBe(false);
      expect(hr.items.length, `${role}: the staff section is drawn with no items`).toBeGreaterThan(
        0,
      );
    }
  });

  it('menus.an-unpermitted-item-is-absent: not greyed, absent', () => {
    asRole('cashier');
    const cashier = menusForRole('cashier').flatMap((m) => m.items.map((i) => i.href));
    expect(cashier).not.toContain('/users');
    expect(cashier).toContain('/pos');
  });

  it('menus.the-dashboard-is-not-a-menu: one screen is one control', () => {
    for (const role of ROLES) {
      asRole(role);
      expect(menusForRole(role).some((m) => m.key === 'home')).toBe(false);
    }
    expect(homeHrefForRole('cashier')).toBe('/');
  });

  it('menus.order-follows-the-sidebar: a menu is where the section already was', () => {
    asRole('super_admin');
    const keys = menusForRole('super_admin').map((m) => m.key);
    const expected = NAV_GROUPS.filter((g) => g.key !== 'home').map((g) => g.key);
    expect(keys).toEqual(expected);
  });

  it('menus.equal-the-sidebars-destinations-for-every-role: two surfaces, one set', () => {
    // The plan's words are "same destinations as the sidebar". The sidebar's
    // rule is one line in components/sidebar.tsx:
    //   NAV_ITEMS.filter((item) => hasPermission(role, item.permission))
    // Restated here on purpose: if that rule changes, this test should fail
    // rather than silently agree with a stale copy.
    // A null code means "no grant to hold" (/my-settings), which is still a signed-in screen: no
    // role at all is no session, and no session sees nothing.
    const sidebarFor = (role: string | null) =>
      NAV_ITEMS.filter((item) =>
        item.permission === null ? Boolean(role) : hasPermission(role, item.permission),
      ).map((item) => item.href);

    for (const role of [...ROLES, null]) {
      // Install the role's set first: without this the loop inherits the previous role's set, and
      // the `null` case was comparing super_admin's sidebar against a signed-out top bar - the one
      // comparison in the file that could not fail for the reason it exists.
      asRole(role);
      const home = homeHrefForRole(role);
      const fromMenus = menusForRole(role).flatMap((m) => m.items.map((i) => i.href));
      const topbar = [...(home ? [home] : []), ...fromMenus].sort();
      expect(topbar, `${role}: top bar and sidebar disagree`).toEqual(sidebarFor(role).sort());
    }
  });
});
