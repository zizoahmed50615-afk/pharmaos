'use client';

import { Button, Card, CardContent, CardHeader, CardTitle, Spinner } from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { useEffect } from 'react';

import { ChangePasswordScreen } from '@/components/change-password-screen';
import { CommandPaletteMount } from '@/components/command-palette-mount';
import { IconRail } from '@/components/icon-rail';
import { PageBoundary } from '@/components/page-boundary';
import { CartPersistenceBootstrap } from '@/components/cart-persistence-bootstrap';
import { TabBar } from '@/components/tab-bar';
import { Toaster } from '@/components/toaster';
import { Topbar } from '@/components/topbar';
import { TimezoneNotice } from '@/components/timezone-notice';
import { LicenseUploadButton } from '@/components/license-upload';
import { TamperRecovery } from '@/components/tamper-recovery';
import { CopyButton } from '@/components/copy-button';
import {
  ApiRequestError,
  fetchMe,
  getLicenseStatus,
  readFailure,
  type FailureFacts,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { localizedErrorMessage, t } from '@/lib/i18n';

/**
 * The error code each non-operational licence status stands for. The API's own mapping
 * (middleware step 4): a tampered flag and a clock error are both the integrity check
 * failing, a missing key is its own code, and an unavailable state is a retry.
 */
/**
 * THE STATUSES THE SHELL LETS THROUGH. One list, read by the shell AND by
 * license-status-words.test.ts, because that test's whole reason for existing is that a word reached
 * the API and not the screen. `clock_correction` is here because the API SERVES it: the correction
 * window is a device that may sell for 72 hours, and its card carries the date it stops.
 */
export const LICENSE_OPERATIONAL_STATUSES = [
  'active',
  'grace',
  'read_only',
  'clock_correction',
] as const;

const LICENSE_STATUS_CODE: Record<string, string> = {
  tamper: 'E-LIC-006',
  // A CLOCK THAT DISAGREES IS NOT A TAMPER, and it stopped borrowing the integrity sentence: E-LIC-006 is an
  // accusation with no cure; the clock words say what the disagreement is and what settles it.
  // clock_error has no producer (removed 27 Dec 2026, audit N7): an exception reading the clock
  // maps to one of the two states that exist. It still maps here so a row written by an older
  // build renders the clock_ahead sentence instead of the unknown-state wall.
  clock_error: 'E-LIC-012',
  // THE CLOCK WAS SET FORWARD ONCE AND THE CHAIN VERIFIES. This word had no entry here, so the map fell
  // through to E-LIC-001 and a pharmacy was told to activate a licence it already had. Its cure is a licence
  // issued at or after the last activation, and the sentence says so.
  clock_ahead: 'E-LIC-012',
  key_lost: 'E-LIC-008',
  error: 'E-LIC-007',
  unlicensed: 'E-LIC-001',
  // TWO MORE WORDS THE MAP NEVER LEARNED, found by the test that compares it with the API's vocabulary rather
  // than trusting it: a revoked licence (E-LIC-010) and a device that cannot hold its clock key (E-LIC-009) both
  // fell through the same hole as clock_ahead. The codes already existed; only this map was missing them.
  revoked: 'E-LIC-010',
  // A DEVICE THAT CANNOT HOLD ITS CLOCK KEY IS NOT A DEVICE WITH NO ROUTE. It mapped to E-LIC-009,
  // which the card treats as "device security keys unavailable" and answers by replacing the upload
  // button with "restore the device keys first" - an action no route performs. The cure is the
  // licence file itself, which re-establishes the key, so it maps to the key-lost state that keeps
  // the upload in front of the reader.
  clock_key_unavailable: 'E-LIC-008',
};

/**
 * A STATUS THIS SCREEN DOES NOT KNOW IS NOT AN ACTIVATION. The fallback used to be E-LIC-001, so any word the
 * map had not learned yet rendered as "activation required" - which is how clock_ahead told a licensed pharmacy
 * to activate. An unknown word now says it is unknown and asks for the status, because the next status the API
 * adds must not be readable as an instruction that is wrong.
 */
const UNKNOWN_LICENSE_CODE = 'E-LIC-014';

function errorCodeOf(error: unknown): string | null {
  return error instanceof ApiRequestError ? error.code : null;
}

/**
 * The failure class an unexpected error carried, if any. The catch-all used to answer E-SYS-001
 * with nothing but an incident id, so a refused database connection and a real bug looked the same
 * on screen - and telling them apart took a log dive per incident.
 */
function failureOf(error: unknown): FailureFacts | null {
  return error instanceof ApiRequestError ? readFailure(error.details) : null;
}

/**
 * Authenticated shell. Bootstraps the session via /me and gates the dashboard:
 * unauthenticated users are redirected to /login. The shell itself works
 * offline once loaded (offline-first) — only the initial session check needs
 * the local API, which is on localhost.
 *
 * Boot failures NEVER hang on the spinner: every settled non-session state
 * renders an actionable screen (license activation with the device HWID, or a
 * generic error with a retry button).
 */
// THE BOOT DEADLINE, IN ONE PLACE.
// Long enough that a slow-but-working API on a pharmacy's own machine never trips it, short enough that a
// cashier is not staring at a spinner while a customer waits. A card that says what happened after fifteen
// seconds beats a spinner that says nothing forever.
const BOOT_DEADLINE_MS = 15_000;

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const setUser = useAuth((s) => s.setUser);
  // The rail's contents depend on the role, so the shell subscribes to it: a
  // permission that changes mid-session must redraw the rail, not wait for the
  // next navigation.
  const role = useAuth((s) => s.user?.role);
  const permissionsLoaded = useAuth((s) => s.permissionsLoaded());

  // THE BOOT READ HAS A DEADLINE, AND THE DEADLINE IS ON THE REQUEST.
  //
  // `retry: false` covers a request that FAILS. Nothing covered a request that never settles - a captive
  // portal, a proxy that accepts and goes quiet, a socket that opens and stops - and in that state the shell
  // sat on `shell.loading` (thirteen characters and a spinner) with no nav, no tabs and nothing to press, for
  // as long as the tab stayed open. A reports-lane capture caught exactly that frame.
  //
  // The deadline aborts the fetch, so the socket is dropped rather than left pending behind a card. The card
  // the user then sees is the existing BootErrorScreen, reached by time instead of by failure - same screen,
  // same words, same retry. Nothing latches: no deadline state is stored, so any later attempt that answers
  // renders the shell and the card is gone. The retry re-arms a fresh deadline because the timer lives inside
  // the attempt, not in the component.
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['me'],
    queryFn: async ({ signal }) => {
      const controller = new AbortController();
      const timer = setTimeout(
        () => controller.abort(new DOMException('boot deadline', 'TimeoutError')),
        BOOT_DEADLINE_MS,
      );
      const forward = () => controller.abort(signal?.reason);
      signal?.addEventListener('abort', forward, { once: true });
      try {
        return await fetchMe(controller.signal);
      } finally {
        clearTimeout(timer);
        signal?.removeEventListener('abort', forward);
      }
    },
    retry: false,
  });
  // Live license gate (P4-M2): a session can outlive its license. The
  // cold-boot E-LIC gate below only fires when the FIRST /me fails, so a
  // license that degrades mid-session (tamper / key_lost / error /
  // unlicensed) used to leave every page rendered with 503 toasts (observed
  // live in the 2026-10-30 VM round). Poll the allowlisted status endpoint
  // and re-gate the whole shell. grace/read_only keep the app usable per the
  // licensing ladder; a failed poll (offline) keeps pages up — offline-first.
  const licenseQuery = useQuery({
    queryKey: ['license-status'],
    queryFn: getLicenseStatus,
    retry: false,
    refetchInterval: 30_000,
    enabled: !!data?.user,
    staleTime: 10_000,
  });
  // AND `clock_correction` IS OPERATIONAL, because the API serves it: the correction window is a
  // device that MAY SELL (72 hours, once per rolling year) and the strip on the licence cards says
  // until when. Leaving it out of this list would lock the shell on a device the server has just
  // allowed, and the window would exist on the API and nowhere a pharmacist can see it.
  const licenseOperational =
    licenseQuery.data === undefined ||
    (LICENSE_OPERATIONAL_STATUSES as readonly string[]).includes(licenseQuery.data.status);

  useEffect(() => {
    if (data?.user) setUser(data.user);
  }, [data, setUser]);

  const code = errorCodeOf(error);

  useEffect(() => {
    // Unauthorized -> back to login. Other errors keep their own screen below
    // so the user isn't kicked out on a transient blip while offline.
    if (isError && code === 'E-AUTH-001') {
      router.replace('/login');
    }
  }, [isError, code, router]);

  if (isLoading || (isError && code === 'E-AUTH-001')) {
    return (
      <div className="flex min-h-screen items-center justify-center gap-3 text-ink-muted">
        <Spinner />
        <span>{t('shell.loading')}</span>
      </div>
    );
  }

  // License gate (P4-M2): unlicensed / tamper / key_lost / clock_error / error
  // states answer /me with E-LIC-*. Show the activation screen with the device
  // HWID instead of hanging — the full /activation upload flow lands in P4-M3.
  if (isError && code !== null && code.startsWith('E-LIC-')) {
    return (
      <LicenseRequiredScreen
        code={code}
        failure={failureOf(error)}
        onRetry={() => void refetch()}
      />
    );
  }

  // Live re-gate: the license degraded while a session was already loaded.
  if (data?.user && !licenseOperational) {
    return (
      <LicenseRequiredScreen
        // THE REASON, NOT A DEFAULT. This passed E-LIC-001 ("activation required") whatever
        // the status was, so a tampered device was told to activate a licence it already has -
        // and the sentence it printed was the card's own title, twice over. The status is the
        // reason, and the screen says it.
        code={LICENSE_STATUS_CODE[licenseQuery.data?.status ?? ''] ?? UNKNOWN_LICENSE_CODE}
        onRetry={() => {
          void licenseQuery.refetch();
          void refetch();
        }}
      />
    );
  }

  if (isError || !data?.user) {
    // API unreachable, 5xx, or any other boot failure — actionable error with
    // a retry button (CLAUDE.md UX rules: clear errors with resolution steps).
    return <BootErrorScreen failure={failureOf(error)} onRetry={() => void refetch()} />;
  }

  // A TEMPORARY PASSWORD REPLACES THE SHELL, IT DOES NOT SIT INSIDE IT.
  // The API refuses every route except /auth/me, the password change and logout while
  // `password_change_required` is set (deps.get_current_user, E-AUTH-007), so mounting the shell
  // would draw a full application in which every control fails. The form is the only thing that
  // works, so it is the only thing shown; onDone re-reads /me, and the flag the server just
  // cleared is what lets the shell through.
  if (data.user.password_change_required) {
    return <ChangePasswordScreen onDone={() => void refetch()} />;
  }

  return (
    // App-shell scroll contract: the root is pinned to the viewport (h-screen)
    // and ONLY <main> scrolls (min-h-0 + overflow-y-auto). `min-h-screen` here
    // instead let the document grow with long page content — the WINDOW then
    // scrolled and the sidebar/topbar slid out of view, leaving the sidebar's
    // stretched white background as an empty strip (it looked "disappeared").
    // print: variants unpin the shell so full-length receipts still paginate.
    // His mock-up of 16 Dec has no text sidebar: the only vertical element is
    // the icon rail, at the inline-start edge (the right in Arabic, which is the
    // first flex child under RTL). The grouped menus in the top bar are the
    // navigation, and under 768px the drawer inside them is.
    <div className="flex h-screen flex-col overflow-hidden print:h-auto print:overflow-visible">
      <Topbar />
      {/* His call: the rail begins where the tabs begin. It used to run the full
          height from the top of the page, so its first icon sat beside the brand
          and the account cluster instead of beside the content. Now the top bar
          spans the width and the rail starts at the tab strip, sharing a top
          line with it. */}
      <div className="flex min-h-0 flex-1 print:overflow-visible">
        <IconRail role={role} />
        {/* THE TOAST GETS A BAND, NOT AN OVERLAY, AT EVERY WIDTH. Measured on the opening screen at 390: a
            toast covering the stock card's own sentence («قيمة ما على الرفوف في يوم التشغيل بالتكلفة...»)
            by 223x45 of its 292x48 - a toast hiding the sentence that explains the number it just saved.
            The toaster publishes --toast-band (its measured height plus its margin); the .toast-band class
            in globals.css reserves it here, so content ends where the toast begins and nothing is under it.
            It is a class rather than an inline style because the spacing suite refuses an inline one, and
            the value has to be read at run time, so no Tailwind step can carry it.
            A fixed overlay that reserves nothing is a toast that always covers the last thing it covered. */}
        <div className="toast-band flex min-h-0 min-w-0 flex-1 flex-col">
          <CommandPaletteMount />
          <CartPersistenceBootstrap />
          <TabBar />
          {/* Below the strip, at the visual left: the one identity in the shell,
              plus refresh and text size. In its own row so it can never sit on
              top of a notice's dismiss control. The spacer is the first flex
              child, which is the right-hand side in this RTL shell, so the
              cluster lands on the left without a logical-property guess. */}
          {/* On the dashboard the notice is part of the one alert stack, below
            the critical alerts, so the two messages are read as one thing. On
            every other screen it stays here, because a security notice does not
            depend on which page is open. */}
          {/* A device whose clock is in the wrong zone prints wrong times on every
              receipt. It is not a page-level concern, so it sits in the shell and
              says itself once per session. */}
          <TimezoneNotice />
          {/* THE PERMISSION SET IS MISSING, SO SAY SO. Every gate on the client answers "no" until the
              server's effective codes arrive - that is the fail-closed rule - but a silent refusal renders
              as a screen with everything hidden, which reads as "this account may do nothing" rather than
              as "we do not know yet". The set arrives with /auth/me and with the login response; if it did
              not, the honest screen is this banner and the page underneath it, not a blank page. */}
          {!permissionsLoaded ? (
            <div
              role="status"
              className="border-b border-warning/40 bg-warning-soft px-4 py-2 text-sm text-ink"
            >
              {t('permissions.not_loaded')}
            </div>
          ) : null}
          {/* min-h-0 is the linchpin: a flex item defaults to min-height:auto,
            so without it <main> grows to its content height instead of
            scrolling, and overflow-y-auto never engages. */}
          {/* data-shell-scroll IS THE SCROLL CONTRACT'S HOOK, and it was missing here while
            globals.css styled it: `[data-shell-scroll]` carries the shell's scrollbar rules,
            and nothing in the tree carried the attribute, so those rules applied to no element
            and every gate that identifies the shell's own region - the boot error screen also
            renders a <main> - had nothing to read. It is on this element and not on the boot
            card, which is the point: the attribute says "this is the application, not the
            screen that replaces it when the application cannot start". */}
          <main
            data-shell-scroll=""
            className="min-h-0 flex-1 overflow-y-auto p-[var(--page-margin)] print:overflow-visible"
          >
            {/* A PAGE'S RENDER ERROR STOPS AT THIS LINE. Measured 2026-12-19: a 200 whose
                payload shape a page did not expect threw during render, and with nothing above
                the page catching it React unmounted the root - no header, no rail, no tabs, an
                empty body at 1440 and at 390. The frame is the application; a page is a region
                inside it, and a region failing must not be able to take the frame with it. */}
            <PageBoundary message={t('common.unexpected_response')} retryLabel={t('common.retry')}>
              {children}
            </PageBoundary>
            {/* THE HONEST PRINTED PAGE. The print block hides every element and un-hides only the
                printable sheets, so a screen that carries none prints a white page - which reads as
                a printer fault, a paper fault or the pharmacist's own mistake, and says nothing.
                This note is in the document on every screen and shown in print media only when the
                page carries no sheet: one sentence naming what does print, instead of silence. */}
            <p className="print-no-sheet" data-print-no-sheet="">
              {t('common.print_no_sheet')}
            </p>
          </main>
        </div>
      </div>
      <Toaster />
    </div>
  );
}

