'use client';

import type { EreceiptReasonView } from '@/lib/ereceipt-state';
import { t } from '@/lib/i18n';

/**
 * WHY A RECEIPT NEEDS A HUMAN, IN THE LANGUAGE THE SCREEN IS IN.
 *
 * Three shapes, and the difference between them is the point (see ereceiptReasonView):
 *
 *   ours        an Arabic sentence from the dictionary, with the technical detail on its own line
 *               in the direction it was written - a Latin fragment inside an Arabic sentence moves
 *               the bidi of everything after it.
 *   quotation   the authority's own words under an Arabic lead-in, set apart and never translated.
 *               This is evidence about a government document; a translated quotation is a
 *               paraphrase nobody can check against what the authority actually sent.
 *   legacy      a stored English sentence from a row written before 2026-12-27, shown as it is
 *               with the label that says so.
 *
 * Before this, all three were one <p> printing whatever the API had stored, so an Arabic screen
 * showed "the receipt payload could not be built from the sale: KeyError: 'seller'" - measured on
 * the 1440 frame of 2026-12-27.
 */
export function EreceiptReason({ reason }: { reason: EreceiptReasonView }) {
  if (reason.kind === 'quotation') {
    return (
      <div className="space-y-1 text-xs text-danger">
        {reason.lead !== '' && <p dir="auto">{reason.lead}</p>}
        {reason.quoted !== null && (
          // The authority wrote this. `dir="ltr"` and the start border keep it visibly separate
          // from our sentence, so nobody reads it as something this product said.
          <p dir="ltr" className="border-s-2 border-danger/40 ps-2 text-start">
            {reason.quoted}
          </p>
        )}
      </div>
    );
  }

  if (reason.kind === 'legacy') {
    return (
      <div className="space-y-1 text-xs">
        <p className="text-ink-muted">{t('ereceipt.reason.legacy')}</p>
        <p className="text-danger" dir="ltr">
          {reason.text}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-1 text-xs text-danger">
      <p dir="auto">{reason.text}</p>
      {reason.detail !== null && (
        <p className="text-ink-muted">
          {t('ereceipt.reason.technical_detail')}
          {': '}
          <span dir="ltr" className="inline-block font-mono [unicode-bidi:isolate]">
            {reason.detail}
          </span>
        </p>
      )}
    </div>
  );
}
