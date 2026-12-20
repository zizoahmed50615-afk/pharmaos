/**
 * The top bar's menus, derived from the one navigation definition (plan item 7).
 *
 * The plan asks for a top bar of grouped dropdown menus, and it asks for the
 * existing sidebar grouping to MOVE into them rather than be rebuilt beside
 * them. So this module does not define a second grouping: it reads NAV_GROUPS
 * and NAV_ITEMS, the same two lists the sidebar reads, and shapes them into
 * menus. When item 8 adds the icon rail and the sidebar keeps only the rare
 * routes, all three read the same source.
 *
 * Three rules the plan states outright, and this module enforces rather than
 * leaves to the component:
 * - an item the role may not use is not in the menu at all;
 * - a menu with nothing left in it is not shown, in any permission state;
 * - the dashboard is not a menu. It is one screen, and the approved decision
 *   keeps it as a single control above the menus rather than a dropdown with
 *   one item in it.
 */
import { hasPermission } from '@pharmaos/shared';

import { NAV_ITEMS, type NavItem } from './nav';
import { NAV_GROUPS, type SectionKey } from './nav-groups';

export interface MenuItem {
  href: string;
  labelKey: string;
  permission: string;
  /** False for a route that exists but is not built yet; the menu shows it greyed. */
  ready: boolean;
}

export interface Menu {
  key: SectionKey;
  labelKey: string;
  items: MenuItem[];
  /**
   * A menu the owner drew before the product has a screen behind it. His ruling
   * of 16 Dec: it stays visible and does nothing, rather than being hidden, so
   * the shell shows his own information architecture. شئون عاملين is the case.
   */
  inert?: boolean;
}

const ITEMS_BY_HREF = new Map(NAV_ITEMS.map((item) => [item.href, item]));

function toMenuItem(nav: NavItem): MenuItem {
  return {
    href: nav.href,
    labelKey: nav.labelKey,
    permission: nav.permission ?? '',
    ready: nav.ready,
  };
}

/** A screen with no permission code is drawn for everyone: /my-settings is the person's own. */
function maySee(role: string | null | undefined, nav: NavItem): boolean {
  // No role at all is no session, and no session sees nothing - fail closed, as everywhere.
  if (!role) return false;
  return nav.permission === null || hasPermission(role, nav.permission);
}

/**
 * The menus a role can actually use, in the sidebar's own order.
 *
 * `role` is the same value the sidebar passes to hasPermission, so the two
 * surfaces cannot disagree about what a cashier may see. It is typed as the
 * plain string the session carries (SessionUser.role) rather than the
 * SystemRoleCode union: hasPermission already takes a string, and narrowing at
 * every call site would need a cast that asserts more than the API guarantees.
 */
export function menusForRole(role: string | null | undefined): Menu[] {
  const menus: Menu[] = [];
  for (const group of NAV_GROUPS) {
    if (group.key === 'home') continue; // the dashboard is one control, not a menu
    const items = group.items
      .map((entry) => ITEMS_BY_HREF.get(entry.href))
      .filter((nav): nav is NavItem => Boolean(nav))
      .filter((nav) => maySee(role, nav))
      .map(toMenuItem);
    if (items.length === 0) {
      // No route at all: drawn, inert. A menu that HAS routes but none the role
      // may use is still not drawn - that is a permission matter, not a
      // not-built-yet matter.
      if (group.items.length === 0) {
        menus.push({ key: group.key, labelKey: group.labelKey, items: [], inert: true });
      }
      continue;
    }
    menus.push({ key: group.key, labelKey: group.labelKey, items });
  }
  return menus;
}

/** The dashboard control's own route, if the role may open it. */
export function homeHrefForRole(role: string | null | undefined): string | null {
  const home = NAV_GROUPS.find((group) => group.key === 'home');
  const nav = home ? ITEMS_BY_HREF.get(home.items[0]?.href ?? '') : undefined;
  if (!nav) return null;
  return maySee(role, nav) ? nav.href : null;
}
