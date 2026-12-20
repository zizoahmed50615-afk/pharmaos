'use client';

/**
 * F-08 — a person changing their own password.
 *
 * The API has had `POST /api/v1/auth/password/change` since the self-service work
 * landed, but nothing in the UI called it, so in practice a cashier still had to
 * ask the owner for a new password and the owner ended up knowing every password
 * in the pharmacy. This card is that endpoint's screen.
 *
 * The form checks what it can before the round trip (length, the two fields
 * matching) and lets the API decide the rest — the breached-password list lives
 * on the server, offline, and its answer comes back as a rule code the card
 * translates rather than as "invalid password".
 */

import { Button, Card, CardContent, CardHeader, CardTitle, Field, Input } from '@pharmaos/ui';
import { useMutation } from '@tanstack/react-query';
import { useState } from 'react';

import { ApiRequestError, changePassword } from '@/lib/api';
import { counted, CHARACTERS } from '@/lib/arabic-count';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

const MIN_LENGTH = 12;

function violationMessages(error: unknown): string[] {
  if (!(error instanceof ApiRequestError)) return [];
  const details = error.details as { violations?: unknown } | undefined;
  const codes = Array.isArray(details?.violations) ? details.violations : [];
  return codes
    .map((code) => {
      if (code === 'password.too_short')
        return t('account.password.too_short', {
          n: counted(MIN_LENGTH, CHARACTERS, 'ar', 'oblique'),
        });
      if (code === 'password.too_long') return t('account.password.too_long');
      if (code === 'password.breached') return t('account.password.breached');
      return null;
    })
    .filter((message): message is string => message !== null);
}

export function ChangePasswordCard() {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => changePassword(current, next),
    onSuccess: () => {
      setCurrent('');
      setNext('');
      setConfirm('');
      setLocalError(null);
      toast.success(t('account.password.changed'));
    },
  });

  const submit = () => {
    if (next.length < MIN_LENGTH) {
      setLocalError(
        t('account.password.too_short', { n: counted(MIN_LENGTH, CHARACTERS, 'ar', 'oblique') }),
      );
      return;
    }
    if (next !== confirm) {
      setLocalError(t('account.password.mismatch'));
      return;
    }
    setLocalError(null);
    mutation.mutate();
  };

  const serverMessages = violationMessages(mutation.error);
  const failure = serverMessages.length
    ? serverMessages.join(' ')
    : mutation.isError
      ? formatApiErrorMessage(mutation.error)
      : null;

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="text-base">{t('account.password.title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 pt-0">
        <p className="text-xs text-ink-muted">
          {t('account.password.hint', { n: counted(MIN_LENGTH, CHARACTERS) })}
        </p>
        <form
          className="grid grid-cols-1 gap-4 sm:grid-cols-3"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <Field label={t('account.password.current')} required id="current-password">
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="current-password"
                value={current}
                onChange={(event) => setCurrent(event.target.value)}
              />
            )}
          </Field>
          <Field label={t('account.password.new')} required id="new-password">
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="new-password"
                value={next}
                onChange={(event) => setNext(event.target.value)}
              />
            )}
          </Field>
          <Field label={t('account.password.confirm')} required id="confirm-password">
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="new-password"
                value={confirm}
                onChange={(event) => setConfirm(event.target.value)}
              />
            )}
          </Field>
          <div className="sm:col-span-3 flex items-center gap-3">
            <Button type="submit" disabled={mutation.isPending || !current || !next || !confirm}>
              {t('account.password.submit')}
            </Button>
            {failure && (
              <p role="alert" className="text-sm font-medium text-danger">
                {failure}
              </p>
            )}
            {!failure && localError && (
              <p role="alert" className="text-sm font-medium text-danger">
                {localError}
              </p>
            )}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
