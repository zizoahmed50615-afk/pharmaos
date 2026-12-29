/**
 * Headless render of /about (the screen that answers a support call).
 *
 * Proves the DOM the screen produces, not that the API is right: the version is the package's, the build
 * id is the one inlined at build time, the licence facts are the ones the permissionless status endpoint
 * sends, and the card says which build will carry the number when the tree has no commit to name.
 *
 * The frames are the evidence for what a person sees; this is the evidence for what the page did in the
 * branches a capture cannot reach - the absent build id, and the unlicensed device with and without the
 * control that fixes it.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LicenseReadFailed } from '@/components/license-read-failed';
import { setI18nLocale, t } from '@/lib/i18n';

import type { LicenseDevice, LicenseStatus } from '@/lib/api';

const LICENSED: LicenseStatus = {
  status: 'active',
  hwid: 'HW-4F19-A2C7',
  valid_until: '2027-03-31T00:00:00+02:00',
  days_left: 102,
  grace_until: null,
  needs_activation: false,
  diagnostic: null,
  device_mismatch: false,
  device_mismatch_deadline: null,
};

const mocks = vi.hoisted(() => ({ licence: null as unknown, device: null as unknown }));

vi.mock('@/lib/api', () => ({
  getLicenseStatus: vi.fn(async () => mocks.licence),
  // The code has its own allowlisted read (GET /api/v1/license/device), because the status read is
  // the one whose failure the card has to survive.
  getLicenseDevice: vi.fn(async () => mocks.device),
}));

vi.mock('@/lib/toast-store', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

// THE BUILD ID IS INLINED AT BUILD TIME, so the module reads it once at import. It is set here before the
// dynamic import for exactly that reason, and the absent case re-imports the module below.
process.env.NEXT_PUBLIC_BUILD_ID = 'abcdef123456';
const AboutPage = (await import('@/app/(app)/about/page')).default;

const DEVICE_CODE = 'HW-4F19-A2C7';

function render(
  licence: LicenseStatus,
  device: LicenseDevice | null = { hwid: DEVICE_CODE },
): string {
  mocks.licence = licence;
  mocks.device = device;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['license-status'], licence);
  if (device) client.setQueryData(['license-device'], device);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <AboutPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  setI18nLocale('ar');
});

afterEach(() => {
  vi.resetModules();
});

describe('about screen, rendered headless', () => {
  it('renders the Arabic dictionary with no raw i18n keys left', () => {
    const markup = render(LICENSED);
    expect(markup).toContain(t('about.title'));
    expect(markup).not.toMatch(/about\.[a-z_]+/);
  });

  it('names the build and the version, which is what a support call asks first', () => {
    const markup = render(LICENSED);
    expect(markup).toContain(t('about.build_title'));
    expect(markup).toContain('1.1.0');
    expect(markup).toContain('abcdef123456');
    // Both are Latin runs inside an Arabic page: an unisolated id at the end of a line moves its
    // punctuation, which is why every code on this screen sits in an LTR island.
    expect(markup).toContain('dir="ltr"');
  });

  it('shows the licence as its facts: state, date, count and device code', () => {
    const markup = render(LICENSED);
    expect(markup).toContain(t('settings.software_license.st_active'));
    expect(markup).toContain(t('about.license_valid_until'));
    // Numeric day-first inside the island, not the long-month form: a date read down a phone line.
    expect(markup).toContain('31/03/2027');
    expect(markup).toContain('102');
    expect(markup).toContain('HW-4F19-A2C7');
    expect(markup).not.toContain(t('settings.software_license.upload'));
  });

  it('reads an expired licence as expired, and offers no control the gate does not let you reach', () => {
    const markup = render({
      ...LICENSED,
      status: 'read_only',
      valid_until: '2026-12-15T00:00:00+02:00',
      days_left: 0,
    });
    expect(markup).toContain(t('settings.software_license.st_read_only_expired'));
    expect(markup).toContain(t('about.license_expired_at'));
    expect(markup).toContain('15/12/2026');
    // «صالح حتى» on a licence that has ended is the contradiction the settings card had to fix, and a
    // remaining-days row on an ended licence is the same contradiction a second way.
    expect(markup).not.toContain(t('about.license_valid_until'));
    expect(markup).not.toContain(t('about.license_days_left'));
    // THE ACTIVATION CONTROL IS NOT HERE ON PURPOSE. An unlicensed device never reaches this page: the
    // shell's licence gate re-gates and renders its own recovery card, which carries the upload. A control
    // on a page the gate does not let you reach is a control nobody can press.
    expect(markup).not.toContain(t('settings.software_license.upload'));
    // The device code is still the thing the reader has to send, before and after expiry.
    expect(markup).toContain('HW-4F19-A2C7');
  });

  it('raises the same two warnings the settings card raises, in the same words', () => {
    // 12 days is inside the product's own 14-day window, and the number alone makes the reader do the
    // arithmetic and then know what 14 means.
    const expiring = render({
      ...LICENSED,
      valid_until: '2026-12-31T00:00:00+02:00',
      days_left: 12,
    });
    expect(expiring).toContain(t('settings.software_license.expiring_soon'));
    // A licence in grace is not "active with 0 days": the state and the banner both say so.
    const grace = render({
      ...LICENSED,
      status: 'grace',
      valid_until: '2026-12-15T00:00:00+02:00',
      days_left: 0,
      grace_until: '2026-12-29T00:00:00+02:00',
    });
    expect(grace).toContain(t('settings.software_license.grace_banner'));
    expect(grace).toContain(t('settings.software_license.st_grace'));
    expect(grace).not.toContain(t('settings.software_license.expiring_soon'));
  });

  it('says which build will carry the number when this tree has no commit to name', async () => {
    vi.resetModules();
    const saved = process.env.NEXT_PUBLIC_BUILD_ID;
    delete process.env.NEXT_PUBLIC_BUILD_ID;
    const FreshAbout = (await import('@/app/(app)/about/page')).default;
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(['license-status'], LICENSED);
    const markup = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <FreshAbout />
      </QueryClientProvider>,
    );
    process.env.NEXT_PUBLIC_BUILD_ID = saved;
    expect(markup).toContain(t('about.build_unknown'));
    // A hole is not a dash: the card names the build that will carry the number instead of drawing a
    // value that failed to load.
    expect(markup).not.toContain('>—<');
  });

  it('prints the device code through a failed status read, and still says the read failed', () => {
    // THE SUPPORT CALL THIS SCREEN EXISTS FOR. The status read failed, so the card cannot say the
    // state, the dates or the count - but the code is what the pharmacy reads out, and it comes from
    // its own allowlisted read now. Rendered as the card the page uses for that branch, so the DOM
    // asserted here is the DOM the branch produces.
    const markup = renderToStaticMarkup(
      <LicenseReadFailed
        deviceCode={DEVICE_CODE}
        deviceLoading={false}
        deviceFailed={false}
        onRetry={() => {}}
      />,
    );
    expect(markup).toContain(t('about.license_read_failed'));
    // The about lane's sentences and retry survive the merge: the hint says who to ask, and the
    // retry is the button - not `QueryError`, whose sentence sends a cashier to a file they cannot open.
    expect(markup).toContain(t('about.license_read_failed_hint'));
    expect(markup).toContain(t('common.retry'));
    expect(markup).toContain(t('about.license_device'));
    expect(markup).toContain(DEVICE_CODE);
    // THE CODE MUST NOT LAUNDER THE FAILURE INTO A SUCCESS: no licence state, date or count is
    // invented beside it, and the failure keeps the retry that fixes it.
    expect(markup).not.toContain(t('settings.software_license.st_active'));
    expect(markup).not.toContain(t('about.license_valid_until'));
    expect(markup).not.toContain(t('about.license_days_left'));
  });

  it('says the code could not be read rather than pretending the device has none', () => {
    // Both reads down: the row must not print «مش متاح», which is the "this device has no code"
    // answer and would send the support call looking for a code that exists.
    const markup = renderToStaticMarkup(
      <LicenseReadFailed deviceCode={null} deviceLoading={false} deviceFailed onRetry={() => {}} />,
    );
    expect(markup).toContain(t('about.license_read_failed'));
    expect(markup).toContain(t('shell.hwid_unavailable'));
    expect(markup).not.toContain(t('about.license_na'));
  });

  it('never prints a dash for a code that exists but has not arrived', () => {
    // The third answer: the device read is still in flight. A dash here reads as "no code", which is
    // the conflation the split removes, so the row shows it is waiting instead.
    const markup = renderToStaticMarkup(
      <LicenseReadFailed deviceCode={null} deviceLoading deviceFailed={false} onRetry={() => {}} />,
    );
    expect(markup).toContain(t('about.license_read_failed'));
    expect(markup).not.toContain(t('about.license_na'));
    expect(markup).not.toContain(t('shell.hwid_unavailable'));
  });
});

// THE WINDOW A CORRECTED CLOCK IS GRANTED SELLS, AND THE CARD MUST SAY UNTIL WHEN.
// A window nobody can see the end of is a pharmacy that finds out by being refused a sale.
it('names the deadline of a correction window', () => {
  const html = render({
    ...LICENSED,
    status: 'clock_correction',
    diagnostic: 'clock_ahead:clock:25920000',
    clock_correction_until: '2026-12-31T23:59:00+00:00',
  });
  expect(html).toContain('31/12/2026');
  expect(html).toContain('ملف ترخيص جديد');
});

it('shows no correction strip on an ordinary licence', () => {
  const html = render(LICENSED);
  expect(html).not.toContain('ملف ترخيص جديد');
});
