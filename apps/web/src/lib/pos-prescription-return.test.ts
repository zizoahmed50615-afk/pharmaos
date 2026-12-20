/**
 * POS acceptance path, state level: the live sale across the prescription route.
 *
 * The plan's acceptance criterion for the sale tab is behavioural: ring items,
 * open the prescription screen, come back, and the sale is still there with the
 * same lines and the same prescription links. The full version of that needs the
 * running app, an API and a database, so it is not claimed here.
 *
 * What is claimed here is the half that lives in the client: the sale is held in
 * a store keyed by the tab, opening the prescription route does not touch it,
 * returning does not reset it, and a full strip never evicts it. That is exactly
 * the state the page reads back when it remounts, so a failure here is a real
 * failure of the journey, while a pass here is not yet proof of the journey.
 */

import { beforeEach, describe, expect, it } from 'vitest';

import { type CartLine, cartKeyForTab, syncTabDirty, usePosCarts } from '@/lib/pos-cart-store';
import { fromParkedLines, toParkedLines } from '@/lib/parked-cart';
import { MAX_TABS, POS_HREF, useTabs } from '@/lib/tabs-store';

const PRESCRIPTIONS_HREF = '/prescriptions';

const line = (over: Partial<CartLine> = {}): CartLine => ({
  medicationId: 'med-paracetamol',
  name: 'Paracetamol 500',
  shelfLocation: 'A-3-2',
  levels: [],
  packagingId: 'pack-box-20',
  unitName: 'box',
  unitPrice: '24.00',
  qty: '2',
  requiresPrescription: false,
  controlled: false,
  prescriptionItemId: null,
  prescriptionRemainingHint: null,
  expiryWarning: null,
  ...over,
});

const SALE: CartLine[] = [
  line(),
  line({
    medicationId: 'med-amoxicillin',
    name: 'Amoxicillin 500',
    packagingId: 'pack-box-16',
    unitPrice: '54.00',
    qty: '1',
    requiresPrescription: true,
    prescriptionItemId: 'rx-item-77',
    prescriptionRemainingHint: '1 of 2 remaining',
  }),
];

const cartFor = (key: string) => usePosCarts.getState().carts[key] ?? [];

const snapshot = (key: string) => JSON.parse(JSON.stringify(cartFor(key))) as CartLine[];

const openPosSale = () => {
  useTabs.getState().openTab({ href: POS_HREF, titleKey: 'nav.pos' });
  usePosCarts.getState().setLines(POS_HREF, SALE);
  syncTabDirty(POS_HREF, cartFor(POS_HREF));
};

