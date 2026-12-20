'use client';

import { Button } from '@pharmaos/ui';

import { formatApiErrorMessage, t } from '@/lib/i18n';

/**
 * A refusal is not a failure a retry can change.
 *
 * E-AUTH-002 is the API's "your account does not hold this permission";
 * E-DDI-003 is the same answer on the drug-interaction acknowledge path. Both
 * come back identically however many times they are asked, so a button whose
 * only outcome is the same refusal teaches the user to keep pressing it and
 * hides the real next step (ask someone who can grant the permission).
 *
 * Everything else - the local service unreachable, a timeout, a 5xx - may well
 * succeed on a second attempt, and keeps its retry.
 */
export function isPermissionDenial(error: unknown): boolean {
  const code =
    typeof error === 'object' && error !== null ? (error as { code?: unknown }).code : undefined;
  return code === 'E-AUTH-002' || code === 'E-DDI-003';
}

export function QueryError({
  error,
  onRetry,
  size = 'sm',
  fallbackKey,
  subject,
}: {
  error: unknown;
  onRetry: () => void;
  size?: 'sm' | 'md';
  /**
   * THE THING THAT FAILED, AS A NOUN THE SCREEN NAMES - not a finished sentence.
   *
   * `fallbackKey` was the first shape of this and it is the wrong one: a screen that passes a whole
   * sentence cannot be made consistent with any other screen, because every screen writes its own words
   * for the same failure and the primitive has nothing to compose with. A subject composes: the primitive
   * owns the sentence («تعذر تحميل … أعد المحاولة …») and the screen owns the noun («قائمة الأدوية»). On
   * 20 December the catalogue passed a sentence, the primitive rendered its own generic subject instead,
   * and a failed list told a pharmacist that "the operation" had failed without saying which one.
   */
  subject?: string;
  /**
   * THE SCREEN KNOWS ITS SUBJECT, SO IT CAN SAY IT. Without this the component renders the dictionary's
   * default - «تعذر إتمام العملية» - for every unmapped code, on every screen, and a reader cannot tell
   * whether the page failed to load, a save failed, or the session expired: three different next actions,
   * one sentence. A screen that knows which query it just asked passes its own sentence here, and the
   * default stays the fallback for the case where nobody does.
   */
  fallbackKey?: string;
}) {
  if (isPermissionDenial(error)) {
    // A REFUSAL IS AN ANSWER, SO IT IS ANNOUNCED. Both sentences are one announcement - the title says
    // what happened, the body says the next step - and the alert is the pair, not the paragraph, so a
    // screen reader gets the whole answer instead of half of it.
    return (
      <div role="alert" className="space-y-2 py-6 text-center">
        <p className="text-sm font-medium text-ink">{t('common.no_permission_title')}</p>
        <p className="mx-auto max-w-sm text-sm text-ink-muted">{t('common.no_permission_body')}</p>
      </div>
    );
  }
  return (
    <div className="space-y-3 py-6 text-center">
      {/* THE FAILURE IS ANNOUNCED, NOT ONLY PAINTED. The sentence was text-danger in a plain <p>: visible,
          and silent to a screen reader, on every screen that renders this component. role="alert" sits on
          the sentence and not on the wrapper, so the announcement is the message and not the retry label. */}
      <p role="alert" className="text-sm font-medium text-danger">
        {subject
          ? t('common.load_failed_subject', { subject: t(subject) })
          : formatApiErrorMessage(error, fallbackKey)}
      </p>
      <Button variant="outline" size={size} onClick={onRetry}>
        {t('common.retry')}
      </Button>
    </div>
  );
}
