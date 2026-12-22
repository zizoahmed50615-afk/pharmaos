/**
 * A TAB IS NAMED AFTER THE THING IT SHOWS, NOT AFTER ITS URL SEGMENT.
 *
 * The defect these prove: a customer's tab read `1-4976-4920-b2b0-69752673c3a8` - the record's id,
 * cut off by the chip - because the strip had nothing but the address to name it from. The fix is a
 * per-route registration plus a name the page publishes, and every rule below is one a special case
 * for customers would have missed:
 *
 *  - a registered route reads the KIND of record before any name arrives, never the id;
 *  - a name published by the page replaces it, in place;
 *  - a name withdrawn (erased, deleted, not found) goes back to the kind, not to a stale name;
 *  - a route with no registration and no navigation entry reads a word, never a path segment;
 *  - a long name is handed over whole - the chip truncates it, the resolver does not.
 */
import { describe, expect, it, beforeEach } from 'vitest';

import { TAB_TITLE_SOURCES, matchTabTitleSource, routeOf } from './tab-titles';
import { useTabs } from './tabs-store';

const { tabLabel } = await import('@/components/tab-bar');

// The id from the frame this was found on, kept as-is: it is the thing that must not reach a tab.
const CUSTOMER_ID = '1-4976-4920-b2b0-69752673c3a8';
const CUSTOMER_HREF = `/customers/${CUSTOMER_ID}`;

describe('the per-route title registry', () => {
  it('tabs.a-record-route-registers-the-kind-it-shows: customer, employee, and nothing invented', () => {
    expect(matchTabTitleSource(CUSTOMER_HREF)?.kindKey).toBe('tabs.kind.customer');
    expect(matchTabTitleSource('/staff/abc-123')?.kindKey).toBe('tabs.kind.employee');
  });

  it('tabs.a-view-inside-a-record-route-keeps-its-kind: the query is not part of the route', () => {
    expect(routeOf(`${CUSTOMER_HREF}?tab=ledger`)).toBe(CUSTOMER_HREF);
    expect(matchTabTitleSource(`${CUSTOMER_HREF}?tab=ledger`)?.kindKey).toBe('tabs.kind.customer');
  });

  it('tabs.a-registration-does-not-claim-its-list-or-a-deeper-route', () => {
    // /customers is the list and is named by its navigation entry; /customers/<id>/edit is a screen
    // of its own. A prefix match would swallow both, which is the mistake a `startsWith` makes.
    expect(matchTabTitleSource('/customers')).toBeNull();
    expect(matchTabTitleSource(`${CUSTOMER_HREF}/edit`)).toBeNull();
    expect(matchTabTitleSource('/pos')).toBeNull();
  });

  it('tabs.every-registration-names-a-kind-and-a-route-with-a-parameter', () => {
    for (const source of TAB_TITLE_SOURCES) {
      expect(source.kindKey).toMatch(/^tabs\.kind\./);
      expect(source.pattern).toMatch(/\/:/);
    }
  });
});

describe('what the strip reads', () => {
  beforeEach(() => {
    useTabs.getState().reset();
  });

  it('tabs.before-the-data-arrives-the-tab-reads-the-kind: never the id', () => {
    const label = tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, null);
    expect(label).toBe('عميل');
    expect(label).not.toContain(CUSTOMER_ID);
    expect(label).not.toContain('customers');
  });

  it('tabs.a-published-name-wins-over-the-kind: the person, not the record type', () => {
    expect(tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, 'أحمد محمود')).toBe(
      'أحمد محمود',
    );
  });

  it('tabs.a-long-name-is-not-cut-here: the chip owns the width', () => {
    const long = 'أحمد محمود عبد الرحمن السيد الششتاوي';
    expect(tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, long)).toBe(long);
  });

  it('tabs.a-route-with-no-registration-keeps-its-page-name: the sidebar name, not the path', () => {
    expect(tabLabel({ href: '/pos', titleKey: 'nav.pos' })).toBe('نقطة البيع');
    expect(tabLabel({ href: '/pos', titleKey: 'nav.pos' })).not.toContain('/pos');
  });

  it('tabs.a-launcher-tab-keeps-the-name-he-chose: الرئيسية, not a blank', () => {
    expect(tabLabel({ href: '/#1', titleKey: 'nav.home' })).toBe('الرئيسية');
  });

  it('tabs.a-route-nobody-named-reads-a-word: never a path segment', () => {
    const label = tabLabel({ href: '/design/light', titleKey: '' });
    expect(label).toBe('شاشة');
    expect(label).not.toContain('design');
    expect(label).not.toContain('/');
  });
});

