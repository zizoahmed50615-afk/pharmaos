/**
 * The rail's six screens, before anything draws them (plan item 8, round 1).
 *
 * The plan's own test names for this item are rail.order-stable and
 * rail.filters-by-permission; both live here, on the model, so the component
 * round cannot pass by drawing a right-looking rail from a wrong list.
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
import { iconOf, toneOf } from './nav-groups';
import { RAIL_MAX, RAIL_SLOTS, railItemsForRole } from './rail-items';

/** Same rule as the menus: the session's permission set decides, so the test puts the role's set in place first. */
const asRole = (role: string | null) =>
  setEffectivePermissions(
    role ? Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)) : [],
  );

const ROLES = [
  'super_admin',
  'branch_manager',
  'pharmacist',
  'cashier',
  'data_entry',
  'viewer',
] as const;

const permissionOf = (href: string) => NAV_ITEMS.find((item) => item.href === href)?.permission;

describe('icon rail: six screens, one order', () => {
  const LIVE = RAIL_SLOTS.filter((slot) => slot.kind === 'route').map((slot) => slot.href);

  it('rail.order-stable: the order never follows usage', () => {
    asRole('super_admin');
    // Every role sees his twelve in his order: nothing is ever promoted,
    // demoted, or moved by how often it is opened. A route-less slot is drawn
    // for everyone, so the count is always twelve unless a role lacks a
    // permission for a live slot.
    for (const role of [...ROLES, null]) {
      asRole(role);
      const items = railItemsForRole(role);
      expect(items.length).toBeLessThanOrEqual(RAIL_MAX);
      const shown = items.filter((item) => item.href !== null).map((item) => item.href as string);
      const positions = shown.map((href) => LIVE.indexOf(href));
      expect(positions, `${role}: rail order drifted`).toEqual(
        [...positions].sort((a, b) => a - b),
      );
      // The route-less slots are always present, in their own places: four of
      // his twelve (+ , grid, calendar, flag). Eight of the twelve map to a
      // screen; the earlier count of five was mine and was wrong.
      expect(items.filter((item) => item.soon)).toHaveLength(4);
    }
    asRole('super_admin');
    expect(
      railItemsForRole('super_admin')
        .filter((item) => item.href !== null)
        .map((item) => item.href),
    ).toEqual(LIVE);
  });

  it('rail.filters-by-permission: an icon the role cannot use is absent, not greyed', () => {
    for (const role of [...ROLES, null]) {
      asRole(role);
      const shown = railItemsForRole(role)
        .filter((item) => item.href !== null)
        .map((item) => item.href as string);
      const expected = LIVE.filter((href) => {
        const permission = permissionOf(href);
        // A null code is a screen every signed-in role may open (/my-settings).
        return permission === null || (permission !== undefined && hasPermission(role, permission));
      });
      expect(shown, `${role}`).toEqual(expected);
    }
    // A viewer cannot open a sale, so the rail has no sale icon at all.
    asRole('viewer');
    expect(railItemsForRole('viewer').map((item) => item.href)).not.toContain('/pos');
    asRole('cashier');
    expect(railItemsForRole('cashier').map((item) => item.href)).toContain('/pos');
  });

  it('rail.every-icon-is-a-real-screen-with-a-label-and-a-colour', () => {
    for (const item of railItemsForRole('super_admin')) {
      if (item.href === null) continue;
      const nav = NAV_ITEMS.find((entry) => entry.href === item.href);
      expect(nav, `${item.href} is not a declared route`).toBeDefined();
      expect(item.labelKey).toBe(nav?.labelKey);
      expect(item.permission).toBe(nav?.permission);
      // The plan: a small label under every icon, and the section's colour.
      expect(item.tone).toBe(toneOf(item.href));
      // The icon is the one the route's section declares, through the single
      // accessor the sidebar reads too - not a placeholder that looks fine.
      expect(item.icon).toBe(iconOf(item.href));
    }
  });

  it('rail.is-his-twelve: the list is fixed at twelve, not a ranking that grows', () => {
    expect(RAIL_SLOTS).toHaveLength(RAIL_MAX);
    // No slot repeats a route: two icons for one screen would be a design bug.
    const routes = LIVE.filter((href): href is string => typeof href === 'string');
    expect(new Set(routes).size).toBe(routes.length);
  });

  it('rail.every-icon-is-also-a-destination-in-the-top-bar: two surfaces, one promise', () => {
    // A rail icon that the menus hide would be the shell disagreeing with
    // itself about who may go where. The rail is the narrower surface, so its
    // set must be inside the menus' set for every role.
    for (const role of [...ROLES, null]) {
      asRole(role);
      const menus = [
        ...(homeHrefForRole(role) ? [homeHrefForRole(role) as string] : []),
        ...menusForRole(role).flatMap((menu) => menu.items.map((item) => item.href)),
      ];
      for (const item of railItemsForRole(role)) {
        // A route-less slot promises nothing, so it is exempt: there is no
        // destination for the menus to agree with.
        if (item.href === null) continue;
        expect(menus, `${role}: rail offers ${item.href}, menus do not`).toContain(item.href);
      }
    }
  });

  it('rail.never-an-icon-for-a-route-that-does-not-exist: no dead button', () => {
    asRole('super_admin');
    // The rail has no greyed state, so an icon must open a screen. This proves
    // the unknown-route half. The ready=false half is a guard with no live case
    // today - no declared route carries ready:false - so removing it changes
    // nothing yet and its mutation survives as equivalent; it exists so the
    // first not-built route added to the rail's six cannot become a dead icon.
    const items = railItemsForRole('super_admin', [
      { kind: 'route', href: '/catalog' },
      { kind: 'route', href: '/not-built' },
    ]);
    expect(items.map((item) => item.href)).toEqual(['/catalog']);
  });
});

describe('one screen, one name', () => {
  it('every rail route is homed in exactly one bar section', () => {
    const routeSlots = RAIL_SLOTS.filter((slot) => slot.kind === 'route');
    for (const slot of routeSlots) {
      const homes = NAV_GROUPS.filter((group) =>
        group.items.some((item) => item.href === (slot as { href: string }).href),
      );
      expect(
        homes,
        `${(slot as { href: string }).href} must be reachable from the bar`,
      ).toHaveLength(1);
    }
  });

  it('a rail item carries the same words as the bar leaf that owns the route', () => {
    // The rail reads its label from NAV_ITEMS by href, so this is a structural
    // guarantee rather than a coincidence - the test fails the day someone
    // gives the rail its own label map.
    for (const item of railItemsForRole('owner')) {
      if (!item.href) continue;
      const leaf = NAV_ITEMS.find((entry) => entry.href === item.href);
      expect(leaf, `${item.href} has no leaf`).toBeTruthy();
      expect(item.labelKey).toBe(leaf!.labelKey);
    }
  });
});