describe('POS acceptance: the sale across the prescription route', () => {
  beforeEach(() => {
    useTabs.getState().reset();
    usePosCarts.getState().reset();
  });

  it('pos.sale-survives-opening-the-prescription-screen: same lines, same links', () => {
    openPosSale();
    const before = snapshot(POS_HREF);
    expect(before).toHaveLength(2);

    useTabs.getState().openTab({ href: PRESCRIPTIONS_HREF, titleKey: 'nav.prescriptions' });
    expect(useTabs.getState().activeId).toBe(PRESCRIPTIONS_HREF);

    // The prescription screen is a different tab; it must not read or write the
    // sale's key, and the sale must be byte-identical while it is open.
    expect(snapshot(POS_HREF)).toEqual(before);
  });

  it('pos.sale-survives-returning-to-the-pos-tab: nothing reset on the way back', () => {
    openPosSale();
    const before = snapshot(POS_HREF);

    useTabs.getState().openTab({ href: PRESCRIPTIONS_HREF, titleKey: 'nav.prescriptions' });
    useTabs.getState().activateTab(POS_HREF);

    expect(useTabs.getState().activeId).toBe(POS_HREF);
    expect(snapshot(POS_HREF)).toEqual(before);
    expect(cartFor(POS_HREF)[1]?.prescriptionItemId).toBe('rx-item-77');
    expect(cartFor(POS_HREF)[1]?.prescriptionRemainingHint).toBe('1 of 2 remaining');
    expect(cartFor(POS_HREF)[0]?.qty).toBe('2');
  });

  it('pos.adding-a-line-keeps-the-lines-already-rung: the sale grows, never restarts', () => {
    openPosSale();
    const before = snapshot(POS_HREF);
    const extra = line({ medicationId: 'med-vitamin-d', name: 'Vitamin D 5000', qty: '1' });

    usePosCarts.getState().setLines(POS_HREF, (prev) => [...prev, extra]);
    syncTabDirty(POS_HREF, cartFor(POS_HREF));

    const after = cartFor(POS_HREF);
    expect(after).toHaveLength(before.length + 1);
    expect(after.slice(0, before.length)).toEqual(before);
    expect(after[after.length - 1]?.medicationId).toBe('med-vitamin-d');
  });

  it('pos.closing-a-non-active-tab-keeps-the-cashier-on-the-sale: active tab unchanged', () => {
    openPosSale();
    const before = snapshot(POS_HREF);

    useTabs.getState().openTab({ href: '/filler-close', titleKey: 'nav.reports' });
    useTabs.getState().activateTab(POS_HREF);
    useTabs.getState().closeTab('/filler-close');

    expect(useTabs.getState().activeId).toBe(POS_HREF);
    expect(snapshot(POS_HREF)).toEqual(before);
  });

  it('pos.parked-round-trip-keeps-the-prescription-link: pausing and resuming loses nothing', () => {
    const sale = [
      line(),
      line({
        medicationId: 'med-amoxicillin',
        requiresPrescription: true,
        prescriptionItemId: 'rx-item-77',
        prescriptionRemainingHint: '1 of 2 remaining',
      }),
    ];

    const resumed = fromParkedLines(toParkedLines(sale));

    expect(resumed.map((l) => l.prescriptionItemId)).toEqual([null, 'rx-item-77']);
    expect(resumed[1]?.prescriptionRemainingHint).toBe('1 of 2 remaining');
    expect(resumed[1]?.requiresPrescription).toBe(true);
  });

  it('pos.parked-round-trip-keeps-prices-and-quantities: the till must not lose money', () => {
    const sale = [
      line({ unitPrice: '24.00', qty: '2' }),
      line({ medicationId: 'med-b', unitPrice: '54.00', qty: '1' }),
    ];

    const resumed = fromParkedLines(toParkedLines(sale));

    expect(resumed.map((l) => l.unitPrice)).toEqual(['24.00', '54.00']);
    expect(resumed.map((l) => l.qty)).toEqual(['2', '1']);
  });

  it('pos.parked-round-trip-keeps-the-unit-levels: the resumed sale is the one that was paused', () => {
    const sale = [
      line({
        levels: [
          {
            id: 'lvl-1',
            level: 1,
            name_ar: 'شريط',
            selling_price: '2.00',
            is_default_sale: true,
          },
        ],
      }),
    ];

    const resumed = fromParkedLines(toParkedLines(sale));

    expect(resumed[0]?.levels).toHaveLength(1);
    expect(resumed[0]?.levels[0]?.id).toBe('lvl-1');
    expect(resumed[0]?.levels[0]?.is_default_sale).toBe(true);
  });

  it('pos.unfinished-sale-is-never-evicted: a full strip refuses rather than drops it', () => {
    openPosSale();
    const before = snapshot(POS_HREF);
    expect(useTabs.getState().tabs.find((tab) => tab.id === POS_HREF)?.dirty).toBe(true);

    // Fill the strip with clean tabs, then keep opening more while the sale is open.
    for (let i = 0; i < MAX_TABS + 2; i += 1) {
      useTabs.getState().openTab({ href: `/filler-${i}`, titleKey: 'nav.reports' });
    }

    const saleTab = useTabs.getState().tabs.find((tab) => tab.id === POS_HREF);
    expect(saleTab).toBeTruthy();
    expect(saleTab?.dirty).toBe(true);
    expect(snapshot(POS_HREF)).toEqual(before);
  });

  it('pos.two-sales-never-share-a-cart: each tab keeps its own lines', () => {
    openPosSale();
    const saleSnapshot = snapshot(cartKeyForTab(POS_HREF));

    useTabs.getState().openTab({ href: PRESCRIPTIONS_HREF, titleKey: 'nav.prescriptions' });
    const rxKey = cartKeyForTab(PRESCRIPTIONS_HREF);
    usePosCarts.getState().setLines(rxKey, [line({ medicationId: 'rx-only' })]);

    expect(cartKeyForTab(POS_HREF)).not.toBe(rxKey);
    expect(snapshot(cartKeyForTab(POS_HREF))).toEqual(saleSnapshot);
    expect(cartFor(rxKey)).toHaveLength(1);
    expect(cartFor(rxKey)[0]?.medicationId).toBe('rx-only');
  });
});
