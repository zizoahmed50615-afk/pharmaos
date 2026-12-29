'use client';

import { useQuery } from '@tanstack/react-query';

import { Badge, Card, CardContent, CardHeader, CardTitle, Spinner } from '@pharmaos/ui';

import { licenseStatusLabel, licenseStatusTone } from '@/components/license-upload';
import { CopyButton } from '@/components/copy-button';
import { Fact, Code } from '@/components/about-facts';
import { LicenseReadFailed } from '@/components/license-read-failed';
import { getLicenseDevice, getLicenseStatus } from '@/lib/api';
import { t } from '@/lib/i18n';
import { counted, DAYS } from '@/lib/arabic-count';

// THE VERSION IS THE PACKAGE'S, IMPORTED RATHER THAN INLINED. A `process.env.NEXT_PUBLIC_*` value only
// exists in a bundle whose config defines it, so a version read that way is blank in the render harness
// and in anything else that does not run `next build` - a card nobody can photograph, and therefore a
// card nobody has looked at. A JSON import is resolved by both bundlers, so the number is real wherever
// the page renders. The build id cannot travel that way - it comes from git at build time - so it stays
// an env value and says so in words when it is absent instead of drawing a dash.
import webPackage from '../../../../package.json';

const BUILD_ID = (process.env.NEXT_PUBLIC_BUILD_ID ?? '').trim();

/**
 * Data-source credits. This card is a licence condition, not decoration:
 * the eg-drugs catalogue is offered as CC BY 4.0 by its uploader, so the
 * attribution below is the condition of that offer, not proof that clearance for
 * a paid product has been obtained (it is pending, see catalog/README.md).
 * NLM asks for its acknowledgement sentence to travel with RxNorm-derived data. Keys are
 * spelled out as literals because the i18n gate checks every static t() call.
 *
 * The two URIs are rendered as TEXT, not as links. PharmaOS runs with no
 * internet (Wave 1 §1 offline guard), so an anchor to a remote host is a link
 * that cannot open; a readable, typeable URI is what CC BY 4.0 asks for and what
 * actually helps the pharmacist. Nothing here is ever fetched. These two lines
 * are the only remote-host exceptions the guard allows, by exact string — see
 * _ALLOWED_REMOTE_LINES in apps/api/tests/test_wave1_offline_assets.py.
 */
const CATALOG_URI = 'https://github.com/mahmoudfalous/eg-drugs';
const RXNORM_URI = 'https://www.nlm.nih.gov/research/umls/rxnorm/';

/**
 * A NUMERIC DAY-FIRST DATE, IN AN LTR ISLAND, ON PURPOSE.
 *
 * The product's own formatter prints a long month («31 مارس 2027») because ICU's numeric pattern for
 * Arabic arrives with bidi marks that turn «31/03» into «3103/» inside a Latin run. That reasoning is
 * about an UNISOLATED date. A date that is a support fact gets read aloud and typed into a ticket, so
 * it is numeric day-first - and `Ltr` isolates the run, which removes the reason the long month existed.
 * 31 cannot be a month, so the two readings the long form was protecting against cannot occur here.
 */
function numericDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  // A LICENCE'S VALID-UNTIL IS A CALENDAR DATE, NOT AN INSTANT. The server sends the day the
  // licence was issued for with the pharmacy's offset on it (2027-03-31T00:00:00+02:00). Reading
  // it back with getDate()/getMonth()/getFullYear() answers "which day is that instant in THIS
  // machine's timezone", so a device whose OS timezone is behind the issuer's printed the licence
  // one day early - an expiry shown before it happens. CI caught it because CI runs in UTC and the
  // test asserted the Cairo day: green on a laptop in Cairo, red on every machine that is not.
  const calendar = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (calendar) return `${calendar[3]}/${calendar[2]}/${calendar[1]}`;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()}`;
}

export default function AboutPage() {
  // THE ONE READ ON THIS SCREEN, AND IT NEEDS NO PERMISSION. `/api/v1/license/status` is in the
  // unauthenticated, unlicensed allowlist by design (P4 §6): a freshly installed device has to be able
  // to inspect its own state before anyone has logged in. It sends the state, the dates and the device
  // code, and never the signature, the customer name or the licence id - so the one screen a cashier
  // without `settings.view` can open is also the one that can answer a support call.
  const licence = useQuery({
    queryKey: ['license-status'],
    queryFn: getLicenseStatus,
    retry: false,
  });

  // THE CODE HAS ITS OWN READ, BECAUSE THE READ ABOVE IS THE ONE THAT FAILS. `/license/status` is
  // the endpoint whose failure produces the card's "cannot be read" state, and it used to be the
  // only source of the device code - so the one screen a support call starts on ("open about and
  // read me the code") went blank exactly when something was wrong, and it could not tell "this
  // device has no code" from "we could not read it". `GET /api/v1/license/device` answers from the
  // snapshot with the hwid and nothing else, and it is allowlisted exactly where status is, so a
  // status read that fails for any reason other than the licence itself leaves the code printed.
  //
  // It runs beside the status read rather than only after it fails: a retry of one must not depend
  // on the other, and the row it feeds is the same row either way.
  const device = useQuery({
    queryKey: ['license-device'],
    queryFn: getLicenseDevice,
    retry: false,
  });

  const data = licence.data;
  // The narrow read first, the wide one as its fallback: one row, one value, and the value survives
  // a failure of either read.
  const deviceCode = device.data?.hwid ?? data?.hwid ?? null;
  const status = data?.status ?? null;
  const validUntil = numericDate(data?.valid_until);
  // Days left is the API's number while the licence is running, and the grace window's own count while
  // it is in grace - computed from `grace_until`, because the constant that makes that window is the
  // server's and duplicating it here is how two clocks drift apart. Never negative: a closed window is
  // zero days, not minus one.
  const daysLeft = (() => {
    if (!data) return null;
    if (status === 'active') return data.days_left ?? null;
    if (status === 'grace' && data.grace_until) {
      const ms = new Date(data.grace_until).getTime() - Date.now();
      if (!Number.isFinite(ms)) return null;
      return Math.max(0, Math.ceil(ms / 86_400_000));
    }
    return null;
  })();
  const mismatchDeadline = numericDate(data?.device_mismatch_deadline);
  // THE WINDOW A CORRECTED CLOCK IS GRANTED. It sells, and the date it stops is the whole point of
  // the strip: a pharmacy that learns it by being refused a sale has been told too late.
  const correctionDeadline = numericDate(data?.clock_correction_until);
  const inCorrectionWindow = status === 'clock_correction';
  // A LICENCE ON THE WRONG DEVICE NEVER REACHES ITS DATE. The alert names the day it stops; printing
  // «صالح حتى 31/03/2027» and «باقي 102 يوم» underneath it answers the card's only question twice, with
  // the second answer wrong. Same rule as the expired state: a date the device will not get to is not a
  // fact about this device, so it is not printed.
  const mismatch = data?.device_mismatch === true;
  // THE SAME TWO WARNINGS THE SETTINGS CARD RAISES, for the same two states and in the same words: a
  // licence inside its last two weeks, and one that has run out and is being kept alive by the grace
  // window. A cashier reading «باقي 12 يوم» has to do the arithmetic and then know what 14 means; the
  // screen that owns the rule says it out loud, and this one should not say it differently or not at all.
  const showExpiring = status === 'active' && daysLeft !== null && daysLeft <= 14;

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">{t('about.title')}</h1>
        <p className="text-sm text-ink-muted">{t('about.subtitle')}</p>
      </div>
      {/* WHAT A SUPPORT CALL STARTS WITH, BAKED INTO THE BUILD. No request, no permission, no network:
          both numbers are fixed when the installer is built, so a cashier can read them out on a till
          that cannot reach anything. */}
      <Card>
        <CardHeader>
          <CardTitle>{t('about.build_title')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm text-ink-muted">
          <dl className="space-y-2">
            <Fact label={t('about.version')}>
              <Code>{webPackage.version}</Code>
            </Fact>
            <Fact label={t('about.build')}>
              {BUILD_ID ? (
                <Code>{BUILD_ID}</Code>
              ) : (
                // A HOLE IS NOT A DASH. Where the build has no commit to name - a source drop with no
                // git metadata - the card says which build will carry the number rather than drawing a
                // dash a reader would take for a value that failed to load.
                <span className="font-normal text-ink-muted">{t('about.build_unknown')}</span>
              )}
            </Fact>
          </dl>
          <p className="text-xs">{t('about.build_hint')}</p>
          {/* THE OTHER WAY A SUPPORT CALL GOES IS A MESSAGE. The device code has had a copy control since
              the second round; the two numbers the sentence above calls the first thing the developer asks
              about had none, so they were retyped from the screen into a chat by hand. One control copies
              the pair, because the pair is what gets pasted. */}
          <CopyButton
            value={BUILD_ID ? `${webPackage.version} (${BUILD_ID})` : webPackage.version}
            label={t('about.build_copy')}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{t('about.license_title')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 text-sm">
          {/* A RETRY IS NOT A FIRST LOAD. `isLoading` is true again while a failed read is being
              retried, and on that branch the spinner used to replace the card - so the device code
              vanished for the length of every retry, on the screen that exists to print it. The
              failure keeps its card (and its own retry) until an answer actually arrives. */}
          {licence.isLoading && !licence.isError ? (
            <div className="flex justify-center py-4">
              <Spinner />
            </div>
          ) : licence.isError || !data ? (
            <LicenseReadFailed
              deviceCode={deviceCode}
              deviceLoading={device.isLoading}
              deviceFailed={device.isError}
              onRetry={() => void licence.refetch()}
            />
          ) : (
            <>
              {status === 'read_only' && (
                <p
                  role="alert"
                  className="rounded-[var(--radius-md)] border border-danger-border bg-danger-soft p-3 font-semibold text-danger-ink"
                >
                  {t('about.license_renew')}
                </p>
              )}
              {status === 'grace' && (
                <p
                  role="alert"
                  className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 font-semibold text-ink-muted"
                >
                  {t('settings.software_license.grace_banner')}
                </p>
              )}
              {status === 'grace' && (
                <p className="text-sm text-ink-muted">{t('about.license_renew')}</p>
              )}
              {showExpiring && (
                <p
                  role="alert"
                  className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 font-semibold text-ink-muted"
                >
                  {t('settings.software_license.expiring_soon')}
                </p>
              )}
              {mismatch && (
                <p
                  role="alert"
                  className="rounded-[var(--radius-md)] border border-danger-border bg-danger-soft p-3 font-semibold text-danger-ink"
                >
                  {mismatchDeadline
                    ? t('about.license_mismatch_deadline', { date: mismatchDeadline })
                    : t('about.license_mismatch')}
                </p>
              )}
              {/* PERSISTENT, NOT A TOAST: the window is three days long and the sentence has to be
                  on the screen every time somebody looks, with the date it ends. */}
              {inCorrectionWindow && (
                <p
                  role="alert"
                  className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 font-semibold text-warning-ink"
                >
                  {correctionDeadline
                    ? t('settings.software_license.clock_correction_banner', { date: correctionDeadline })
                    : t('settings.software_license.st_clock_correction')}
                </p>
              )}
              {/* NO ACTIVATION CONTROL HERE, AND THE FRAME IS WHY. The first version of this card carried
                  the upload button for a device with no licence, on the reasoning that a card which says
                  the licence is missing and offers no way to fix it is an instruction without a control.
                  The capture refused the state: an unlicensed device never reaches /about at all. The
                  shell's licence gate (`(app)/layout.tsx`) re-gates on any status outside
                  active/grace/read_only and renders `LicenseRecoveryCard` full-screen, which already
                  carries the device code, a copy button and the upload. A second control on a page the
                  gate does not let you reach is a control nobody can press, so the screen states the
                  facts it can be seen stating and leaves activation where it lives. */}
              <dl className="space-y-2">
                <Fact label={mismatch ? t('about.license_state_record') : t('about.license_state')}>
                  <Badge tone={licenseStatusTone(status)}>{licenseStatusLabel(status, data)}</Badge>
                </Fact>
                {!mismatch && validUntil && (
                  <Fact
                    label={
                      status === 'active'
                        ? t('about.license_valid_until')
                        : t('about.license_expired_at')
                    }
                  >
                    <Code>{validUntil}</Code>
                  </Fact>
                )}
                {!mismatch && daysLeft !== null && (
                  <Fact label={t('about.license_days_left')}>
                    <span className="tabular-nums">
                      {/* THE NUMBER AND ITS NOUN GO THROUGH THE COUNTING RULE. Written by hand as a numeral
                          beside a unit string, this reads «9 يوم» for 3 to 10 and «238 يوم» above that - right
                          for every licence except the last ten days, which is exactly when the screen is read.
                          counted() owns the form: «9 أيام», «238 يوماً», «يومان». */}
                      {counted(daysLeft, DAYS)}
                    </span>
                  </Fact>
                )}
                <Fact label={t('about.license_device')}>
                  {deviceCode ? (
                    // A CODE A PERSON HAS TO RETYPE FROM A PHONE SCREEN INTO A SUPPORT FORM IS A CODE
                    // THAT ARRIVES WRONG. The shell's recovery card has had a copy control all along;
                    // this is the same code on the same kind of screen and it had none.
                    <span className="inline-flex flex-wrap items-center gap-2">
                      <Code>{deviceCode}</Code>
                      <CopyButton value={deviceCode} label={t('about.license_copy')} />
                    </span>
                  ) : (
                    <span className="font-normal text-ink-muted">{t('about.license_na')}</span>
                  )}
                </Fact>
              </dl>
              <p className="text-xs text-ink-muted">{t('about.license_device_hint')}</p>
            </>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{t('about.scope_title')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm leading-7 text-ink-muted">
          <p>{t('about.scope_body')}</p>
          <p className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3 font-semibold">
            {t('about.limitations')}
          </p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{t('about.credits_title')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4 text-sm leading-7 text-ink-muted">
          <p className="text-ink-muted">{t('about.credits_intro')}</p>
          <ul className="space-y-4">
            <li className="space-y-1 rounded-[var(--radius-md)] border border-border p-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-ink">{t('about.credits_catalog_name')}</span>
                <Badge tone="primary">{t('about.credits_catalog_licence')}</Badge>
              </div>
              <p>{t('about.credits_catalog_body')}</p>
              <p className="text-xs text-ink-muted">
                {t('about.credits_catalog_link')}:{' '}
                <span dir="ltr" className="text-ink-muted select-all">
                  {CATALOG_URI}
                </span>
              </p>
            </li>
            <li className="space-y-1 rounded-[var(--radius-md)] border border-border p-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold text-ink">{t('about.credits_rxnorm_name')}</span>
                <Badge tone="neutral">{t('about.credits_rxnorm_licence')}</Badge>
              </div>
              <p>{t('about.credits_rxnorm_body')}</p>
              {/* The NLM sentence is a verbatim English quotation: force LTR so RTL
                  bidi does not move its punctuation to the other end. */}
              <p
                dir="ltr"
                className="rounded-[var(--radius-md)] bg-surface p-3 text-xs leading-6 text-ink-muted"
              >
                {t('about.credits_rxnorm_notice')}
              </p>
              <p className="text-xs text-ink-muted">
                {t('about.credits_rxnorm_link')}:{' '}
                <span dir="ltr" className="text-ink-muted select-all">
                  {RXNORM_URI}
                </span>
              </p>
            </li>
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
