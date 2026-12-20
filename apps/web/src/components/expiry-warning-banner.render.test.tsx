/**
 * F-09 — the short-dated batch banner, rendered headless with a mocked API.
 *
 * The banner is the line that decides whether a customer is told, so what it says
 * has to be right: the days left, the date, and a severity the eye reads without
 * reading. Rendering it here also produces the artifact I inspect at full size.
 */

import { writeFileSync } from 'node:fs';

import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, describe, expect, it } from 'vitest';

import { counted, DAYS } from '@/lib/arabic-count';

import { setI18nLocale, t } from '@/lib/i18n';

import { ExpiryWarningBanner } from './expiry-warning-banner';

const CRITICAL = { expiry_date: '2027-01-06', days_left: 25, level: 'critical' as const };
const WARNING = { expiry_date: '2027-03-12', days_left: 90, level: 'warning' as const };

afterAll(() => {
  const out = process.env.PHARMAOS_RENDER_OUT;
  if (!out) return;
  setI18nLocale('ar');
  writeFileSync(
    out,
    renderToStaticMarkup(
      <div>
        <ExpiryWarningBanner name="أوجمنتين ١ جم" warning={CRITICAL} />
        <ExpiryWarningBanner name="كونجستال" warning={WARNING} />
      </div>,
    ),
  );
});

describe('expiry warning banner, rendered headless', () => {
  it('says the days left and the date in Arabic, not a raw key', () => {
    setI18nLocale('ar');
    const markup = renderToStaticMarkup(
      <ExpiryWarningBanner name="أوجمنتين ١ جم" warning={CRITICAL} />,
    );

    expect(markup).toContain('أوجمنتين ١ جم');
    expect(markup).toContain('25');
    // The month is spelled, not numbered: 06-01-2027 reads as 6 June to half
    // the people who see it, and this warning is read under pressure.
    expect(markup).toContain('يناير');
    expect(markup).not.toContain('2027-01-06');
    expect(markup).not.toMatch(/pos\.expiry/);
    // The banner passes the counted phrase, so the expectation builds it the same way:
    // 25 takes the singular accusative, and a bare "25" would assert the defect back.
    expect(markup).toContain(
      t('pos.expiry_warning_banner', { days: counted(25, DAYS), date: '6 يناير 2027' }),
    );
  });

  it('is an alert for a screen reader, because it changes what the cashier does next', () => {
    setI18nLocale('ar');
    const markup = renderToStaticMarkup(
      <ExpiryWarningBanner name="أوجمنتين ١ جم" warning={CRITICAL} />,
    );
    expect(markup).toContain('role="alert"');
  });

  it('carries a different severity for the last month than for the last quarter', () => {
    setI18nLocale('ar');
    const critical = renderToStaticMarkup(<ExpiryWarningBanner name="أ" warning={CRITICAL} />);
    const warning = renderToStaticMarkup(<ExpiryWarningBanner name="أ" warning={WARNING} />);

    // STRICTER THAN THE PALETTE CLASSES IT REPLACES. The two severities used to be asserted by their
    // amber: bg-amber-50 for the warning and its absence for the critical. That passed whatever the
    // critical actually rendered, and neither value moved with [data-theme='dark']. Now each severity
    // must be its own token pair, and neither may be the other's.
    expect(critical).toContain('border-danger-border');
    expect(critical).toContain('bg-danger-soft');
    expect(critical).toContain('text-danger-ink');
    expect(warning).toContain('border-warning-border');
    expect(warning).toContain('bg-warning-soft');
    expect(warning).toContain('text-ink-muted');
    expect(critical).not.toContain('bg-warning-soft');
    expect(warning).not.toContain('bg-danger-soft');
  });
});
