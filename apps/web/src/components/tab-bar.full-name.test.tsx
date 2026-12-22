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

async function mount(clipped: boolean) {
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => {
    root.render(
      <TabStrip
        tabs={[tab]}
        names={{ [HREF]: LONG }}
        activeId={HREF}
        onSelect={() => {}}
        onClose={() => {}}
      />,
    );
  });
  const label = host.querySelector('[data-tab-label]') as HTMLElement;
  Object.defineProperty(label, 'scrollWidth', { value: clipped ? 220 : 100, configurable: true });
  Object.defineProperty(label, 'clientWidth', { value: 186, configurable: true });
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

  it('tabs.the-label-is-announced-whole-even-when-it-is-cut', async () => {
    const button = await mount(true);
    // A screen reader gets the record's name, not the ellipsised string it can see.
    expect(button.getAttribute('aria-label')).toBe(LONG);
  });
});
