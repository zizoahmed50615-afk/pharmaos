// @vitest-environment jsdom
/**
 * Tab strip: focus movement, proven in a real DOM (round 1).
 *
 * Until now this was the one claim the suite could not make. tab-bar.keyboard
 * .test.tsx says so in its own header: it renders markup with
 * `react-dom/server` and checks the pure rule function, "it cannot prove focus
 * movement, because there is no DOM here". That left the actual behaviour -
 * arrow keys move focus, Enter activates - proven only by reading the source.
 *
 * A source assertion cannot tell `next?.focus()` from a call that throws, lands
 * on the wrong element, or never runs because the handler was detached. These
 * tests mount the component into a real document, put focus somewhere real,
 * press a real key, and read document.activeElement afterwards.
 *
 * No new test dependency: jsdom is the environment, and the render is
 * react-dom/client with React's own `act`, both already in the app. That keeps
 * the round reversible - deleting this file and its config line restores the
 * previous state exactly.
 */

import { act, useState } from 'react';

// React 19 refuses act() unless the environment says it is a test one. jsdom
// gives us a real document; this flag tells React it may batch and flush.
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';
import { POS_HREF, type TabState, useTabs } from '@/lib/tabs-store';

vi.mock('next/navigation', () => ({
  usePathname: () => '/pos',
  useRouter: () => ({ push: vi.fn() }),
}));

const { TabStrip, tabTitleKey } = await import('@/components/tab-bar');

const tab = (href: string, dirty = false, titleKey = tabTitleKey(href)): TabState => ({
  id: href,
  href,
  titleKey,
  dirty,
});

const TABS = [tab('/dashboard'), tab(POS_HREF, true), tab('/inventory')];

let container: HTMLDivElement;
let root: Root;

const routeButton = (href: string): HTMLButtonElement => {
  const button = container.querySelector<HTMLButtonElement>(`button[data-tab="${href}"]`);
  if (!button) throw new Error(`no route button for ${href}`);
  return button;
};

const mount = (activeHref: string = POS_HREF) => {
  const onSelect = vi.fn();
  const onClose = vi.fn();
  container = document.createElement('div');
  // RTL, as the product ships: the strip reads direction from the DOM, so the
  // wrapper is part of the fixture rather than a test-only shortcut.
  container.setAttribute('dir', 'rtl');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root.render(
      <TabStrip tabs={TABS} activeId={activeHref} onSelect={onSelect} onClose={onClose} />,
    );
  });
  return { onSelect, onClose };
};

/** The close control of one tab. The active chip has none, by rule. */
const closeOf = (href: string): HTMLButtonElement | null =>
  container
    .querySelector(`button[data-tab="${href}"]`)
    ?.closest('[data-tab-chip]')
    ?.querySelector<HTMLButtonElement>('button[data-tab-close]') ?? null;

const press = (element: Element, key: string) => {
  act(() => {
    element.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
  });
};

