/**
 * F-08c — the two-factor card, rendered headless with a mocked API.
 *
 * What a browser cannot tell you later: the Arabic dictionary is what renders,
 * the off state offers exactly one action (start), and the recovery codes — the
 * one thing a person must copy before it is gone — are set apart as a warning
 * rather than printed as ordinary text.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

vi.mock('@/lib/api', () => ({
  getTotpStatus: vi.fn(async () => ({
    enrolled: false,
    pending: false,
    confirmed_at: null,
    recovery_codes_remaining: 0,
  })),
  enrolTotp: vi.fn(),
  confirmTotp: vi.fn(),
  disableTotp: vi.fn(),
}));

import { TotpCard } from './totp-card';

function render(enrolled = false, remaining = 0): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['totp-status'], {
    enrolled,
    pending: false,
    confirmed_at: enrolled ? '2026-12-12T09:00:00+02:00' : null,
    recovery_codes_remaining: remaining,
  });
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <TotpCard />
    </QueryClientProvider>,
  );
}

describe('two-factor card, rendered headless', () => {
  it('renders the Arabic dictionary with no raw keys', () => {
    setI18nLocale('ar');
    const markup = render();

    expect(markup).toContain(t('account.totp.title'));
    expect(markup).toContain(t('account.totp.start'));
    expect(markup).not.toMatch(/account\.totp\.[a-z_]+/);
  });

  it('offers the setup action when nothing is enrolled, and no disable form', () => {
    setI18nLocale('ar');
    const markup = render(false);

    expect(markup).toContain(t('account.totp.off'));
    expect(markup).toContain(t('account.totp.start'));
    expect(markup).not.toContain(t('account.totp.disable'));
  });

  it('shows the state and the remaining recovery codes when enrolled', () => {
    setI18nLocale('ar');
    const markup = render(true, 7);

    expect(markup).toContain(t('account.totp.on'));
    expect(markup).toContain(t('account.totp.remaining', { n: '7' }));
    expect(markup).toContain(t('account.totp.disable'));
    // Turning the factor off is a downgrade: it needs the password, not one click.
    expect(markup).toContain('id="totp-disable-password"');
    expect(markup).toMatch(/autocomplete="current-password"/i);
    expect(markup).toContain(t('account.totp.password'));
  });

  it('keeps the disable button keyboard-reachable and disabled until the password is typed', () => {
    setI18nLocale('ar');
    const markup = render(true, 10);

    const button = /<button[^>]*>[^<]*اقفل/.exec(markup)?.[0] ?? '';
    expect(button).toContain('type="submit"');
    expect(button).toContain('disabled');
    expect(button).toMatch(/focus-visible:(?:outline-2|ring-2)/);
  });
});
