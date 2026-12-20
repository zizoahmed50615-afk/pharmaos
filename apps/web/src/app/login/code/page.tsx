'use client';

import { Button, Card, CardContent, CardHeader, Input, Label } from '@pharmaos/ui';

import { BrandLockup } from '@/components/brand';
import { t } from '@/lib/i18n';

/**
 * /login/code — the second step of signing in, for an account with a second factor.
 *
 * It is a plain form posting to `/login/submit/code`, so it finishes a sign-in
 * with no JavaScript at all: the challenge it is checked against lives in an
 * httpOnly cookie set by the step before, and this screen never holds it. That
 * is also why nothing here reads the challenge - a page that never sees a
 * credential cannot leak one.
 */
export default function LoginCodePage() {
  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <Card className="relative w-full max-w-sm">
        <CardHeader className="items-center text-center">
          <BrandLockup className="h-12" />
          <p className="text-base font-medium text-ink-muted">{t('app.tagline')}</p>
        </CardHeader>
        <CardContent>
          <h1 className="mb-4 text-center text-lg font-bold">{t('login.totp_title')}</h1>
          <form action="/login/submit/code" method="post" className="space-y-4">
            <p className="text-sm text-ink-muted">{t('login.totp_prompt')}</p>
            <div className="space-y-1.5">
              <Label htmlFor="totp-code">{t('login.totp_code')}</Label>
              <Input
                aria-label={t('login.totp_code')}
                id="totp-code"
                name="code"
                inputMode="numeric"
                autoComplete="one-time-code"
                autoFocus
                dir="ltr"
                className="tabular-nums tracking-code"
                required
              />
              <p className="text-xs text-ink-muted">{t('login.totp_recovery_hint')}</p>
            </div>
            <Button type="submit" className="w-full">
              {t('login.totp_submit')}
            </Button>
            <a className="block w-full text-center text-xs text-ink-muted underline" href="/login">
              {t('login.totp_back')}
            </a>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
