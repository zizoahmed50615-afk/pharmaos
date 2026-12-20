'use client';

/**
 * Re-issuing a receipt the authority marked Invalid.
 *
 * A re-issue is not an edit. It adds a second document that names the first, the authority keeps
 * both, and the old row stays as the evidence of what was rejected - so the modal says that in
 * words at the moment the action is taken, asks for the reason in the person's own words, and
 * asks for their password because the person doing it should be the one who can prove they meant
 * to. Copied in shape from the DDI override modal: same scrim, same panel, same Escape handling.
 */
import { Button, Field, Input } from '@pharmaos/ui';
import { useEffect, useRef, useState } from 'react';

import { reissueEreceipt, type EReceiptRow } from '@/lib/api';
import { formatApiErrorMessage, t } from '@/lib/i18n';

export function EreceiptReissueModal({
  row,
  onClose,
  onDone,
}: {
  row: EReceiptRow;
  onClose: () => void;
  onDone: () => void;
}) {
  const [reason, setReason] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cancelRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    cancelRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const submit = async () => {
    if (submitting) return;
    setError(null);
    setSubmitting(true);
    try {
      await reissueEreceipt(row.id, { password, reason: reason.trim() });
      onDone();
    } catch (err) {
      setError(formatApiErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--scrim)] p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ereceipt-reissue-title"
    >
      <div className="sheet-max-h-tall w-full max-w-lg overflow-y-auto rounded-[var(--radius-lg)] border border-border bg-panel p-6 shadow-xl">
        <h2 id="ereceipt-reissue-title" className="text-lg text-ink">
          {t('compliance.reissue_title')}
        </h2>
        {/* The sentence that must not be left to inference: nothing is replaced. */}
        <p className="mt-2 text-sm text-ink-muted" data-ereceipt-reissue-keeps-old="">
          {t('compliance.reissue_explainer')}
        </p>
        <p className="mt-1 font-mono text-xs text-ink-muted" dir="ltr">
          {row.invoice_number ?? row.invoice_id.slice(0, 8)}
        </p>

        <div className="mt-4 space-y-3">
          <Field label={t('compliance.reissue_reason')} required>
            {(control) => (
              <Input
                {...control}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={300}
              />
            )}
          </Field>
          <Field label={t('compliance.reissue_password')} required>
            {(control) => (
              <Input
                {...control}
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
              />
            )}
          </Field>
          {error !== null && (
            <p className="text-sm text-danger" role="alert">
              {error}
            </p>
          )}
        </div>

        <div className="mt-6 flex flex-wrap justify-end gap-2">
          <Button ref={cancelRef} variant="outline" onClick={onClose} disabled={submitting}>
            {t('compliance.reissue_cancel')}
          </Button>
          <Button
            onClick={submit}
            disabled={submitting || reason.trim().length < 3 || password.length === 0}
          >
            {submitting ? t('compliance.reissuing') : t('compliance.reissue_confirm')}
          </Button>
        </div>
      </div>
    </div>
  );
}
