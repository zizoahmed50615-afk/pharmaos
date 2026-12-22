// @vitest-environment jsdom
/**
 * A FAILED UNREAD READ IS NOT A ZERO.
 *
 * The badge used to be drawn only when the count was above zero, so a read that failed took the
 * badge away and both surfaces said "nothing unread": the rail's bell on a wide screen, and - on a
 * phone, where the rail is not drawn at all - the drawer's «مركز الإشعارات» row, which looked like
 * every other row.
 *
 * The frames proved it before the code did: at 390 and 320 the notifications-error frame was
 * pixel-identical to the resting frame (0 differing pixels), and at 1440 the only difference was
 * the red badge disappearing - a failure that reads as an empty inbox.
 *
 * What jsdom cannot show: that the mark is visible. It proves the state exists and is named; the
 * frames prove the pixels.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';
import { setI18nLocale, t } from '@/lib/i18n';

const fail = { on: true };
vi.mock('next/navigation', () => ({
  usePathname: () => '/',
  useRouter: () => ({ push: () => {} }),
}));
vi.mock('@/lib/api', () => ({
  getUnreadCount: async () => {
    if (fail.on) throw new Error('500');
    return { unread: 3 };
  },
}));

const { IconRail } = await import('./icon-rail');
const { TopMenus } = await import('./top-menus');

let container: HTMLDivElement;
let root: Root;

const permissionsFor = (role: string) => {
  setEffectivePermissions(
    Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)),
  );
};

const client = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0, staleTime: 0 } } });

const render = async (node: React.ReactNode) => {
  await act(async () => {
    root.render(<QueryClientProvider client={client()}>{node}</QueryClientProvider>);
  });
  // Let the rejected read settle: react-query reports the error on a microtask.
  await act(async () => {
    await new Promise((r) => setTimeout(r, 20));
  });
};

beforeEach(() => {
  setI18nLocale('ar');
  permissionsFor('super_admin');
  fail.on = true;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('the unread count when the read fails', () => {
  it('unread.failed-rail-shows-unknown: the bell says it does not know', async () => {
    await render(<IconRail role="super_admin" />);
    const mark = container.querySelector('[data-rail-unread="unknown"]');
    expect(mark).not.toBeNull();
    // AN EXCLAMATION, NOT A QUESTION MARK: a failed read is a thing that is wrong, and a
    // question mark asks the reader a question they cannot answer from this screen.
    expect(mark?.textContent?.trim()).toBe('!');
    // THE NAME IS ON THE LINK, NOT ON THE GLYPH (scorer, 19 Dec, finding 7). The mark sits
    // inside the bell, and a link with an aria-label is named by that label alone: a label on
    // the glyph was never announced, so a screen reader heard the bell's plain name on a read
    // that had failed. The glyph is decorative now and the bell's own name carries the sentence.
    expect(mark?.getAttribute('aria-hidden')).not.toBeNull();
    const bell = container.querySelector('[data-rail-item="/notifications"]');
    expect(bell?.getAttribute('aria-label')).toBe(
      `${t('nav.notifications')}: ${t('notifications.unread_unknown')}`,
    );
  });

  it('unread.a-real-count-still-shows-the-number: the unknown state did not replace the count', async () => {
    fail.on = false;
    await render(<IconRail role="super_admin" />);
    const badge = container.querySelector('[data-rail-unread=""]');
    expect(badge?.textContent?.trim()).toBe('3');
    expect(container.querySelector('[data-rail-unread="unknown"]')).toBeNull();
    // And the count is in the name, not only in the pixels.
    const bell = container.querySelector('[data-rail-item="/notifications"]');
    expect(bell?.getAttribute('aria-label')).toBe(`${t('nav.notifications')}: 3`);
  });

  it('unread.phone-header-carries-the-count: the resting phone screen shows the number', async () => {
    // THE COUNT IS NOT BEHIND A TAP (scorer, 19 Dec: requiring a tap to read a status is a
    // different screen, not a rearranged one). Below 768 the rail is not drawn, so without this
    // bell the resting phone screen said nothing about notifications at all.
    fail.on = false;
    await render(<TopMenus role="super_admin" />);
    const bell = container.querySelector('[data-phone-bell]');
    expect(bell, 'the phone header has no bell').not.toBeNull();
    expect(bell?.getAttribute('aria-label')).toBe(`${t('nav.notifications')}: 3`);
    expect(bell?.querySelector('[data-unread-badge]')?.textContent?.trim()).toBe('3');
  });

  it('unread.phone-header-says-unknown: and it does not read as zero when the read failed', async () => {
    await render(<TopMenus role="super_admin" />);
    const bell = container.querySelector('[data-phone-bell]');
    expect(bell?.getAttribute('aria-label')).toBe(
      `${t('nav.notifications')}: ${t('notifications.unread_unknown')}`,
    );
    expect(bell?.querySelector('[data-phone-unread="unknown"]')?.textContent?.trim()).toBe('!');
  });

  it('unread.failed-drawer-row-shows-unknown: the phone surface says it too', async () => {
    await render(<TopMenus role="super_admin" />);
    const toggle = container.querySelector<HTMLButtonElement>('[data-top-menus-toggle]');
    expect(toggle).not.toBeNull();
    await act(async () => {
      toggle?.click();
    });
    const row = container.querySelector('[data-mobile-item="/notifications"]');
    expect(row).not.toBeNull();
    const mark = row?.querySelector('[data-mobile-unread-unknown]');
    expect(mark).not.toBeNull();
    expect(mark?.getAttribute('title')).toBe(t('notifications.unread_unknown'));
    // The row's own name says it too, so the sentence is announced once rather than read as
    // the label followed by a question mark.
    expect(row?.getAttribute('aria-label')).toBe(
      `${t('nav.notifications')}: ${t('notifications.unread_unknown')}`,
    );
  });
});
