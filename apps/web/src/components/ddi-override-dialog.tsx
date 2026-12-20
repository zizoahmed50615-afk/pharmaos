'use client';

import { useState } from 'react';
import { Button } from '@pharmaos/ui';
import { Input } from '@pharmaos/ui';
import { Modal } from '@pharmaos/ui';
import { Label } from '@pharmaos/ui';
import { ApiRequestError, issueDdiOverride } from '@/lib/api';
import { errorTextForCode, formatApiErrorMessage, t } from '@/lib/i18n';

/**
 * THE WAY PAST A CHECK THAT COULD NOT RUN, AND IT IS SOMEBODY ELSE'S DECISION.
 *
 * The pay path fails closed when the interaction check cannot run, so a blocked line had no route
 * forward at all. This dialog is that route: a manager's own credentials, verified server-side
 * against the acknowledgment permission, and a grant recorded in the DDI audit log with the failure
 * named before the token is returned.
 *
 * THE FAILURE IS NOT TYPED. It comes from the error the till already rendered - the same object
 * that produced the sentence the cashier read. A free-text box here would let an audit row say what
 * somebody was willing to write at 11pm with a customer waiting, which is not the same thing as
 * what happened. If the failure is empty the dialog does not offer the grant at all.
 */
export function DdiOverrideDialog({
  open,
  branchId,
  basketItems,
  failure,
  onClose,
  onGranted,
}: {
  open: boolean;
  branchId: string;
  basketItems: { medication_id: string; packaging_id: string; quantity: string }[];
  failure: string;
  onClose: () => void;
  onGranted: (token: string, approvedBy: string) => void;
}) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!open) return null;

  const canSubmit = failure.trim().length > 0 && username.trim().length > 0 && password.length > 0;
  // TWO AUDIENCES, TWO LINES. The manager about to sign their name needs a sentence; the audit log
  // needs the code. The failure arrives as `${code}: ${message}` from the till, so the code is the
  // first term - and a code the dictionary knows gets its own sentence, while one it does not gets
  // the plain statement that the check did not complete. Neither line is typed by hand here.
  const failureCode = (failure.split(':')[0] ?? '').trim();
  const failureSentence =
    errorTextForCode(failureCode) ?? t('pos.ddi_override_reason_unknown');

  return (
    <Modal open onClose={onClose} title={t('pos.ddi_override_title')}>
      <div className="space-y-4">
        <p className="text-sm text-ink-muted">{t('pos.ddi_override_hint')}</p>
        {/* WHAT IS BEING GRANTED, IN THE WORDS OF THE FAILURE. */}
        <p
          className="rounded-[var(--radius-md)] border border-border bg-surface-2 px-3 py-2 text-sm text-ink"
          data-pos-ddi-override-reason=""
        >
          {failureSentence}
        </p>
        <p
          className="rounded-[var(--radius-md)] border border-border bg-surface-2 px-3 py-2 text-xs text-ink-muted"
          data-pos-ddi-override-record=""
          dir="auto"
        >
          {t('pos.ddi_override_recorded_as', { failure })}
        </p>
        <div className="space-y-1">
          <Label htmlFor="ddi-override-user">{t('pos.ddi_override_user')}</Label>
          <Input
            id="ddi-override-user"
            // THE CONTROL NAMES ITSELF AS WELL AS BEING LABELLED. `htmlFor` + `id` is a valid
            // association and a screen reader honours it, but the accessible name should not depend on
            // a pairing that a refactor can break silently - and this is the dialog where a pharmacist
            // overrides a drug-interaction warning, so the field saying what it wants is the point.
            aria-label={t('pos.ddi_override_user')}
            autoComplete="off"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="ddi-override-pass">{t('pos.ddi_override_pass')}</Label>
          <Input
            id="ddi-override-pass"
            aria-label={t('pos.ddi_override_pass')}
            type="password"
            autoComplete="off"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        {error && (
          <p className="text-sm text-danger-ink" role="alert">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="outline" className="h-11" onClick={onClose} disabled={busy}>
            {t('common.cancel')}
          </Button>
          <Button
            className="h-11"
            disabled={!canSubmit || busy}
            onClick={() => {
              setBusy(true);
              setError(null);
              void issueDdiOverride({
                branch_id: branchId,
                basket_items: basketItems,
                failure: failure.trim(),
                approver_username: username.trim(),
                approver_password: password,
              })
                .then((res) => {
                  setPassword('');
                  onGranted(res.token, res.approved_by_name);
                })
                .catch((e) => {
                  // THE SCREEN NEVER DECIDES WHETHER THE CREDENTIALS WERE GOOD. A refusal from the
                  // server is shown as it came, because the server is the only thing that checked.
                  setError(
                    e instanceof ApiRequestError
                      ? formatApiErrorMessage(e)
                      : t('pos.ddi_override_failed'),
                  );
                })
                .finally(() => setBusy(false));
            }}
          >
            {t('pos.ddi_override_grant')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
