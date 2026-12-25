// @vitest-environment jsdom
/**
 * THE FULL NAME, WITHOUT HOVER.
 *
 * A record's name can overrun the chip. The cut is an ellipsis now, which says "there is more", and the
 * rest is reachable by a press held on the chip - the mechanism a finger has, since a tablet has no
 * hover and the title attribute therefore says nothing there.
 *
 * What is proven here: the bubble appears on a held press when the label is actually cut, it does NOT
 * appear when the label fits (a bubble repeating a name the chip already shows is noise), and a press
 * shorter than the hold never shows it - because a tap has to stay a tap.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';
import type { TabState } from '@/lib/tabs-store';

// AN ACT CALL IN AN ENVIRONMENT THAT DOES NOT SUPPORT ACT DOES NOT FLUSH. React printed "The current
// testing environment is not configured to support act(...)" beside every interaction in this file, which
// means the assertions after each act() were reading whatever the DOM happened to hold at that moment. The
// other five tab-bar test files set this on their first line; these two did not. Measured 25 Dec 2026 in the
// register's log, where the sentence sat in stderr next to a real failure.
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('next/navigation', () => ({
  usePathname: () => '/customers/1',
  useRouter: () => ({ push: () => {} }),
}));

const { TabStrip } = await import('@/components/tab-bar');

const HREF = '/customers/1';
const LONG = 'أحمد محمد عبد الرحمن عبد الله السيد الششتاوي';

let host: HTMLDivElement;
let root: Root;

const tab: TabState = { id: HREF, href: HREF, titleKey: 'nav.customers', dirty: false };

const onSelect = vi.fn();

async function mount(clipped: boolean, active = true, name: string = LONG) {
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => {
    root.render(
      <TabStrip
        tabs={[tab]}
        names={{ [HREF]: name }}
        activeId={active ? HREF : null}
        onSelect={onSelect}
        onClose={() => {}}
      />,
    );
  });
  const label = host.querySelector('[data-tab-label]') as HTMLElement;
  // The row never overflows - the middle part absorbs the space - so the cut is measured on the PART.
  // Both are faked here: the part is the real signal, the row is the fallback.
  const middle = label.querySelector('[data-tab-name-middle]') as HTMLElement | null;
  Object.defineProperty(label, 'scrollWidth', { value: clipped ? 220 : 100, configurable: true });
  Object.defineProperty(label, 'clientWidth', { value: 186, configurable: true });
  if (middle) {
    Object.defineProperty(middle, 'scrollWidth', { value: clipped ? 220 : 60, configurable: true });
    Object.defineProperty(middle, 'clientWidth', { value: 63, configurable: true });
  }
  return host.querySelector('[data-tab]') as HTMLElement;
}

const press = async (button: HTMLElement, ms: number) => {
  await act(async () => {
    button.dispatchEvent(new Event('pointerdown', { bubbles: true }));
  });
  await act(async () => {
    vi.advanceTimersByTime(ms);
  });
};

describe('the full name behind a cut label', () => {
  beforeEach(() => {
    setI18nLocale('ar');
    vi.useFakeTimers();
    onSelect.mockClear();
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    vi.useRealTimers();
  });

  it('tabs.a-held-press-reveals-a-cut-name', async () => {
    const button = await mount(true);
    expect(document.querySelector('[data-tab-full-name]')).toBeNull();
    await press(button, 500);
    const bubble = document.querySelector('[data-tab-full-name]');
    expect(bubble?.textContent).toBe(LONG);
    expect(bubble?.getAttribute('role')).toBe('tooltip');
  });

  it('tabs.a-name-that-fits-needs-no-bubble', async () => {
    const button = await mount(false);
    await press(button, 500);
    expect(document.querySelector('[data-tab-full-name]')).toBeNull();
  });

  it('tabs.a-tap-stays-a-tap: nothing is revealed before the hold', async () => {
    const button = await mount(true);
    await press(button, 200);
    expect(document.querySelector('[data-tab-full-name]')).toBeNull();
  });

  it('tabs.a-tap-on-the-active-tab-opens-the-full-label', async () => {
    // THE ROUTE A PHARMACIST WILL FIND. Tapping the tab you are already on used to do nothing; now it
    // opens the full label when it is cut, and taps it shut again.
    const button = await mount(true);
    await act(async () => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(document.querySelector('[data-tab-full-name]')?.textContent).toBe(LONG);
    await act(async () => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(document.querySelector('[data-tab-full-name]')).toBeNull();
  });

  it('tabs.a-tap-on-a-tab-you-are-not-on-still-navigates', async () => {
    const button = await mount(true, false);
    await act(async () => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(document.querySelector('[data-tab-full-name]')).toBeNull();
    expect(onSelect).toHaveBeenCalledWith(HREF);
  });

  it('tabs.the-cut-signal-cannot-be-silent-when-only-the-family-name-is-cut', async () => {
    // THE THIRD DEAD SIGNAL IN THIS GATE. The signal used to watch the middle; at four tabs the part that
    // loses text is the family name, so it reported a cut for the wrong reason and would have reported no
    // cut at all for a short middle beside a long family name. Every part is watched, and this case is
    // the one that proves it: middle fits, family name does not.
    const button = await mount(false);
    const middle = host.querySelector('[data-tab-name-middle]') as HTMLElement;
    const last = host.querySelector('[data-tab-name-last]') as HTMLElement;
    Object.defineProperty(middle, 'scrollWidth', { value: 60, configurable: true });
    Object.defineProperty(middle, 'clientWidth', { value: 63, configurable: true });
    Object.defineProperty(last, 'scrollWidth', { value: 120, configurable: true });
    Object.defineProperty(last, 'clientWidth', { value: 40, configurable: true });
    await act(async () => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(document.querySelector('[data-tab-full-name]')?.textContent).toBe(LONG);
  });

  it('tabs.the-cut-signal-fires-for-a-two-token-name-with-no-middle-at-all', async () => {
    // SEAT 2'S CASE, AND THE ONE THAT KILLED THE MIDDLE-ONLY SIGNAL. A two-token name has no middle
    // element: first token and family name, nothing between them. The family name is what gets cut, so
    // a signal that watched the middle was watching an element that does not exist - and the bubble
    // could never open for exactly the names with the least room. The part that is cut says so.
    const button = await mount(false, true, 'منى السيد');
    expect(host.querySelector('[data-tab-name-middle]')).toBeNull();
    const first = host.querySelector('[data-tab-name-first]') as HTMLElement;
    const last = host.querySelector('[data-tab-name-last]') as HTMLElement;
    Object.defineProperty(first, 'scrollWidth', { value: 40, configurable: true });
    Object.defineProperty(first, 'clientWidth', { value: 40, configurable: true });
    // THE FAMILY NAME'S OWN BOX IS WHAT IS TOO SMALL - not the row's. The row here fits, so nothing
    // but a per-part measurement can see this cut at all.
    Object.defineProperty(last, 'scrollWidth', { value: 90, configurable: true });
    Object.defineProperty(last, 'clientWidth', { value: 40, configurable: true });
    const label = host.querySelector('[data-tab-label]') as HTMLElement;
    Object.defineProperty(label, 'scrollWidth', { value: 96, configurable: true });
    Object.defineProperty(label, 'clientWidth', { value: 96, configurable: true });
    await act(async () => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(document.querySelector('[data-tab-full-name]')?.textContent).toBe('منى السيد');
  });

  it('tabs.the-mark-belongs-to-the-part-that-is-cut-and-to-no-other', async () => {
    // THE FAMILY NAME'S MARK, PROVEN WITHOUT A FRAME. The floor contains the family name's width, so no
    // harness fixture ever cuts it below CHIP_MAX and there is no honest picture of that state. What can
    // be proven is the condition itself: a part paints an ellipsis when its ink is wider than its box,
    // and a part that fits is clipped flat. Both directions, because a mark on a word that fits is the
    // defect the 768 frame found, and no mark on a word that is cut is the defect this gate exists for.
    const render = (names: Record<string, string>) =>
      act(() => {
        root.render(
          <TabStrip
            tabs={[tab]}
            names={names}
            activeId={HREF}
            onSelect={onSelect}
            onClose={() => {}}
          />,
        );
      });
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
    render({ [HREF]: LONG });
    const label = host.querySelector('[data-tab-label]') as HTMLElement;
    const middle = label.querySelector('[data-tab-name-middle]') as HTMLElement;
    const last = label.querySelector('[data-tab-name-last]') as HTMLElement;
    // The middle is cut; the family name fits.
    Object.defineProperty(middle, 'scrollWidth', { value: 220, configurable: true });
    Object.defineProperty(middle, 'clientWidth', { value: 9, configurable: true });
    Object.defineProperty(last, 'scrollWidth', { value: 40, configurable: true });
    Object.defineProperty(last, 'clientWidth', { value: 40, configurable: true });
    // A second render re-runs the measurement; the parts are the same nodes.
    render({ [HREF]: LONG });
    expect(middle.style.textOverflow).toBe('ellipsis');
    expect(last.style.textOverflow).toBe('clip');
    // Now the family name is the part that does not fit, and the mark moves to it.
    Object.defineProperty(last, 'scrollWidth', { value: 90, configurable: true });
    Object.defineProperty(last, 'clientWidth', { value: 40, configurable: true });
    render({ [HREF]: LONG });
    expect(last.style.textOverflow).toBe('ellipsis');
  });

  it('tabs.a-latin-name-keeps-its-order: the row takes its direction from the name', async () => {
    // The case frame printed «MohamedAhmed» - both tokens reversed - because an RTL row laid the parts
    // out right to left. The row carries dir="auto" so a Latin name lays out left to right.
    const button = await mount(false, true, 'Ahmed Mohamed');
    const label = host.querySelector('[data-tab-label]') as HTMLElement;
    expect(label.getAttribute('dir')).toBe('auto');
    expect(label.textContent?.replace(/\u00a0/g, ' ').trim()).toBe('Ahmed Mohamed');
    expect(button.getAttribute('aria-label')).toBe('Ahmed Mohamed');
  });

  it('tabs.the-label-is-announced-whole-even-when-it-is-cut', async () => {
    const button = await mount(true);
    // A screen reader gets the record's name, not the ellipsised string it can see.
    expect(button.getAttribute('aria-label')).toBe(LONG);
  });
});
