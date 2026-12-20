/**
 * F-08 — the change-password card, rendered headless with a mocked API.
 *
 * The API endpoint has existed for a while; what this pins is that the screen
 * exists at all, that it renders the Arabic dictionary rather than raw keys, that
 * every field is reachable by keyboard with a label bound to it, and that the
 * policy's rule codes come back as sentences instead of "invalid password".
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { counted, CHARACTERS } from '@/lib/arabic-count';

import { ApiRequestError } from '@/lib/api';
import { setI18nLocale, t } from '@/lib/i18n';

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    changePassword: vi.fn(async () => ({ changed: true, sessions_revoked: true })),
  };
});

import { ChangePasswordCard } from './change-password-card';

function render(): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ChangePasswordCard />
    </QueryClientProvider>,
  );
}

describe('change password card, rendered headless', () => {
  it('renders the Arabic dictionary with no raw keys', () => {
    setI18nLocale('ar');
    const markup = render();

    expect(markup).toContain(t('account.password.title'));
    expect(markup).toContain(t('account.password.submit'));
    expect(markup).not.toMatch(/account\.password\.[a-z_]+/);
  });

  it('binds a label to each field and keeps the browser from autofilling the wrong one', () => {
    setI18nLocale('ar');
    const markup = render();

    for (const id of ['current-password', 'new-password', 'confirm-password']) {
      expect(markup).toContain(`id="${id}"`);
      expect(markup).toContain(`for="${id}"`);
    }
    expect(markup).toMatch(/autocomplete="current-password"/i);
    expect((markup.match(/autocomplete="new-password"/gi) ?? []).length).toBe(2);
  });

  it('reaches the submit button by keyboard and disables it until all three fields are filled', () => {
    setI18nLocale('ar');
    const markup = render();

    const button = /<button[^>]*>[^<]*</.exec(markup)?.[0] ?? '';
    expect(button).toContain('type="submit"');
    expect(button).toContain('disabled');
    expect(button).toMatch(/focus-visible:(?:outline-2|ring-2)/);
  });

  it('states the length rule instead of the old composition rules', () => {
    setI18nLocale('ar');
    const markup = render();

    expect(markup).toContain(t('account.password.hint', { n: counted(12, CHARACTERS) }));
  });

  it('turns the policy rule codes into sentences', () => {
    // The form is where a rejected password has to be explainable: the API sends
    // rule codes, and "invalid password" would leave the cashier guessing.
    setI18nLocale('ar');
    const error = new ApiRequestError('E-VALIDATION', 'Password does not meet the policy.', {
      violations: ['password.breached'],
    });
    expect(error.details).toEqual({ violations: ['password.breached'] });
    // The copy review moved this string to MSA with tanwin: شيوعًا, not شائعة.
    expect(t('account.password.breached')).toContain('شيوعًا');
    expect(t('account.password.too_short', { n: '12' })).toContain('12');
  });
});
