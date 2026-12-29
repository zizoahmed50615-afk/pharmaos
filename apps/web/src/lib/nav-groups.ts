/**
 * The one definition of the navigation's sections.
 *
 * The grouping lived inside sidebar.tsx, which meant the tab strip could not
 * colour a tab by section without a second copy of the same knowledge, and the
 * top-bar menus would have been a third. Extracted here so there is one list:
 * the sidebar renders it, the tab strip colours by it, the top bar's menus walk
 * it, and the icon rail reads its icons.
 *
 * The ten sections are the owner's own (mock-up of 16 Dec, his words and his
 * order): الأصناف، المبيعات، المخازن، العملاء، المشتريات، الحسابات، التقارير،
 * السجلات، شئون عاملين، إدارة التطبيق. They replace the five we had invented.
 * Every route the app declares is homed in exactly one of them - the test beside
 * this file fails if one is left out, because an ungrouped route is a screen
 * neither the sidebar nor the menus can reach.
 *
 * `home` is a section of one item on purpose: the dashboard stands above the
 * sections, and a tab for it should not borrow a colour from whichever section
 * happens to come first.
 */
import type { IconName } from '@pharmaos/ui';

export type SectionKey =
  | 'home'
  | 'items'
  | 'sales'
  | 'stores'
  | 'customers'
  | 'purchases'
  | 'accounts'
  | 'reports'
  | 'records'
  | 'hr'
  | 'app';

export interface NavGroup {
  /** Stable key: the colour token and the test names hang off this, not the label. */
  key: SectionKey;
  /** i18n key; empty for home, which is drawn without a section header. */
  labelKey: string;
  items: Array<{ href: string; icon: IconName }>;
  /**
   * A section the owner's shell draws before any screen exists behind it.
   *
   * شئون عاملين is the live case: he drew the menu, the product has no HR module
   * (the HR/contracts spec is still parked awaiting his approval). His ruling of
   * 16 Dec is that the menu stays visible and inert rather than being hidden, so
   * the shell can show him his own information architecture. Nothing may be
   * invented to fill it.
   */
  soon?: boolean;
}

export const NAV_GROUPS: readonly NavGroup[] = [
  { key: 'home', labelKey: '', items: [{ href: '/', icon: 'dashboard' }] },
  {
    key: 'items',
    labelKey: 'nav.group.items',
    items: [
      { href: '/catalog', icon: 'catalog' },
      { href: '/catalog/trust', icon: 'catalog_trust' },
    ],
  },
  {
    key: 'sales',
    labelKey: 'nav.group.sales',
    // الوصفات الطبية sits under المبيعات by his decision of 16 Dec: it is the
    // screen a sale opens when the customer hands over a prescription.
    items: [
      { href: '/pos', icon: 'pos' },
      { href: '/returns', icon: 'returns' },
      { href: '/prescriptions', icon: 'prescriptions' },
    ],
  },
  {
    key: 'stores',
    labelKey: 'nav.group.stores',
    items: [
      { href: '/inventory', icon: 'inventory' },
      { href: '/stocktake', icon: 'stocktake' },
      { href: '/shortages', icon: 'shortages' },
    ],
  },
  {
    key: 'customers',
    labelKey: 'nav.group.customers',
    items: [
      { href: '/customers', icon: 'customers' },
      { href: '/receivables', icon: 'receivables' },
    ],
  },
  {
    key: 'purchases',
    labelKey: 'nav.group.purchases',
    items: [{ href: '/purchases', icon: 'purchases' }],
  },
  {
    key: 'accounts',
    labelKey: 'nav.group.accounts',
    items: [
      { href: '/finance', icon: 'finance' },
      { href: '/cashier', icon: 'cashier' },
      { href: '/tills', icon: 'tills' },
    ],
  },
  {
    key: 'reports',
    labelKey: 'nav.group.reports',
    items: [
      { href: '/reports', icon: 'reports' },
      // A CHART, NOT THE REPORTS GLYPH. Two screens claiming one mark is two screens claiming
      // one identity, and at the floor the glyph IS the tab's name (nav-icon-identity.test.ts).
      { href: '/analytics', icon: 'chart' },
    ],
  },
  {
    key: 'records',
    labelKey: 'nav.group.records',
    // The section is named after the ledger, so the ledger is its first entry. Until
    // this route existed the section held one screen - the tax one - and every audited
    // operation in the product was write-only: recorded, chained, and readable by nobody.
    items: [
      { href: '/audit', icon: 'list' },
      { href: '/compliance', icon: 'compliance' },
    ],
  },
  // شؤون العاملين was drawn inert until the product had an HR screen behind it; the employee
  // directory is that screen, so the section now navigates instead of saying «قريبًا».
  // THE DIRECTORY TAKES THE GRID, AND THE ACCOUNT SCREEN KEEPS THE PEOPLE MARK. Two routes that
  // share a glyph are two tabs nobody can tell apart at the floor, where the glyph IS the name.
  // `users` has belonged to account administration since it existed, so it stays; the staff screen
  // draws a card per person, which is what this grid is.
  { key: 'hr', labelKey: 'nav.group.hr', items: [{ href: '/staff', icon: 'apps' }] },
  {
    key: 'app',
    labelKey: 'nav.group.app',
    items: [
      { href: '/alerts', icon: 'alerts' },
      { href: '/notifications', icon: 'notifications' },
      { href: '/system-health', icon: 'health' },
      { href: '/users', icon: 'users' },
      { href: '/roles', icon: 'roles' },
      // The person's own screen, and its mark is the text size itself: it is not the pharmacy's
      // settings gear and not a second list of people.
      { href: '/my-settings', icon: 'text_size' },
      // Privacy sits with the pharmacy's own configuration, not with the customer list: the person
      // being asked about is chosen on the screen, and the right belongs to the pharmacy.
      { href: '/privacy', icon: 'eye_off' },
      { href: '/settings', icon: 'settings' },
      { href: '/settings/branches', icon: 'branches' },
      { href: '/setup', icon: 'setup' },
      { href: '/devices', icon: 'devices' },
      { href: '/about', icon: 'about' },
    ],
  },
];

