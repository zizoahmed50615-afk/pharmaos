'use client';

import { Button, Card, CardContent, CardHeader, CardTitle, Input } from '@pharmaos/ui';
import { useMutation } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { changePassword, logout } from '@/lib/api';
import { t } from '@/lib/i18n';

/**
 * Full-screen gate for a temporary password: the shell stays unmounted.
 *
 * WHY THE WHOLE SCREEN AND NOT A BANNER. An account holding a password an administrator set
 * can do nothing else - the API refuses every route with E-AUTH-007 (deps.get_current_user) -
 * so a dismissible notice would leave the person on a dashboard where every control fails one
 * click at a time. The form is the only thing that works, so it is the only thing shown.
 *
 * The sign-out control is not decoration: the person may not be the one who should set this
 * password (a reset delivered to the wrong person, an account handed over at the counter), and
 * without it the only way out of the gate is to guess what the previous holder chose.
 */
export function ChangePasswordScreen({ onDone }: { onDone: () => void }) {
  const router = useRouter();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const change = useMutation({
    mutationFn: () => changePassword(current, next),
    onSuccess: onDone,
  });
  const mismatch = confirm.length > 0 && next !== confirm;

  const fields = [
    { id: 'current', label: t('account.password.current'), value: current, set: setCurrent },
    { id: 'new', label: t('account.password.new'), value: next, set: setNext },
    { id: 'confirm', label: t('account.password.confirm'), value: confirm, set: setConfirm },
  ];

  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>{t('password.change_required.title')}</CardTitle>
          <p className="text-sm text-muted-text">{t('password.change_required.body')}</p>
        </CardHeader>
        <CardContent>
          <form
            className="space-y-3"
            onSubmit={(event) => {
              event.preventDefault();
              if (current && next && next === confirm) change.mutate();
            }}
          >
            {fields.map((field) => (
              <label key={field.id} className="block text-sm font-medium">
                {field.label}
                <Input
                  type="password"
                  dir="ltr"
                  required
                  value={field.value}
                  onChange={(event) => field.set(event.target.value)}
                />
              </label>
            ))}
            {mismatch && (
              <p role="alert" className="text-sm text-danger">
                {t('account.password.mismatch')}
              </p>
            )}
            {change.isError && (
              <p role="alert" className="text-sm text-danger">
                {t('password.change_required.failed')}
              </p>
            )}
            <Button type="submit" className="w-full" disabled={change.isPending || mismatch}>
              {t('account.password.submit')}
            </Button>
            <Button
              type="button"
              variant="ghost"
              className="w-full"
              onClick={() => void logout().finally(() => router.replace('/login'))}
            >
              {t('password.change_required.sign_out')}
            </Button>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
