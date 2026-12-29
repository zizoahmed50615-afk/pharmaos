'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { useQuery } from '@tanstack/react-query';
import { z } from 'zod';

import { Button, Card, CardContent, CardHeader, Icon, Input, Label, Spinner } from '@pharmaos/ui';

import { ApiRequestError, getLicenseStatus, login, verifyTotp } from '@/lib/api';
import { BrandLockup } from '@/components/brand';
import { LicenseUploadButton, licenseStatusLabel } from '@/components/license-upload';
import { useAuth } from '@/lib/auth-store';
import { localizedErrorMessage, t } from '@/lib/i18n';
import { formatDate } from '@/lib/format';

// Form validation (React Hook Form + Zod — CLAUDE.md stack).
const loginSchema = z.object({
  username: z.string().min(1, 'validation.username_required'),
  password: z.string().min(1, 'validation.password_required'),
});
type LoginForm = z.infer<typeof loginSchema>;

export default function LoginPage() {
  const router = useRouter();
  const setUser = useAuth((s) => s.setUser);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [showPassword, setShowPassword] = useState(false);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginForm>({ resolver: zodResolver(loginSchema) });

  // F-08c: the owner's password alone no longer opens a session. When the API
  // answers with a challenge, this screen asks for the six-digit code (or a
  // recovery code) and finishes the login with it.
  const [challenge, setChallenge] = useState<string | null>(null);
  const [code, setCode] = useState('');
  const [verifying, setVerifying] = useState(false);

  // A PRESS BEFORE THE BUNDLE ARRIVES IS A REAL SIGN-IN, NOT A DEAD ONE.
  //
  // This screen is a client component, so until its JavaScript has run the form
  // has no React handler at all. It does not need one: `action="/login/submit"`
  // with `method="post"` makes that press the browser's own POST to a server
  // route that performs the same sign-in, and the moment the bundle arrives the
  // React handler takes the press instead and upgrades it to the in-page flow,
  // spinner and translated code and second factor included.
  //
  // There was a `hydrated` flag here that disabled this control and printed
  // «جارٍ تجهيز الصفحة…» until React mounted. It removed the dead press by
  // removing the press: on a device whose JavaScript never arrives the control
  // stayed disabled for good, so the native POST, the one path built for exactly
  // that device, could not be started from the only control that starts it. A
  // sign-in that is slow is a wait; a sign-in that cannot be started is a locked
  // door with a handle painted on it.

  // THE NO-JAVASCRIPT PATH COMES BACK HERE. `/login/submit` answers a wrong
  // password with a 303 to this screen carrying a code, because a form post
  // cannot raise an error in a page it has navigated away from. Read it once,
  // then take it out of the address bar so a refresh does not re-show a stale
  // failure and a copied link does not carry it.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get('error');
    if (!code) return;
    setErrorCode(code);
    params.delete('error');
    const query = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}`);
  }, []);

  const onSubmit = async (values: LoginForm) => {
    setErrorCode(null);
    try {
      const data = await login(values.username, values.password);
      if ('totp_required' in data && data.totp_required) {
        setChallenge(data.challenge);
        return;
      }
      setUser(data.user);
      router.replace('/');
    } catch (error) {
      // API returns stable codes; the UI translates them (CLAUDE.md error rules).
      setErrorCode(error instanceof ApiRequestError ? error.code : 'E-SYS-001');
    }
  };

  const onVerify = async () => {
    if (!challenge) return;
    setErrorCode(null);
    setVerifying(true);
    try {
      const data = await verifyTotp(challenge, code.trim());
      setUser(data.user);
      router.replace('/');
    } catch (error) {
      setErrorCode(error instanceof ApiRequestError ? error.code : 'E-SYS-001');
    } finally {
      setVerifying(false);
    }
  };

  // Device license watch (allowlisted — no session needed): surface an
  // activation box only when attention is required, otherwise stay out of
  // the way. A fresh activation refetches and the box disappears.
  const licenseQuery = useQuery({
    queryKey: ['license-status'],
    queryFn: getLicenseStatus,
    retry: false,
  });
  const lic = licenseQuery.data;
  const licenseAttention = !!lic && (lic.status !== 'active' || (lic.days_left ?? 999) <= 14);
  // Severity for the login box: read-only/expired/tampered states are blocking
  // (role="alert"); 'active yet expiring' and grace are informative
  // (role="status") — licenseStatusTone('active') is success, right for the
  // settings table, not for a warning box here.
  const licenseDanger =
    !!lic && ['read_only', 'tamper', 'clock_error', 'key_lost', 'error'].includes(lic.status);
  const keystoreUnavailable = lic?.diagnostic === 'device_keystore_unavailable';
  // The device cannot open a session while the licence is unusable: the API answers
  // E-LIC-001 whatever the password is. A form that looks usable in that state invites
  // a pharmacist to type a password that cannot work, and to conclude the password is
  // wrong. The fields and the button are disabled until the licence is sorted.
  //
  // TAMPER IS NOT ONE OF THOSE STATES (ruled 18 Dec). Clearing the flag is a manager's act
  // that needs a session, and a cold boot is the ordinary way a pharmacy meets this screen -
  // so refusing sign-in here made the recovery unreachable by construction: the licence
  // screen said "sign in to clear the flag", the button led to this form, and this form said
  // sign-in is impossible. Login succeeds while flagged and the session it issues reaches
  // the recovery surface and nothing else; the API enforces that, not this form.
  // READ_ONLY IS NOT ONE OF THOSE STATES EITHER (ruled 19 Dec). The state exists so a pharmacy that has not
  // renewed keeps READING AND EXPORTING its own records - that is the difference between a vendor a pharmacy
  // can trust with its patient records and one that holds them hostage over an invoice. Refusing sign-in here
  // did not merely contradict the API; it contradicted why the state exists, at the moment a renewal was
  // forgotten. The writes are refused by the API and proved so: sale, purchase, settings save and stock
  // adjustment each answer 403 E-LIC-002 at read_only. So the form lets the session through and says what
  // still works.
  const licenseBlocked =
    !!lic && ['unlicensed', 'key_lost', 'clock_error', 'error'].includes(lic.status);
  const licenseReadOnly = lic?.status === 'read_only';
  const licenseTamper = lic?.status === 'tamper';

  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <Card className="relative w-full max-w-sm">
        {/* Language toggle parked in the card corner — the header stays one
            centered brand block and the form reads top-to-bottom. */}
        <CardHeader className="items-center text-center">
          {/* Inline for the same reason as the sidebar: the wordmark is
              currentColor and must follow the theme. */}
          <BrandLockup className="h-12" />
          {/* <p>, not CardTitle (<h2>): the h1 below must stay the page's first
              and only heading — an h2 before h1 breaks the document outline. */}
          <p className="text-base font-medium text-ink-muted">{t('app.tagline')}</p>
        </CardHeader>
        <CardContent>
          <h1 className="mb-4 text-center text-lg font-bold">{t('login.title')}</h1>

          {/* Clear, translated error — never a technical message (UX rules). */}
          {errorCode && (
            <div
              role="alert"
              className="mb-4 rounded-[var(--radius-md)] border border-danger-border bg-danger-soft p-3 text-sm text-danger-ink"
            >
              {localizedErrorMessage(errorCode, 'حدث خطأ أثناء تسجيل الدخول — حاول مجدداً')}
            </div>
          )}

          {/* License activation — visible only when the device license needs
              attention (unlicensed / grace / expiring soon). Color and aria
              role follow severity: blocking states alert, expiring states
              whisper — and the days-left figure is shown so the reason is
              never a mystery. */}
          {licenseAttention && lic && (
            <div
              role={licenseDanger ? 'alert' : 'status'}
              className={`mb-4 space-y-2 rounded-[var(--radius-md)] border p-3 text-sm text-ink-muted ${
                licenseDanger
                  ? 'border-danger-border bg-danger-soft'
                  : 'border-warning-border bg-warning-soft'
              }`}
            >
              <div className="font-medium">{t('settings.software_license.title')}</div>
              <div>
                {keystoreUnavailable
                  ? t('login.license_keystore_missing')
                  : lic.status === 'key_lost'
                    ? t('login.license_key_missing')
                    : licenseStatusLabel(lic.status, lic)}
              </div>
              {/* «الأيام المتبقية على الانتهاء: 0» is a count of days remaining on a licence that has
                  ended - the fifth label tonight asserting what its state contradicts. Past tense, with the
                  date it ended, for every status that is past its valid_until. */}
              {lic.days_left != null && lic.days_left <= 14 && lic.status === 'active' && (
                <div>{t('login.license_days_left', { days: lic.days_left })}</div>
              )}
              {lic.status !== 'active' && lic.valid_until && (
                <div>
                  {t('login.license_ended_on', { date: formatLicenseDate(lic.valid_until) })}
                </div>
              )}
              {keystoreUnavailable ? (
                <div className="rounded-[var(--radius-sm)] border border-danger-border bg-danger-soft p-2 text-xs text-danger-ink">
                  {t('shell.keystore_recovery')}
                </div>
              ) : (
                <LicenseUploadButton
                  className="w-full"
                  onActivated={() => void licenseQuery.refetch()}
                />
              )}
            </div>
          )}

          {challenge ? (
            <form
              className="space-y-4"
              onSubmit={(event) => {
                event.preventDefault();
                void onVerify();
              }}
            >
              <p className="text-sm text-ink-muted">{t('login.totp_prompt')}</p>
              <div className="space-y-1.5">
                <Label htmlFor="totp-code">{t('login.totp_code')}</Label>
                <Input
                  aria-label={t('login.totp_code')}
                  id="totp-code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  autoFocus
                  dir="ltr"
                  className="tabular-nums tracking-code"
                  value={code}
                  onChange={(event) => setCode(event.target.value)}
                  required
                />
                <p className="text-xs text-ink-muted">{t('login.totp_recovery_hint')}</p>
              </div>
              <Button
                type="submit"
                className="w-full"
                disabled={verifying || code.trim().length < 6}
              >
                {t('login.totp_submit')}
              </Button>
              <button
                type="button"
                className="w-full text-xs text-ink-muted underline"
                onClick={() => {
                  setChallenge(null);
                  setCode('');
                  setErrorCode(null);
                }}
              >
                {t('login.totp_back')}
              </button>
            </form>
          ) : (
            <form
              onSubmit={handleSubmit(onSubmit)}
              action="/login/submit"
              method="post"
              className="space-y-4"
              noValidate
            >
              {/* A FORM WITH NO `action` IS A GET, AND A GET PUTS THE PASSWORD IN THE URL.
                  Before hydration this form has no React handler, so a press - or Enter in the
                  username field - is the browser's own submit. With no `action` and no `method`
                  the browser defaults to a GET to this same URL, serialising the two named fields
                  into the query string: the password lands in the address bar, in history, in any
                  proxy log, and in the Referer of whatever the page loads next. `method="post"`
                  alone stops that: the credentials go in the request body, which is not recorded
                  anywhere a URL is. `action` points at the handler that makes the same request a real
                  sign-in on a device whose JavaScript never arrives, and the control below is enabled in
                  the markup the server sends: that POST is the sign-in before hydration, not a fallback
                  hiding behind a disabled button. */}
              <div className="space-y-1.5">
                <Label htmlFor="username">{t('login.username')}</Label>
                <Input
                  aria-label={t('login.username')}
                  id="username"
                  autoComplete="username"
                  autoFocus
                  disabled={licenseBlocked}
                  className="disabled:bg-surface"
                  aria-invalid={!!errors.username}
                  {...register('username')}
                />
                {errors.username?.message && (
                  <p className="text-xs text-danger">{t(errors.username.message)}</p>
                )}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="password">{t('login.password')}</Label>
                <div className="relative">
                  <Input
                    id="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    aria-invalid={!!errors.password}
                    disabled={licenseBlocked}
                    className="pe-10 disabled:bg-surface"
                    {...register('password')}
                  />
                  {/* Visibility toggle — type="button" so it never submits the form. */}
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    disabled={licenseBlocked}
                    aria-label={t(showPassword ? 'login.hide_password' : 'login.show_password')}
                    aria-pressed={showPassword}
                    className="absolute inset-y-0 end-0.5 my-auto flex h-11 w-11 precise:h-9 precise:w-9 items-center justify-center rounded-[var(--radius-sm)] text-ink-muted hover:text-ink-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
                  >
                    <Icon name={showPassword ? 'eye_off' : 'eye'} size={16} />
                  </button>
                </div>
                {errors.password?.message && (
                  <p className="text-xs text-danger">{t(errors.password.message)}</p>
                )}
              </div>

              {/* Loading state on every async operation (UX rules). */}
              <Button
                type="submit"
                size="lg"
                className="w-full"
                disabled={isSubmitting || licenseBlocked}
                aria-busy={isSubmitting}
              >
                {isSubmitting ? (
                  <>
                    <Spinner className="size-4 border-[var(--on-primary)]/70" aria-hidden />
                    {t('login.submitting')}
                  </>
                ) : (
                  t('login.submit')
                )}
              </Button>
              {licenseBlocked && (
                <p className="text-center text-xs text-ink-muted">
                  {t('login.license_blocked_hint')}
                </p>
              )}
              {licenseReadOnly && !licenseBlocked && (
                <p className="text-center text-xs text-ink-muted">
                  {t('login.license_read_only_hint')}
                </p>
              )}
              {licenseTamper && !licenseBlocked && (
                <p className="text-center text-xs text-ink-muted">
                  {t('login.license_confined_hint')}
                </p>
              )}
            </form>
          )}
        </CardContent>
      </Card>
    </main>
  );
}

/** The same date the settings card prints, from the same formatter - a second formatter would drift. */
function formatLicenseDate(iso: string | null): string {
  if (!iso) return t('settings.software_license.na');
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return t('settings.software_license.na');
  return formatDate(d);
}