describe('two tabs, one name', () => {
  it('tabs.a-lone-tab-carries-no-hint: the phone number is not clutter on a single tab', () => {
    expect(tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, 'محمد أحمد', '4567', false)).toBe(
      'محمد أحمد',
    );
  });

  it('tabs.a-collision-adds-the-hint: two records called the same thing stay tellable apart', () => {
    expect(tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, 'محمد أحمد', '4567', true)).toBe(
      'محمد أحمد · 4567',
    );
  });

  it('tabs.the-collision-key-is-what-the-tab-shows: two names that differ only in the middle still collide', () => {
    // The strip compares the visible skeleton (first token + family name), because that is what a narrow
    // chip shows: «أحمد محمد الششتاوي» and «أحمد علي الششتاوي» both read «أحمد … الششتاوي».
    const a = tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, 'أحمد محمد الششتاوي', '1111', true);
    const b = tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, 'أحمد علي الششتاوي', '2222', true);
    expect(a).not.toBe(b);
    expect(a).toContain('1111');
    expect(b).toContain('2222');
  });

  it('tabs.a-collision-with-no-hint-keeps-the-name: never a bare separator', () => {
    expect(tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, 'محمد أحمد', null, true)).toBe(
      'محمد أحمد',
    );
  });
});

describe('the published name, in the store', () => {
  beforeEach(() => {
    useTabs.getState().reset();
  });

  it('tabs.a-page-names-a-tab-that-exists-and-the-label-follows-in-place', () => {
    useTabs.getState().openTab({ href: CUSTOMER_HREF, titleKey: 'nav.customers' });
    expect(useTabs.getState().names[CUSTOMER_HREF] ?? null).toBeNull();

    useTabs.getState().setTabName(CUSTOMER_HREF, 'منى فتحي');
    expect(useTabs.getState().names[CUSTOMER_HREF]).toBe('منى فتحي');
    // The tab itself is untouched: the label is derived, so there is one place that decides it.
    expect(useTabs.getState().tabs).toHaveLength(1);

    useTabs.getState().setTabName(CUSTOMER_HREF, 'منى فتحي إبراهيم');
    expect(useTabs.getState().names[CUSTOMER_HREF]).toBe('منى فتحي إبراهيم');
  });

  it('tabs.a-withdrawn-name-leaves-the-kind-behind: a deleted record keeps no stale name', () => {
    useTabs.getState().openTab({ href: CUSTOMER_HREF, titleKey: 'nav.customers' });
    useTabs.getState().setTabName(CUSTOMER_HREF, 'منى فتحي');
    useTabs.getState().setTabName(CUSTOMER_HREF, null);

    expect(tabLabel({ href: CUSTOMER_HREF, titleKey: 'nav.customers' }, useTabs.getState().names[CUSTOMER_HREF] ?? null)).toBe('عميل');
  });

  it('tabs.the-hint-travels-with-the-name-and-goes-with-it', () => {
    useTabs.getState().setTabName(CUSTOMER_HREF, 'محمد أحمد', '4567');
    expect(useTabs.getState().hints[CUSTOMER_HREF]).toBe('4567');
    useTabs.getState().setTabName(CUSTOMER_HREF, null);
    expect(useTabs.getState().hints[CUSTOMER_HREF] ?? null).toBeNull();
  });

  it('tabs.publishing-never-opens-a-tab: a page cannot put one on the strip', () => {
    useTabs.getState().setTabName('/customers/not-open', 'اسم');
    expect(useTabs.getState().tabs).toHaveLength(0);
    expect(useTabs.getState().activeId).toBeNull();
  });

  it('tabs.the-name-waits-for-its-tab: published before the strip mounts, still applied', () => {
    // A page's effect runs before the strip's when a record opens (children mount first), so the
    // name has to survive being published first. Keyed by href, it does.
    useTabs.getState().setTabName(CUSTOMER_HREF, 'هدى سمير');
    useTabs.getState().openTab({ href: CUSTOMER_HREF, titleKey: 'nav.customers' });
    expect(useTabs.getState().names[CUSTOMER_HREF]).toBe('هدى سمير');
  });
});
