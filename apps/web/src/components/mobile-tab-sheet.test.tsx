// @vitest-environment jsdom
/**
 * THE PHONE'S OPEN SCREENS, mounted, with the four properties the strip has measured on the sheet.
 *
 * The sheet exists because the strip is `hidden ... md:flex` and the phone had no equivalent: measured on the
 * rendered bundle at 390x844 on 26 Dec 2026, the phone's only navigation control listed ROUTE LINKS and held
 * no visible tab, no close and no + (docs/design-contract.md line 2a). So the properties here are the strip's
 * own, and each one is the thing that would be missing if this sheet were a reduced model:
 *
 *  1. it lists every open screen and marks the one you are on;
 *  2. tapping a screen switches to it and closes the sheet;
 *  3. each screen has its own close, and closing is not the same target as switching;
 *  4. `+` opens a new screen named الرئيسية, and it is DISABLED at the limit rather than hidden - the same
 *     rule the strip keeps, because a control that disappears leaves the person looking for it.
 */
import { act, type ReactElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { MobileTabSheet } from './mobile-tab-sheet';
import { MAX_TABS, useTabs } from '@/lib/tabs-store';
import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('ar');
  useTabs.getState().reset();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  useTabs.getState().reset();
});

const mount = (element: ReactElement) => act(() => root.render(element));

describe('the phone sheet carries the strip’s model', () => {
  it('lists every open screen and marks the one you are on', () => {
    const store = useTabs.getState();
    act(() => {
      store.openTab({ href: '/', titleKey: 'nav.home' });
      store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    });
    mount(<MobileTabSheet open onClose={() => {}} />);

    const screens = [...document.querySelectorAll('[data-mobile-tab]')];
    expect(screens).toHaveLength(2);
    const current = document.querySelectorAll('[data-mobile-tab][aria-current="page"]');
    expect(current).toHaveLength(1);
    expect(current[0]?.getAttribute('data-mobile-tab')).toBe(useTabs.getState().activeId);
  });

  it('switches on tap and closes the sheet, because the tap was the decision', () => {
    const store = useTabs.getState();
    act(() => {
      store.openTab({ href: '/', titleKey: 'nav.home' });
      store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    });
    const first = useTabs.getState().tabs[0]!;
    let closed = 0;
    mount(<MobileTabSheet open onClose={() => (closed += 1)} />);

    act(() => {
      (document.querySelector(`[data-mobile-tab="${first.id}"]`) as HTMLButtonElement).click();
    });
    expect(useTabs.getState().activeId).toBe(first.id);
    expect(closed).toBe(1);
  });

  it('gives every screen its own close, and closing is a different target from switching', () => {
    const store = useTabs.getState();
    act(() => {
      store.openTab({ href: '/', titleKey: 'nav.home' });
      store.openTab({ href: '/pos', titleKey: 'nav.pos' });
    });
    mount(<MobileTabSheet open onClose={() => {}} />);

    const closes = [...document.querySelectorAll('[data-mobile-tab-close]')] as HTMLButtonElement[];
    expect(closes).toHaveLength(2);
    const target = closes[1]!;
    const switchButton = target.closest('li')?.querySelector('[data-mobile-tab]');
    // THE PROPERTY IS TWO CONTROLS, NOT TWO ATTRIBUTES: the close must be a different ELEMENT from the
    // switch and carry its own accessible name, or a person closing a screen is pressing the screen.
    expect(switchButton).not.toBeNull();
    expect(target).not.toBe(switchButton);
    expect(target.getAttribute('aria-label')).toContain('إغلاق');
    act(() => target.click());
    expect(useTabs.getState().tabs).toHaveLength(1);
  });

  it('opens a new screen with +, and disables it at the limit rather than hiding it', () => {
    const store = useTabs.getState();
    act(() => {
      store.openTab({ href: '/', titleKey: 'nav.home' });
    });
    mount(<MobileTabSheet open onClose={() => {}} />);
    const plus = document.querySelector('[data-mobile-tab-new]') as HTMLButtonElement;
    expect(plus.disabled).toBe(false);
    act(() => plus.click());
    expect(useTabs.getState().tabs.length).toBe(2);

    act(() => {
      for (let i = useTabs.getState().tabs.length; i < MAX_TABS; i += 1) {
        useTabs.getState().openTab({ href: `/screen-${i}`, titleKey: 'nav.home' });
      }
    });
    mount(<MobileTabSheet open onClose={() => {}} />);
    const atLimit = document.querySelector('[data-mobile-tab-new]') as HTMLButtonElement;
    expect(useTabs.getState().tabs.length).toBe(MAX_TABS);
    expect(atLimit).not.toBeNull();
    expect(atLimit.disabled).toBe(true);
  });
});