/** The two file names the screen tells a person to use. Constants, not sentences: a name that
 *  sits inside a sentence is a name that reorders and wraps. */
const FILE_NAMES = { license: '.license', tool: 'activate-pharmaos.bat' };

/**
 * THE RECOVERY CARD, as a pure function of what it is told.
 *
 * Split out of LicenseRequiredScreen so the harness can mount it: the three licence states are the
 * screen a paying customer meets at their worst moment, and until this split they had no frame and
 * nobody had looked at them. The container below keeps the queries; this keeps the markup, and there
 * is one copy of the markup.
 */
export function LicenseRecoveryCard({
  state,
  hwid,
  failure,
  keystoreUnavailable,
  tamperWithSession,
  canClearTamper,
  licenseMessage,
  onRetry,
  onSignIn,
  onActivated,
  onCleared,
  hwidLoading = false,
}: {
  state: 'never' | 'lost' | 'tamper' | 'other';
  hwid: string | null;
  failure?: FailureFacts | null;
  keystoreUnavailable?: boolean;
  tamperWithSession?: boolean;
  canClearTamper?: boolean;
  licenseMessage?: string;
  onRetry: () => void;
  onSignIn?: () => void;
  onActivated?: () => void;
  onCleared?: () => void;
  hwidLoading?: boolean;
}) {
  const isTamper = state === 'tamper';
  const normalizedTamper = tamperWithSession ?? false;
  const mayClear = canClearTamper ?? false;
  const stateTitle = {
    never: t('shell.license_state_never_title'),
    lost: t('shell.license_state_lost_title'),
    tamper: t('shell.license_state_tamper_title'),
    other: t('shell.license_title'),
  }[state];
  const stateBody = {
    never: t('shell.license_state_never_body'),
    lost: t('shell.license_state_lost_body'),
    tamper: t('shell.license_state_tamper_body'),
    other: null,
  }[state];
  const failureMessage = failure
    ? t(`settings.software_license.fail_${failure.failureClass}`)
    : null;
  const message = licenseMessage ?? '';
  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="items-center text-center">
          <div className="text-3xl font-bold text-primary-600">{t('app.name')}</div>
          <CardTitle className="text-base font-medium text-ink-muted">{stateTitle}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {/* The reason, once. When the recovery block is on screen it carries the reason and the
              cure; the generic "contact support" line would contradict it and, before this, it
              printed the card's own title a second time. */}
          {/* ONE PLAIN SENTENCE FIRST, and it says the thing the person is actually afraid of. This
              screen is met when the till will not open, and the first fear is that the day's sales are
              gone. Colloquial on purpose: it is the one sentence meant to be read at a counter, not
              skimmed. */}
          <p className="text-sm text-ink">{t('shell.license_reassure')}</p>
          {stateBody && <p className="text-sm text-ink-muted">{stateBody}</p>}
          {/* THE DEVICE CODE SITS DIRECTLY UNDER THE SENTENCE THAT ASKS FOR IT, in every state. In the
              tamper state it used to sit below the recovery block, so at 390 the code the support
              request is about was off the screen while the block above it asked for it. */}
          <div className="rounded-[var(--radius-md)] border border-border bg-surface p-3 text-center">
            <div className="text-xs text-ink-muted">{t('shell.hwid')}</div>
            {hwidLoading ? (
              <div className="flex items-center justify-center gap-2 py-2 text-ink-muted">
                <Spinner />
              </div>
            ) : hwid ? (
              <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
                <span className="text-lg font-bold tracking-wider text-ink tabular-nums" dir="ltr">
                  {hwid}
                </span>
                {/* The one value on this screen a pharmacist must transcribe exactly, and it had
                    no selection affordance at all. */}
                <CopyButton value={hwid} label={t('shell.hwid_copy')} />
              </div>
            ) : (
              <div className="mt-1 text-sm text-danger">{t('shell.hwid_unavailable')}</div>
            )}
          </div>

          {!normalizedTamper && (failureMessage ?? message) && (
            <div
              role="alert"
              className="rounded-[var(--radius-md)] border border-warning/40 bg-warning-soft p-3 text-start text-sm text-ink"
            >
              {failureMessage ?? message}
              {failure?.incidentId && (
                <span className="mt-1 block text-xs text-ink-muted">
                  {t('settings.software_license.fail_incident', { id: failure.incidentId })}
                </span>
              )}
            </div>
          )}

          {/* A flagged device that just booted has no session, and a cold boot is the ordinary
              way a pharmacy meets this screen. Sign-in is allowed for exactly this (ruled 18 Dec),
              so the screen offers it and says what it buys instead of leaving the person to guess
              why nothing else works. */}
          {isTamper && !mayClear && (
            <div className="rounded-[var(--radius-md)] border border-border bg-surface p-3 text-sm text-ink">
              <p>{t('shell.tamper_sign_in')}</p>
              <Button className="mt-2 w-full" onClick={() => onSignIn?.()}>
                {t('shell.tamper_sign_in_action')}
              </Button>
            </div>
          )}

          {(keystoreUnavailable ?? false) ? (
            <div className="rounded-[var(--radius-md)] border border-danger/30 bg-danger-soft p-3 text-sm text-danger-ink">
              {t('shell.keystore_recovery')}
            </div>
          ) : (
            <>
              {/* WHAT TO SEND, AND WHAT HAPPENS TO IT, IN THE ORDER IT HAPPENS. Three sentences a
                  pharmacist can follow without knowing what a .license file is. */}
              <ol className="list-none space-y-1 text-sm text-ink">
                <li>{t('shell.license_send_code')}</li>
                <li>{t('shell.license_support_issues')}</li>
                <li>{t('shell.license_load_file')}</li>
              </ol>
              {/* THE FILE-AND-BATCH STEPS ARE FOR THE TECHNICIAN, so they live behind a disclosure and
                  are not the instruction a pharmacist reads first. It was a technician's recovery written
                  on a pharmacist's screen: three numbered steps about putting a file beside an .exe. */}
              <details className="rounded-[var(--radius-md)] border border-border bg-surface p-3 text-sm text-ink-muted">
                {/* THE DISCLOSURE IS A CONTROL. A <summary> is focusable and pressable and carries no tabindex, so it
                was outside the target-size walk entirely until 115df0c7; measured 234x22 at 390 and 372x22 at
                1440 against a 44 floor. min-h-11 with the row's own padding, so the word stays where it was. */}
                {/* min-h-11 WITH PADDING, NOT flex. A <summary>'s disclosure triangle is a ::marker, and ::marker only
                  renders for display: list-item - `flex` silently removed it, so the disclosure became a bordered
                  box with a label and no sign it opens. On the licence screen that box sits between the support
                  paragraph and the two buttons, where an empty panel reads as a field somebody forgot to fill. */}
                <summary className="min-h-11 cursor-pointer py-3 text-ink">
                  {t('shell.license_tech_summary')}
                </summary>
                <p className="mt-2">{t('shell.license_tech_body')}</p>
                {/* A file name inside a running Arabic sentence is a name a pharmacist cannot retype:
                    neutral characters take the paragraph's direction (the dot moves to the wrong end)
                    and a long token wraps mid-name. So each name leaves the sentence: its own line,
                    monospace, direction-isolated, non-wrapping, with the copy control beside it. */}
                <ol className="mt-2 list-none space-y-3 text-sm text-ink-muted">
                  <li>
                    {t('shell.license_step1_text')}
                    <span className="mt-1 flex flex-wrap items-center gap-2">
                      <code
                        dir="ltr"
                        className="whitespace-nowrap rounded-[var(--radius-sm)] bg-surface px-2 py-1 font-mono text-xs text-ink"
                      >
                        {FILE_NAMES.license}
                      </code>
                      <CopyButton value={FILE_NAMES.license} label={t('shell.license_copy_file')} />
                    </span>
                  </li>
                  <li>
                    {t('shell.license_step2_text')}
                    <span className="mt-1 flex flex-wrap items-center gap-2">
                      <code
                        dir="ltr"
                        className="whitespace-nowrap rounded-[var(--radius-sm)] bg-surface px-2 py-1 font-mono text-xs text-ink"
                      >
                        {FILE_NAMES.tool}
                      </code>
                      <CopyButton value={FILE_NAMES.tool} label={t('shell.license_copy_tool')} />
                    </span>
                  </li>
                  <li>
                    {tamperWithSession
                      ? t('shell.license_step3_session')
                      : t('shell.license_step3')}
                  </li>
                </ol>
              </details>

              <LicenseUploadButton className="w-full" onActivated={() => onActivated?.()} />
            </>
          )}
          {/* Retry re-reads the same flag, so on a flagged device with the cure on screen it is
              not the primary action: it is the last thing to try, and it looks like it. And it has
              ONE home: when the recovery block is offered it carries the retry, beside the control
              whose state makes retrying meaningful. Two retry buttons on one screen is one too
              many, and the second was 500px away from the sentence that asked for it. */}
          {/* THE PRIMARY ACTION COMES BEFORE THE RECOVERY BLOCK. At 390 the tamper state used to end
              mid-way through that block, so the upload - the one thing the person can do - was off
              screen in the state where they are most upset. The rule: at 390 the primary action is
              visible without scrolling, in every state. */}
          {normalizedTamper && (
            <TamperRecovery hwid={hwid} onCleared={() => onCleared?.()} onRetry={onRetry} />
          )}
          {normalizedTamper && (
            <p className="text-sm text-ink-muted">{t('shell.tamper_alternative')}</p>
          )}
          {!normalizedTamper && (
            <Button variant="outline" className="w-full" onClick={onRetry}>
              {t('shell.retry')}
            </Button>
          )}
        </CardContent>
      </Card>
    </main>
  );
}