/**
 * The section a route belongs to, or null when no section claims it.
 *
 * A nested route belongs to the section of its nearest declared parent:
 * `/settings/branches` is admin because `/settings` is, and a tab for it must
 * not lose its colour for being one level deeper than the sidebar entry. The
 * match is on whole path segments, so `/pos-anything` is not `/pos`.
 */
export function sectionOf(
  href: string,
  groups: readonly NavGroup[] = NAV_GROUPS,
): SectionKey | null {
  const path = (href.split('?')[0] ?? href).replace(/\/+$/, '') || '/';
  let best: { key: SectionKey; length: number } | null = null;
  for (const group of groups) {
    for (const item of group.items) {
      const itemPath = item.href.replace(/\/+$/, '') || '/';
      const matches =
        itemPath === '/' ? path === '/' : path === itemPath || path.startsWith(`${itemPath}/`);
      if (matches && (best === null || itemPath.length > best.length)) {
        best = { key: group.key, length: itemPath.length };
      }
    }
  }
  return best?.key ?? null;
}

/**
 * The colour of each section, as the name of a CSS custom property.
 *
 * A tab that is one of ten identical greys tells the cashier nothing; the plan
 * asks for a colour that is constant for every screen in a section, so a glance
 * says "this is stock" or "this is money" without reading the label. The values
 * are token NAMES, not colours: the palette lives in globals.css beside every
 * other colour in the app, so the dark theme can re-point them without touching
 * a component.
 */
export const SECTION_TONE: Record<SectionKey, string> = {
  home: '--tab-tone-home',
  items: '--tab-tone-items',
  sales: '--tab-tone-sales',
  stores: '--tab-tone-stores',
  customers: '--tab-tone-customers',
  purchases: '--tab-tone-purchases',
  accounts: '--tab-tone-accounts',
  reports: '--tab-tone-reports',
  records: '--tab-tone-records',
  hr: '--tab-tone-hr',
  app: '--tab-tone-app',
};

/**
 * The icon of a route, or null when no section declares one.
 *
 * The icon map used to be built twice - once in the sidebar, once in the icon
 * rail - from the same list. The plan's file list for item 8 says to move it
 * "to a shared file or extend it", so this is the one accessor: the rail, the
 * sidebar and anything else that draws a route's icon reads it here.
 */
export function iconOf(href: string, groups: readonly NavGroup[] = NAV_GROUPS): IconName | null {
  for (const group of groups) {
    for (const item of group.items) {
      if (item.href === href) return item.icon;
    }
  }
  return null;
}

/** The tone for a route, falling back to the neutral token no section claims. */
export function toneOf(href: string): string {
  const key = sectionOf(href);
  return key === null ? '--tab-tone-none' : (SECTION_TONE[key] ?? '--tab-tone-none');
}

/** The group object itself, for callers that need its label or items. */
export function groupOf(href: string, groups: readonly NavGroup[] = NAV_GROUPS): NavGroup | null {
  const key = sectionOf(href, groups);
  return key === null ? null : (groups.find((g) => g.key === key) ?? null);
}
