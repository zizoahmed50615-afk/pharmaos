// @vitest-environment jsdom
/**
 * The settings control for the navigation preference (plan item 6, round 3).
 *
 * The plan's behaviour is that changing the setting applies at once, and its
 * accept list adds that the setting survives a reload. Both are proven here on
 * the control the pharmacist actually touches, not on the store underneath it.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// The card now reads and writes the person's row (GET/PUT /api/v1/me/preferences). The mock answers
// "a row exists" so the seeding path does not fire in these tests: they are about the controls.
vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    getMyPreferences: vi.fn(async () => ({
      theme: 'system' as const,
      font_size: 'normal' as const,
      locale: 'ar' as const,
      stored: true,
    })),
    putMyPreferences: vi.fn(async (p: { theme: string; font_size: string; locale: string }) => ({
      ...p,
      stored: true,
    })),
  };
});

import { setI18nLocale, t } from '@/lib/i18n';
import { NAV_NEW_TAB_KEY, useNavPrefs } from '@/lib/nav-prefs';
import { THEME_COOKIE, THEME_STORAGE_KEY } from '@/lib/theme';
import { useTheme } from '@/lib/theme-store';

const { AppSettingsCard } = await import('./app-settings-card');

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('ar');
  window.localStorage.clear();
  useNavPrefs.setState({ mode: 'new-tab' });
  document.cookie = `${THEME_COOKIE}=; max-age=0; path=/`;
  useTheme.setState({ mode: 'system', resolved: 'light' });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
const render = () =>
  act(() =>
    root.render(
      <QueryClientProvider client={client}>
        <AppSettingsCard />
      </QueryClientProvider>,
    ),
  );
const box = () => container.querySelector<HTMLInputElement>('input[type="checkbox"]');

describe('app settings card', () => {
  it('settings.open-new-tab-defaults-on: a new device reads "new tab"', () => {
    render();
    expect(container.querySelector('[data-app-settings]')).not.toBeNull();
    expect(box()?.checked).toBe(true);
    expect(container.textContent).toContain(t('settings.app.title'));
    // It says out loud that it is a device setting, not a branch setting.
    expect(container.textContent).toContain(t('settings.app.note'));
  });

  it('settings.the-toggle-changes-the-mode-at-once: no reload, no save button', () => {
    render();
    act(() => box()?.click());
    expect(box()?.checked).toBe(false);
    expect(useNavPrefs.getState().mode).toBe('same-tab');
    expect(window.localStorage.getItem(NAV_NEW_TAB_KEY)).toBe('same-tab');
  });

  it('settings.the-stored-choice-is-what-the-card-shows: a reload reads it back', () => {
    window.localStorage.setItem(NAV_NEW_TAB_KEY, 'same-tab');
    useNavPrefs.setState({ mode: 'new-tab' });
    document.cookie = `${THEME_COOKIE}=; max-age=0; path=/`;
    useTheme.setState({ mode: 'system', resolved: 'light' });
    render();
    // Hydration happens after mount, so the box reflects the device, not the
    // store's default.
    expect(box()?.checked).toBe(false);
  });

  it('settings.card-is-mounted-in-the-settings-screen: a source check, named as one', () => {
    // A card that nothing renders is the failure mode this project keeps
    // finding (item 7's menus were built and unreachable). The settings screen
    // has no DOM test of its own - it mounts a dozen query-backed cards - so
    // this asserts the two lines that make the control reachable, and says it
    // is a source check rather than a rendered one.
    const source = readFileSync(
      resolve(process.cwd(), 'src/app/(app)/my-settings/page.tsx'),
      'utf8',
    );
    expect(source).toContain("import { AppSettingsCard } from '@/components/app-settings-card'");
    expect(source).toContain('<AppSettingsCard />');
  });

  it('settings.the-theme-choice-is-on-the-same-card: light, dark, or the system', () => {
    render();
    const choices = [...container.querySelectorAll('[data-theme-choice]')].map((b) =>
      b.getAttribute('data-theme-choice'),
    );
    expect(choices).toEqual(['light', 'dark', 'system']);
    // The plan's default is the system, and the card shows which one is active.
    const pressed = container.querySelector('[data-theme-choice="system"]');
    expect(pressed?.getAttribute('aria-pressed')).toBe('true');
  });

  it('settings.choosing-dark-applies-and-is-remembered', () => {
    render();
    act(() => container.querySelector<HTMLButtonElement>('[data-theme-choice="dark"]')?.click());
    expect(useTheme.getState().mode).toBe('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
    expect(document.cookie).toContain(`${THEME_COOKIE}=dark`);
    expect(
      container.querySelector('[data-theme-choice="dark"]')?.getAttribute('aria-pressed'),
    ).toBe('true');
  });
});
