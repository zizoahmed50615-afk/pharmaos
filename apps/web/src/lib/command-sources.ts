/**
 * The command palette's sources (plan item 10).
 *
 * The plan is explicit that this builds nothing new on the server: "لوحة واحدة
 * تفتح بـ Ctrl+K وتجمع النتائج من مسارات موجودة أصلًا، بلا مسار جديد" - one
 * panel over four existing routes (POS search, the medication catalog, customers
 * and invoices) - and that every result is normalised to five fields before the
 * UI sees it: kind, id, title, subtitle, href.
 *
 * Two rules live here rather than in the component, because they are rules and
 * not drawing:
 * - a source the role has no permission for is never CALLED. The plan's edge
 *   case says the catalog source must not even be requested for a user without
 *   the items permission, so the filter happens when the source list is built.
 * - the 250ms debounce is the plan's number, exported so the component and its
 *   tests cite it instead of a magic value.
 */
import { hasPermission } from '@pharmaos/shared';

/** The plan's debounce, in milliseconds. */
export const PALETTE_DEBOUNCE_MS = 250;

/**
 * How many results one source may contribute.
 *
 * The plan does not name a number, so this is a judgement: a palette is for
 * jumping to a screen, not for browsing a hundred customers. Five rows per kind
 * keeps the panel a glance, and a kind that had more says so and offers the
 * screen itself, so nothing is hidden without a way through.
 */
export const PALETTE_MAX_PER_KIND = 5;

/** The four kinds, in the order the palette shows them. */
export const PALETTE_KINDS = ['pos', 'catalog', 'customers', 'invoices'] as const;
export type PaletteKind = (typeof PALETTE_KINDS)[number];

/** What every source must produce, whatever its own route returns. */
export interface PaletteResult {
  kind: PaletteKind;
  id: string;
  title: string;
  subtitle: string;
  href: string;
}

export interface PaletteSource {
  kind: PaletteKind;
  labelKey: string;
  permission: string;
  /** The screen this kind belongs to, for the "more" route and the result href. */
  href: string;
}

/**
 * The four sources, in the plan's order, each with the permission that gates it.
 *
 * The permissions are the ones the screens themselves use: the catalog needs
 * inventory.view, customers need customers.view, invoices (the returns screen,
 * which looks a sale up by invoice number) need sales.view, and the POS search
 * needs sales.create because that is what opening the sale screen requires.
 */
export const PALETTE_SOURCES: readonly PaletteSource[] = [
  { kind: 'pos', labelKey: 'palette.kind.pos', permission: 'sales.create', href: '/pos' },
  {
    kind: 'catalog',
    labelKey: 'palette.kind.catalog',
    permission: 'inventory.view',
    href: '/catalog',
  },
  {
    kind: 'customers',
    labelKey: 'palette.kind.customers',
    permission: 'customers.view',
    href: '/customers',
  },
  {
    kind: 'invoices',
    labelKey: 'palette.kind.invoices',
    permission: 'sales.view',
    href: '/returns',
  },
];

/** The sources a role may call at all. */
export function sourcesForRole(role: string | null | undefined): PaletteSource[] {
  return PALETTE_SOURCES.filter((source) => hasPermission(role, source.permission));
}

/** One group per kind that produced results, in the plan's kind order. */
export interface PaletteGroup {
  kind: PaletteKind;
  labelKey: string;
  results: PaletteResult[];
}

/**
 * Group results by kind, keeping the plan's order and each source's own order.
 *
 * A kind with no results gets no group: the palette never draws an empty
 * heading, and the empty state is a different thing (no results at all).
 */
export function groupResults(results: readonly PaletteResult[]): PaletteGroup[] {
  const groups: PaletteGroup[] = [];
  for (const source of PALETTE_SOURCES) {
    const mine = results.filter((result) => result.kind === source.kind);
    if (mine.length === 0) continue;
    groups.push({ kind: source.kind, labelKey: source.labelKey, results: mine });
  }
  return groups;
}

/** The results in the order the arrow keys walk them: group by group. */
export function flatResults(results: readonly PaletteResult[]): PaletteResult[] {
  return groupResults(results).flatMap((group) => group.results);
}