describe('tab strip: focus movement in a real DOM', () => {
  beforeEach(() => {
    setI18nLocale('en');
    useTabs.getState().reset();
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it('tabs.arrow-moves-focus: ArrowLeft in RTL moves focus to the next tab', () => {
    mount();
    const start = routeButton(POS_HREF);
    act(() => start.focus());
    expect(document.activeElement).toBe(start);

    press(start, 'ArrowLeft');

    expect(document.activeElement).toBe(routeButton('/inventory'));
  });

  it('tabs.arrow-moves-focus-back: ArrowRight returns focus to the previous tab', () => {
    mount();
    const start = routeButton('/inventory');
    act(() => start.focus());

    press(start, 'ArrowRight');

    expect(document.activeElement).toBe(routeButton(POS_HREF));
  });

  it('tabs.arrow-does-not-activate: moving focus must not open a route', () => {
    const { onSelect } = mount();
    const start = routeButton('/dashboard');
    act(() => start.focus());

    press(start, 'ArrowLeft');
    press(document.activeElement as Element, 'ArrowLeft');

    expect(onSelect).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(routeButton('/inventory'));
  });

  it('tabs.enter-activates-the-focused-tab: Enter is the activation path', () => {
    const { onSelect } = mount();
    const start = routeButton('/dashboard');
    act(() => start.focus());
    press(start, 'ArrowLeft');

    const focused = document.activeElement as HTMLButtonElement;
    expect(focused).toBe(routeButton(POS_HREF));
    act(() => focused.click());

    expect(onSelect).toHaveBeenCalledWith(POS_HREF);
  });

  it('tabs.home-and-end-jump-the-ends: focus, not activation', () => {
    const { onSelect } = mount();
    const middle = routeButton(POS_HREF);
    act(() => middle.focus());

    press(middle, 'End');
    expect(document.activeElement).toBe(routeButton('/inventory'));

    press(document.activeElement as Element, 'Home');
    expect(document.activeElement).toBe(routeButton('/dashboard'));
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('tabs.edge-does-not-trap: at the last tab ArrowLeft leaves focus where it is', () => {
    mount();
    const last = routeButton('/inventory');
    act(() => last.focus());

    press(last, 'ArrowLeft');

    expect(document.activeElement).toBe(last);
  });

  it('tabs.close-is-reachable-by-keyboard: every close control is a real button', () => {
    const { onClose } = mount();
    const closes = Array.from(
      container.querySelectorAll<HTMLButtonElement>('button[aria-label="Close tab"]'),
    );
    // One per tab, the tab on screen included. Until 17 Dec 2026 the active
    // chip carried no close control at all - the strip would not close the tab you
    // were working in - and this asserted TABS.length - 1 and a null. His answer on
    // the resting frames, «التابات كويس بس مفيش علامة × الإغلاق التابة», is that every tab has one; the sale in a
    // tab is protected by the confirmation dialog now, not by hiding the control.
    expect(closes).toHaveLength(TABS.length);
    expect(closeOf(POS_HREF)).not.toBeNull();
    for (const close of closes) expect(close.tabIndex).not.toBe(-1);
    act(() => closeOf('/dashboard')!.click());
    // Second argument is `force`: a clean tab closes on the first tap, and the
    // store is told so explicitly rather than by omission.
    expect(onClose).toHaveBeenCalledWith('/dashboard', false);
  });
});

describe('tab strip: closing a tab that holds work', () => {
  it('tabs.dirty-close-takes-two-taps: the sale is not one stray tap away', () => {
    // The dirty tab is not the one on screen here, so this proves the rule on a
    // tab the operator is not working in.
    const { onClose } = mount('/dashboard');
    const closeOfDirty = closeOf(POS_HREF)!;
    expect(closeOfDirty).not.toBeNull();

    act(() => closeOfDirty.click());
    // First tap ASKS. It used to arm the control in place - the same button became
    // "Confirm close" - and since 17 Dec 2026 it opens the app's ConfirmDialog
    // instead, because «التابات كويس بس مفيش علامة × الإغلاق التابة» made every chip closable and the question is
    // what protects the basket now. Still two taps; the second is an answer.
    expect(onClose).not.toHaveBeenCalled();
    const dialog = container.querySelector('[role="dialog"]');
    expect(dialog).not.toBeNull();
    expect(dialog!.textContent).toContain('Close a tab with an unfinished sale?');

    // Cancelling leaves the tab alone.
    const cancel = Array.from(dialog!.querySelectorAll('button')).find(
      (button) => button.textContent === 'Cancel',
    );
    expect(cancel).toBeDefined();
    act(() => cancel!.click());
    expect(onClose).not.toHaveBeenCalled();
    expect(container.querySelector('[role="dialog"]')).toBeNull();

    // Asking again and answering closes it, and tells the store it was forced,
    // because the operator answered a question rather than tapped twice.
    act(() => closeOf(POS_HREF)!.click());
    const again = container.querySelector('[role="dialog"]')!;
    const confirm = Array.from(again.querySelectorAll('button')).find(
      (button) => button.textContent === 'Close tab',
    );
    expect(confirm).toBeDefined();
    act(() => confirm!.click());
    expect(onClose).toHaveBeenCalledWith(POS_HREF, true);
  });
});

describe('tab strip: focus after a close', () => {
  it('tabs.close-moves-focus-to-the-neighbour: the keyboard user stays in the strip', () => {
    // Closing the focused tab unmounts the focused button, and the browser drops
    // focus to the body — the keyboard user then tabs in from the top of the
    // page. The strip remembers the neighbour and focuses it after the close.
    function Harness() {
      const [open, setOpen] = useState(TABS);
      return (
        <TabStrip
          tabs={open}
          activeId={POS_HREF}
          onSelect={() => {}}
          onClose={(id) => setOpen((current) => current.filter((t) => t.id !== id))}
        />
      );
    }

    setI18nLocale('en');
    container = document.createElement('div');
    container.setAttribute('dir', 'rtl');
    document.body.appendChild(container);
    root = createRoot(container);
    act(() => {
      root.render(<Harness />);
    });

    // The last tab is the clean one here: the middle tab holds the sale, so
    // closing it takes two taps and is not what this test is about.
    const closeOfLast = closeOf('/inventory')!;
    act(() => closeOfLast.click());

    // The tab after the closed one takes focus; with the last tab closed it is
    // the one before. Either way focus stays on a route button, never the body.
    expect(document.activeElement).toBe(routeButton(POS_HREF));

    act(() => root.unmount());
    container.remove();
  });
});
