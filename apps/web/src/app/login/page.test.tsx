// @vitest-environment jsdom
/**
 * The sign-in screen's two first-run properties.
 *
 * 1. WHAT THE BROWSER RECEIVES BEFORE ANY JAVASCRIPT. The form posts (never
 *    gets), so a press on a device whose bundle is still downloading cannot put
 *    a password in a URL; and the submit control arrives disabled with
 *    «جارٍ تجهيز الصفحة…» on it, so that press is not a silent nothing either.
 *    Both are read from the server markup, because that is the state the reader
 *    is in - a DOM after hydration would prove the opposite of this.
 *
 * 2. THE WAY BACK FROM THE NO-JAVASCRIPT PATH. A wrong password answers with a
 *    303 to this screen carrying a code; the code has to reach the screen as a
 *    sentence, and has to leave the address bar so a refresh does not re-show a
 *    stale failure.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';
import LoginPage from './page';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), refresh: vi.fn() }),
}));

vi.mock('@/lib/api', () => ({
  ApiRequestError: class ApiRequestError extends Error {
    code: string;
    constructor(code: string) {
      super(code);
      this.code = code;
    }
  },
  getLicenseStatus: async () => ({ status: 'active', days_left: 300 }),
  login: vi.fn(),
  verifyTotp: vi.fn(),
}));

const withProvider = (node: React.ReactNode) => (
  <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>
);

beforeEach(() => setI18nLocale('ar'));

describe('sign-in: the markup the browser gets before hydration', () => {
  it('posts to the handler instead of getting, so no credential can reach a URL', () => {
    const html = renderToStaticMarkup(withProvider(<LoginPage />));
    const form = html.match(/<form[^>]*>/g)?.find((tag) => tag.includes('method=')) ?? '';
    expect(form).toContain('method="post"');
    expect(form).toContain('action="/login/submit"');
    expect(form).not.toContain('method="get"');
  });

  it('arrives with the submit control disabled and saying so', () => {
    const html = renderToStaticMarkup(withProvider(<LoginPage />));
    expect(html).toContain(t('login.preparing'));
    expect(html).not.toContain(t('login.submit') + '</button>');
    // The control that carries the label is the disabled one, not some other button.
    const submit = html.match(/<button[^>]*type="submit"[^>]*>/g) ?? [];
    expect(submit.length).toBeGreaterThan(0);
    expect(submit[0]).toContain('disabled');
  });
});

describe('sign-in: the code the no-JavaScript path comes back with', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    window.history.replaceState({}, '', '/');
  });

  it('shows the refusal as a sentence and takes the code out of the address bar', async () => {
    window.history.replaceState({}, '', '/login?error=E-AUTH-001');
    await act(async () => root.render(withProvider(<LoginPage />)));
    for (let turn = 0; turn < 20 && !container.querySelector('[role="alert"]'); turn += 1) {
      await act(async () => new Promise((resolve) => setTimeout(resolve, 5)));
    }
    const alert = container.querySelector('[role="alert"]');
    expect(alert?.textContent ?? '').not.toBe('');
    expect(window.location.search).toBe('');
  });
});
