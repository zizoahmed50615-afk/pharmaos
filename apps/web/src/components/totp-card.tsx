'use client';

/**
 * F-08c — enrolling the owner account's second factor.
 *
 * Three states, in the order a person meets them: not enrolled (start, scan,
 * confirm), just confirmed (the recovery codes, shown once, with the warning that
 * they cannot be recovered later), and enrolled (how many recovery codes are
 * left, and a way to turn it off behind the password).
 *
 * No QR image: the secret and the otpauth:// URI are both shown, and every
 * authenticator app accepts either. A QR would mean a new dependency on a device
 * that is often offline, for a field the app can already type.
 */

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import { confirmTotp, disableTotp, enrolTotp, getTotpStatus } from '@/lib/api';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

export function TotpCard() {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ['totp-status'], queryFn: getTotpStatus, retry: false });

  const [pending, setPending] = useState<{ secret: string; uri: string } | null>(null);
  const [code, setCode] = useState('');
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [password, setPassword] = useState('');

  const start = useMutation({
    mutationFn: enrolTotp,
    onSuccess: (data) => {
      setPending({ secret: data.secret, uri: data.otpauth_uri });
      setRecoveryCodes(null);
    },
    onError: (error) => toast.error(formatApiErrorMessage(error)),
  });

  const confirm = useMutation({
    mutationFn: () => confirmTotp(code.trim()),
    onSuccess: (data) => {
      setRecoveryCodes(data.recovery_codes);
      setPending(null);
      setCode('');
      toast.success(t('account.totp.enabled'));
      void qc.invalidateQueries({ queryKey: ['totp-status'] });
    },
    onError: (error) => toast.error(formatApiErrorMessage(error)),
  });

  const disable = useMutation({
    mutationFn: () => disableTotp(password),
    onSuccess: () => {
      setPassword('');
      setRecoveryCodes(null);
      toast.success(t('account.totp.disabled'));
      void qc.invalidateQueries({ queryKey: ['totp-status'] });
    },
    onError: (error) => toast.error(formatApiErrorMessage(error)),
  });

  const enrolled = status.data?.enrolled ?? false;

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="text-base">{t('account.totp.title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 pt-0">
        {status.isLoading ? (
          <div className="flex justify-center py-4">
            <Spinner />
          </div>
        ) : status.isError ? (
          <p role="alert" className="text-sm text-danger">
            {formatApiErrorMessage(status.error)}
          </p>
        ) : (
          <>
            <div className="flex items-center gap-2">
              <Badge tone={enrolled ? 'primary' : 'warning'}>
                {enrolled ? t('account.totp.on') : t('account.totp.off')}
              </Badge>
              {enrolled && (
                <span className="text-xs text-ink-muted">
                  {t('account.totp.remaining', {
                    n: String(status.data?.recovery_codes_remaining ?? 0),
                  })}
                </span>
              )}
            </div>
            <p className="text-xs text-ink-muted">{t('account.totp.hint')}</p>

            {recoveryCodes && (
              <div
                role="alert"
                className="space-y-2 rounded-[var(--radius-md)] border border-warning-border bg-warning-soft p-3"
              >
                <p className="text-sm font-medium text-ink-muted">
                  {t('account.totp.recovery_title')}
                </p>
                <ul
                  dir="ltr"
                  className="grid grid-cols-2 gap-1 font-mono text-xs tabular-nums text-ink"
                >
                  {recoveryCodes.map((recovery) => (
                    <li key={recovery}>{recovery}</li>
                  ))}
                </ul>
                <p className="text-xs text-ink-muted">{t('account.totp.recovery_warning')}</p>
              </div>
            )}

            {!enrolled && !pending && (
              <Button
                type="button"
                onClick={() => start.mutate()}
                disabled={start.isPending}
                className="focus-visible:ring-2 focus-visible:ring-primary-500"
              >
                {t('account.totp.start')}
              </Button>
            )}

            {!enrolled && pending && (
              <form
                className="space-y-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  confirm.mutate();
                }}
              >
                <div>
                  <Label htmlFor="totp-secret">{t('account.totp.secret')}</Label>
                  <Input
                    aria-label={t('account.totp.secret')}
                    id="totp-secret"
                    readOnly
                    dir="ltr"
                    className="font-mono text-xs"
                    value={pending.secret}
                  />
                </div>
                <p className="break-all text-xs text-ink-muted" dir="ltr">
                  {pending.uri}
                </p>
                <div>
                  <Label htmlFor="totp-confirm-code">{t('account.totp.code')}</Label>
                  <Input
                    aria-label={t('account.totp.code')}
                    id="totp-confirm-code"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    dir="ltr"
                    className="tabular-nums tracking-code"
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    required
                  />
                </div>
                <Button
                  type="submit"
                  disabled={confirm.isPending || code.trim().length < 6}
                  className="focus-visible:ring-2 focus-visible:ring-primary-500"
                >
                  {t('account.totp.confirm')}
                </Button>
              </form>
            )}

            {enrolled && (
              <form
                className="flex flex-wrap items-end gap-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  disable.mutate();
                }}
              >
                <div className="min-w-[220px]">
                  <Label htmlFor="totp-disable-password">{t('account.totp.password')}</Label>
                  <Input
                    aria-label={t('account.totp.password')}
                    id="totp-disable-password"
                    type="password"
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    required
                  />
                </div>
                <Button
                  type="submit"
                  variant="outline"
                  disabled={disable.isPending || !password}
                  className="focus-visible:ring-2 focus-visible:ring-primary-500"
                >
                  {t('account.totp.disable')}
                </Button>
              </form>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
