// @vitest-environment jsdom
/**
 * /my-settings with a cashier session, and /settings with the same one.
 *
 * WHY THIS FILE EXISTS. The password and TOTP cards used to sit on /settings, which is the
 * pharmacy's screen and is gated at settings.view - so a cashier, a pharmacist, a viewer and a
 * data_entry could not reach their own credential at all. Moving them to /my-settings fixes that
 * only if two things are true at once, and this asserts both:
 *
 *   1. a cashier session renders the password and the second-factor cards on /my-settings;
 *   2. the same session does NOT get the system section on /settings, because a split that opens
 *      the account page by opening everything is not a split.
 *
 * A real client render, not renderToStaticMarkup: the auth store's initial snapshot has no
 * session, so a static render would prove nothing about what a cashier sees.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { SessionUser } from '@/lib/api';

vi.mock('@/lib/api', () => ({
  ApiRequestError: class ApiRequestError extends Error {
    details: unknown;
    constructor(message: string, details?: unknown) {
      super(message);
      this.details = details;
    }
  },
  getMyPreferences: async () => ({
    theme: 'system',
    font_size: 'normal',
    locale: 'ar',
    stored: false,
  }),
  putMyPreferences: async (p: Record<string, unknown>) => ({ ...p, stored: true }),
  getTotpStatus: async () => ({ enabled: false, remaining_recovery_codes: 0 }),
  enrolTotp: async () => ({ secret: 'JBSWY3DPEHPK3PXP', otpauth_uri: 'otpauth://totp/x' }),
  confirmTotp: async () => ({ recovery_codes: ['aaaa-bbbb'] }),
  disableTotp: async () => ({ disabled: true }),
  changePassword: async () => ({ changed: true, sessions_revoked: true }),
  listBranches: async () => [],
  getSettings: async () => null,
  listNotifications: async () => ({ notifications: [] }),
  getUnreadCount: async () => ({ unread: 0 }),
}));

const { useAuth } = await import('@/lib/auth-store');
const { default: MySettingsPage } = await import('@/app/(app)/my-settings/page');
const { default: SettingsPage } = await import('@/app/(app)/settings/page');

let container: HTMLDivElement;
let root: Root;

const asCashier = (): SessionUser =>
  ({
    id: 'u-cashier',
    username: 'cashier',
    full_name: 'Cashier',
    role: 'cashier',
    role_code: 'cashier',
    permissions: ['sales.create', 'inventory.count'],
    branches: [],
  }) as unknown as SessionUser;

function render(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  act(() => {
    root.render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>);
  });
}

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  useAuth.setState({ user: asCashier() });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  useAuth.setState({ user: null });
});

describe('/my-settings with a cashier session', () => {
  it('renders the password card and the second-factor card', async () => {
    render(<MySettingsPage />);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const text = container.textContent ?? '';
    // The two card titles, in the Arabic dictionary the app defaults to.
    expect(text).toContain('كلمة المرور');
    expect(text).toContain('عامل التحقق التاني');
    // And the person's own preferences, which were already here.
    expect(text).toContain('إعداداتك');
  });

  it('leaves no raw dictionary key on the screen', async () => {
    render(<MySettingsPage />);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const text = container.textContent ?? '';
    expect(text).not.toMatch(/\b(my_settings|account)\.[a-z_]+\b/);
  });
});

describe('/settings with the same cashier session', () => {
  it('renders no system section and no account cards', async () => {
    render(<SettingsPage />);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const text = container.textContent ?? '';
    // The system scope heading and the licence card are the owner's; a cashier must not see them.
    expect(text).not.toContain('إعدادات النظام');
    // The account security moved off this screen; it must not still be here.
    expect(text).not.toContain('كلمة المرور');
    expect(text).not.toContain('عامل التحقق التاني');
  });
});
