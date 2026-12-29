/**
 * The licence wall's two-step clear, rendered headless with a mocked API.
 *
 * What this pins is not the copy: it is that the two controls a state capture has to press are
 * reachable by a stable hook rather than by a button's visible text. The harness used to find them
 * by their words, and a capture that lands on the wrong control produces a frame that looks like a
 * tamper confirmation and is not.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    getLicenseTamper: vi.fn(async () => ({
      waiting_until: null,
      anomaly_count: 0,
      refusals: [],
      hwid: 'PHAR-TEST',
    })),
    clearLicenseTamper: vi.fn(async () => ({ cleared: true })),
  };
});

import { TamperRecovery } from './tamper-recovery';

function render(): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <TamperRecovery hwid="PHAR-TEST" />
    </QueryClientProvider>,
  );
}

describe('licence wall, rendered headless', () => {
  it('renders the Arabic dictionary with no raw keys', () => {
    setI18nLocale('ar');
    const markup = render();
    expect(markup).toContain(t('settings.software_license.tamper_clear'));
    expect(markup).not.toMatch(/settings\.software_license\.[a-z_]+/);
  });

  it('carries a stable hook on the control that starts the clear', () => {
    setI18nLocale('ar');
    expect(render()).toContain('data-tamper-clear=""');
  });

  /**
   * NOT PROVEN HERE, AND SAID SO RATHER THAN ASSERTED ANYWAY.
   *
   * `data-tamper-confirm` lives inside the confirmation dialog, and the dialog renders nothing
   * while it is closed - so a static render cannot reach it. Proving it needs either a DOM
   * environment with testing-library (this repo's vitest runs in `node` and has no
   * testing-library) or a live page with the licence flagged tampered, which means setting
   * `license_state.tamper_flag` on the database every lane captures against. Until one of those
   * happens the attribute is present in source and in the build and UNPROVEN in a rendered page;
   * this skipped case is here so that fact is visible in the suite instead of in someone's memory.
   */
  it.skip('carries a stable hook on the control that commits the clear (needs a DOM environment)', () => {
    setI18nLocale('ar');
    expect(render()).toContain('data-tamper-confirm=""');
  });
});
