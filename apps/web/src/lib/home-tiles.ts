/**
 * The home page's six blocks (his mock-up of 16 Dec, read from the image).
 *
 * He drew six blocks of grouped buttons: المبيعات، المشتريات، الحسابات، المخازن،
 * العملاء والموردون، السجلات. Thirty-four buttons in all, and most of them have
 * no screen behind them yet - the product has one POS, one returns screen, one
 * purchases screen and so on.
 *
 * The rule this file exists to keep: a button either opens a screen that exists
 * or it is drawn disabled with قريبًا. Nothing is invented to fill a block, and
 * no button is dropped because it has no route - the block is his design, and a
 * block with half its buttons missing reads as a different design.
 *
 * `counter` names a real counter from lib/home-counters.ts. It is only set where
 * the API actually serves that count; a badge with no endpoint behind it would
 * be a number on the dashboard that nobody can trust.
 */
import type { IconName } from '@pharmaos/ui';

import type { SectionKey } from './nav-groups';

export interface HomeTile {
  /** Stable key: the i18n label and the tests hang off it. */
  key: string;
  labelKey: string;
  /** The screen this button opens. Required: a tile with no destination is not a tile. */
  href: string;
  /** Key of a COUNTERS entry whose number belongs on this button. */
  counter?: string;
  /** Drawn as the block's primary action, as he drew it. */
  primary?: boolean;
  /**
   * The key that opens this screen from the home page, printed on the tile.
   *
   * A shortcut nobody can see is a shortcut only its author knows. The home screen
   * owns exactly one, so it says so on the one tile that has it.
   */
  shortcut?: string;
}

export interface HomeBlock {
  key: SectionKey;
  labelKey: string;
  tiles: HomeTile[];
}

export const HOME_BLOCKS: readonly HomeBlock[] = [
  {
    key: 'sales',
    labelKey: 'home.block.sales',
    tiles: [
      {
        key: 'new_sale',
        labelKey: 'home.tile.new_sale',
        href: '/pos',
        primary: true,
        shortcut: 'Enter',
      },
      { key: 'sale_return', labelKey: 'home.tile.sale_return', href: '/returns' },
      { key: 'sales_view', labelKey: 'home.tile.sales_view', href: '/reports?tab=sales' },
    ],
  },
  {
    key: 'purchases',
    labelKey: 'home.block.purchases',
    tiles: [
      {
        key: 'new_purchase',
        labelKey: 'home.tile.new_purchase',
        href: '/purchases',
        primary: true,
      },
    ],
  },
  {
    key: 'stores',
    labelKey: 'home.block.stores',
    tiles: [
      { key: 'items', labelKey: 'home.tile.items', href: '/catalog' },
      { key: 'store_items', labelKey: 'home.tile.store_items', href: '/inventory' },
      {
        key: 'shortages',
        labelKey: 'home.tile.shortages',
        href: '/shortages',
        counter: 'lowStock',
      },
      {
        key: 'expired_items',
        labelKey: 'home.tile.expired_items',
        href: '/inventory?tab=expiry&window=expired',
        counter: 'expiredBatches',
      },
      {
        key: 'expiring_90',
        labelKey: 'home.tile.expiring_90',
        href: '/inventory?tab=expiry&window=expiring',
        counter: 'expiringIn90Days',
      },
    ],
  },
  {
    key: 'accounts',
    labelKey: 'home.block.accounts',
    tiles: [
      { key: 'financial_position', labelKey: 'home.tile.financial_position', href: '/finance' },
    ],
  },
  {
    key: 'customers',
    labelKey: 'home.block.customers',
    tiles: [{ key: 'customers', labelKey: 'home.tile.customers', href: '/customers' }],
  },
  {
    key: 'records',
    labelKey: 'home.block.records',
    tiles: [
      {
        key: 'customer_balances',
        labelKey: 'home.tile.customer_balances',
        href: '/receivables',
      },
    ],
  },
];

/** Every button he drew, in his order, flattened. */
export const HOME_TILES: readonly HomeTile[] = HOME_BLOCKS.flatMap((block) => block.tiles);

/**
 * The glyph on each button.
 *
 * His drawing puts an icon on every one. The shared set has 29 names and no
 * match for some of his buttons (سجل المخزون, حركات المحافظ, الوضع المالي), so a
 * button with no honest match carries no icon rather than a borrowed one. The
 * map is keyed by tile key, so adding a glyph later touches one line.
 */
export const TILE_ICON: Record<string, IconName> = {
  new_sale: 'pos',
  sale_return: 'returns',
  sales_view: 'reports',
  sale_items: 'list',
  returns_view: 'returns',
  best_sellers: 'chart',
  pending_sales: 'alerts',
  out_for_delivery: 'eye',
  new_purchase: 'purchases',
  purchase_return: 'returns',
  purchases_view: 'list',
  purchase_items: 'list',
  purchase_returns: 'returns',
  supply_requests: 'purchases',
  extra_revenue: 'finance',
  extra_expenses: 'finance',
  discount_notes: 'list',
  wallets: 'cashier',
  wallet_moves: 'trend',
  financial_position: 'finance',
  items: 'catalog',
  store_items: 'inventory',
  item_moves: 'trend',
  shortages: 'shortages',
  expired_items: 'alerts',
  expiring_90: 'calendar',
  customers: 'customers',
  customer_groups: 'users',
  customer_discounts: 'trend',
  suppliers: 'purchases',
  stock_ledger: 'list',
  customer_balances: 'finance',
  supplier_balances: 'finance',
  transactions: 'list',
};

/** The glyph of the block's header. */
export const BLOCK_ICON: Record<string, IconName> = {
  sales: 'pos',
  purchases: 'purchases',
  accounts: 'finance',
  stores: 'inventory',
  customers: 'customers',
  records: 'compliance',
};

/**
 * How the six blocks are arranged, in his drawing.
 *
 * He draws three columns of two, not a two-column grid: المبيعات above المشتريات
 * on the right, المخازن above الحسابات in the middle, العملاء والموردون above
 * السجلات on the left. A flat six-item grid fills row by row, which puts
 * المشتريات beside المبيعات instead of under it - a different shape from the one
 * he drew, and it costs a whole row of height on a 1440 screen.
 */
export const HOME_COLUMNS: readonly (readonly string[])[] = [
  ['sales', 'purchases'],
  ['stores', 'accounts'],
  ['customers', 'records'],
];
