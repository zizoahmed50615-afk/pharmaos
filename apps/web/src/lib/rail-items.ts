/**
 * The icon rail's six screens (plan item 8).
 *
 * The plan fixes both the list and the order in words: "قائمة ثابتة من ستة
 * مسارات: الأصناف، المشتريات، المبيعات، الكاش، العملاء، الفواتير" - and the
 * approved decision for this item says the order never follows usage, so this
 * module is an ordered constant, not a ranking.
 *
 * Two of the six need a note, because the plan names a screen and the app has
 * no route of that name:
 * - المبيعات is /pos: the screen where a sale is made. There is no separate
 *   "sales" route, and a rail button without a route must not be drawn
 *   (the item-18 decision: "أي زر بلا مسار لا يُرسم").
 * - الفواتير is /returns, the only invoice-addressed screen today: it looks a
 *   sale up by invoice number. When a dedicated invoices screen exists, this
 *   is the one entry to change.
 *
 * Everything else is read, not restated: the label and the permission come from
 * the same NAV_ITEMS entry the sidebar and the top bar use, and the colour is
 * the section tone the tab strip already paints with.
 */
import { hasPermission } from '@pharmaos/shared';
import type { IconName } from '@pharmaos/ui';

import { NAV_ITEMS } from './nav';
import { iconOf, toneOf } from './nav-groups';

/**
 * The owner's twelve, in his order (mock-up of 16 Dec), replacing the plan's six.
 *
 * Five of the twelve have no screen behind them yet. His ruling: draw them,
 * disabled and marked قريبًا, rather than hide them - he drew twelve and a rail
 * that silently drops five reads as the shell ignoring his design. When a route
 * lands, the slot becomes a link with no other change.
 */
export type RailSlot =
  | { kind: 'route'; href: string }
  | { kind: 'soon'; icon: IconName; labelKey: string };

export const RAIL_SLOTS: readonly RailSlot[] = [
  { kind: 'route', href: '/' },
  { kind: 'soon', icon: 'plus', labelKey: 'rail.slot.new' },
  { kind: 'route', href: '/notifications' },
  { kind: 'soon', icon: 'apps', labelKey: 'rail.slot.apps' },
  { kind: 'route', href: '/inventory' },
  { kind: 'route', href: '/cashier' },
  { kind: 'route', href: '/compliance' },
  { kind: 'soon', icon: 'calendar', labelKey: 'rail.slot.calendar' },
  { kind: 'route', href: '/returns' },
  { kind: 'route', href: '/pos' },
  { kind: 'route', href: '/reports' },
  { kind: 'soon', icon: 'flag', labelKey: 'rail.slot.targets' },
];

/** His count. A thirteenth icon would be a different design. */
export const RAIL_MAX = 12;

export interface RailItem {
  /** Route for a live slot; null for a slot with no screen behind it yet. */
  href: string | null;
  labelKey: string;
  icon: IconName;
  /** The section's colour token, the same one the tab strip uses. */
  tone: string;
  permission: string | null;
  soon: boolean;
}

const NAV_BY_HREF = new Map(NAV_ITEMS.map((item) => [item.href, item]));

/**
 * The icons a role may use, in the plan's order.
 *
 * An icon the role lacks permission for is absent, and the rest close up: the
 * plan asks for a rail with no gaps, not for placeholders.
 */
export function railItemsForRole(
  role: string | null | undefined,
  slots: readonly RailSlot[] = RAIL_SLOTS,
): RailItem[] {
  const items: RailItem[] = [];
  for (const slot of slots) {
    if (slot.kind === 'soon') {
      // No route, so no permission to check: it is drawn for everyone, and it
      // does nothing. That is the owner's call, and it is the only greyed state
      // the rail has.
      items.push({
        href: null,
        labelKey: slot.labelKey,
        icon: slot.icon,
        tone: '--tab-tone-none',
        permission: null,
        soon: true,
      });
      continue;
    }
    const nav = NAV_BY_HREF.get(slot.href);
    // null means the screen needs no grant (your own settings), so it is not a refusal.
    if (!nav || !role) continue;
    if (nav.permission !== null && !hasPermission(role, nav.permission)) continue;
    // A declared route that is not built yet is still not drawn: the rail has
    // no row to explain itself with, and a link to nothing is worse than absent.
    if (!nav.ready) continue;
    items.push({
      href: slot.href,
      labelKey: nav.labelKey,
      icon: iconOf(slot.href) ?? 'dashboard',
      tone: toneOf(slot.href),
      permission: nav.permission,
      soon: false,
    });
  }
  return items.slice(0, RAIL_MAX);
}
