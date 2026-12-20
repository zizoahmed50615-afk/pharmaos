// @vitest-environment jsdom
/**
 * Caption buttons exist only where a desktop bridge exists.
 *
 * A web page that renders minimise/maximise/close which do nothing is worse than one that shows
 * none: it offers controls the user can press, on the surface where the OS already provides them.
 * Rendered into a real DOM with react-dom/client, the same way the tab-strip focus test does,
 * because the claim is about what is in the document.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { WindowControls } from '@/components/window-controls';
import { setI18nLocale } from '@/lib/i18n';

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  delete (window as unknown as { desktopControls?: unknown }).desktopControls;
});

const bridge = () => ({
  minimise: async () => {},
  maximiseToggle: async () => false,
  close: async () => {},
});

describe('WindowControls', () => {
  it('renders nothing in a browser, where there is no bridge', () => {
    act(() => root.render(<WindowControls />));
    expect(document.querySelector('[data-window-controls]')).toBeNull();
  });

  it('renders three controls when the desktop bridge is present', () => {
    (window as unknown as { desktopControls?: unknown }).desktopControls = bridge();
    act(() => root.render(<WindowControls />));
    const strip = document.querySelector('[data-window-controls]');
    expect(strip).not.toBeNull();
    expect(strip?.querySelectorAll('button')).toHaveLength(3);
    const labels = Array.from(strip?.querySelectorAll('button') ?? []).map((b) =>
      b.getAttribute('aria-label'),
    );
    expect(labels).toContain('تصغير');
    expect(labels).toContain('إغلاق');
  });
});
