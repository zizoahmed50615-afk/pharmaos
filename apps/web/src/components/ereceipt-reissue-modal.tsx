'use client';

/**
 * Issuing a replacement for an e-receipt the authority would not take.
 *
 * Two repairs, one panel, because the person's part is the same in both - give the reason in your
 * own words, prove it is you - and what differs is what the authority will hold afterwards:
 *
 *   reissue  the authority marked the receipt Invalid. It holds that document and judged it wrong,
 *            so a NEW document is added that names it, and the old one stays as the evidence.
 *   repair   the authority refused the document at submission. It holds nothing that refers to it,
 *            so the corrected document takes the refused one's place in the device chain and there
 *            is no earlier uuid to name.
 *
 * The screen says which one it is doing before the person commits, and what happened afterwards -
 * the new document's uuid, and which rows the authority and the audit log now hold. A modal that
 * closed on success and left the list to be re-read would make the result an inference, and an
 * e-receipt is a document a pharmacist has to be able to point at.
 *
 * Copied in shape from the DDI override modal: same scrim, same panel, same Escape handling.
 */
import { Button, Field, Input } from '@pharmaos/ui';
import { useEffect, useRef, useState } from 'react';

import { reissueEreceipt, repairEreceipt, type EReceiptRow } from '@/lib/api';
import { formatApiErrorMessage, t } from '@/lib/i18n';

export type EreceiptRepairMode = 'reissue' | 'repair';

export function EreceiptReissueModal({
  row,
  mode = 'reissue',
  onClose,
  onDone,
}: {
  row: EReceiptRow;
  mode?: EreceiptRepairMode;
  onClose: () => void;
  onDone: () => void;
}) {
  const [reason, setReason] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The result of the attempt, held here rather than inferred from the list afterwards.
  const [result, setResult] = useState<{ uuid: string; supersedes: string } | null>(null);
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
      const body = { password, reason: reason.trim() };
      if (mode === 'repair') {
        const repaired = await repairEreceipt(row.id, body);
        setResult({ uuid: repaired.eta_uuid ?? '', supersedes: repaired.supersedes_uuid });
      } else {
        const reissued = await reissueEreceipt(row.id, body);
        setResult({ uuid: reissued.eta_uuid ?? '', supersedes: reissued.replaces_uuid });
      }
      onDone();
    } catch (err) {
      setError(formatApiErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  // Literal keys, not composed ones: a composed key turns a word the dictionary has never seen
  // into Latin text on an Arabic screen, and the dictionary test can only check keys it can read.
  const copy =
    mode === 'repair'
      ? {
          title: t('compliance.repair_title'),
          explainer: t('compliance.repair_explainer'),
          confirm: t('compliance.repair_confirm'),
          submitting: t('compliance.resending'),
          done: t('compliance.repair_done'),
          doneBody: t('compliance.repair_done_body', {
            uuid: result?.uuid ?? '',
            refused: result?.supersedes ?? '',
          }),
        }
      : {
          title: t('compliance.reissue_title'),
          explainer: t('compliance.reissue_explainer'),
          confirm: t('compliance.reissue_confirm'),
          submitting: t('compliance.reissuing'),
          done: t('compliance.reissue_done'),
          doneBody: t('compliance.reissue_done_body', {
            uuid: result?.uuid ?? '',
            refused: result?.supersedes ?? '',
          }),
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
          {copy.title}
        </h2>
        {/* The sentence that must not be left to inference: what the authority will hold. */}
        <p className="mt-2 text-sm text-ink-muted" data-ereceipt-reissue-keeps-old="">
          {copy.explainer}
        </p>
        <p className="mt-1 font-mono text-xs text-ink-muted" dir="ltr">
          {row.invoice_number ?? row.invoice_id.slice(0, 8)}
        </p>

        {result !== null ? (
          // THE RESULT, not a closed dialog. The uuid is the only handle anyone has on a document
          // at the authority, and the audit sentence says where the refusal it answers still lives.
          <div className="mt-4 space-y-2" data-ereceipt-result="">
            <p className="text-sm text-ink">{copy.done}</p>
            <p className="text-sm text-ink-muted">{copy.doneBody}</p>
            <p className="font-mono text-xs text-ink-muted" dir="ltr">
              {result.uuid}
            </p>
          </div>
        ) : (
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
        )}

        <div className="mt-6 flex flex-wrap justify-end gap-2">
          {result !== null ? (
            <Button onClick={onClose}>{t('compliance.done_close')}</Button>
          ) : (
            <>
              <Button ref={cancelRef} variant="outline" onClick={onClose} disabled={submitting}>
                {t('compliance.reissue_cancel')}
              </Button>
              <Button
                onClick={submit}
                disabled={submitting || reason.trim().length < 3 || password.length === 0}
              >
                {submitting ? copy.submitting : copy.confirm}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