/**
 * The licence screen's container: it reads the status, decides the state, and hands the card everything
 * it needs. The markup lives in LicenseRecoveryCard so the harness can photograph the three states.
 */
function LicenseRequiredScreen({
  code,
  failure,
  onRetry,
}: {
  code: string;
  failure?: FailureFacts | null;
  onRetry: () => void;
}) {
  const router = useRouter();
  // Allowlisted endpoint (no session) — the only source of the HWID the owner needs to issue the file.
  const statusQuery = useQuery({
    queryKey: ['license-status'],
    queryFn: getLicenseStatus,
    retry: false,
  });
  const normalizedCode = code.startsWith('errors.') ? code.slice('errors.'.length) : code;
  const keystoreUnavailable =
    statusQuery.data?.diagnostic === 'device_keystore_unavailable' ||
    normalizedCode === 'E-LIC-009';
  const messageCode = keystoreUnavailable ? 'E-LIC-009' : normalizedCode;
  const state: 'never' | 'lost' | 'tamper' | 'other' =
    messageCode === 'E-LIC-006'
      ? 'tamper'
      : messageCode === 'E-LIC-008' || messageCode === 'E-LIC-009'
        ? 'lost'
        : messageCode === 'E-LIC-001'
          ? 'never'
          : 'other';
  const canClearTamper = useAuth((s) => s.hasPermission('settings.edit'));
  const isTamper = statusQuery.data?.status === 'tamper' || messageCode === 'E-LIC-006';
  return (
    <LicenseRecoveryCard
      state={state}
      hwid={statusQuery.data?.hwid ?? null}
      hwidLoading={statusQuery.isLoading}
      failure={failure}
      keystoreUnavailable={keystoreUnavailable}
      tamperWithSession={isTamper && canClearTamper}
      canClearTamper={canClearTamper}
      licenseMessage={localizedErrorMessage(messageCode, t('shell.license_check_failed'))}
      onRetry={() => {
        void statusQuery.refetch();
        onRetry();
      }}
      onSignIn={() => router.push('/login')}
      onActivated={() => {
        void statusQuery.refetch();
        onRetry();
      }}
      onCleared={() => {
        void statusQuery.refetch();
        onRetry();
      }}
    />
  );
}

function BootErrorScreen({
  failure,
  onRetry,
}: {
  failure?: FailureFacts | null;
  onRetry: () => void;
}) {
  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-md">
        <CardHeader className="items-center text-center">
          <div className="text-3xl font-bold text-primary-600">{t('app.name')}</div>
          <CardTitle className="text-base font-medium text-ink-muted">
            {t('shell.boot_error_title')}
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div
            role="alert"
            className="rounded-[var(--radius-md)] border border-danger/30 bg-danger-soft p-3 text-start text-sm text-danger-ink"
          >
            {/* WHAT KIND OF FAILURE IT WAS. The generic line above is true of every one of them,
                which is why it told a pharmacy nothing; when the answer named a class, that is the
                sentence they can repeat to support, with the incident id for the rest. */}
            {failure
              ? t(`settings.software_license.fail_${failure.failureClass}`)
              : t('shell.boot_error_body')}
            {/* The id renders in its own order without turning the line: a dir on the block flipped
                the alignment, so the card read as two alignments on the screen a pharmacy sees when
                nothing works. */}
            {failure?.incidentId && (
              <span className="mt-1 block text-xs text-danger-ink/80">
                {t('settings.software_license.fail_incident', { id: failure.incidentId })}
              </span>
            )}
          </div>
          <Button size="lg" className="w-full" onClick={onRetry}>
            {t('shell.retry')}
          </Button>
        </CardContent>
      </Card>
    </main>
  );
}
