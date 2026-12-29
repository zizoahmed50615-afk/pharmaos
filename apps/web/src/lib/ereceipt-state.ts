/**
 * One vocabulary for the e-receipt's state, on every screen that shows it.
 *
 * The server names the same value twice: a receipt response carries
 * `ereceipt_state` and a queue row carries `status`. Both are the outbox row's
 * own status - the strings written by services/compliance/ereceipt_service.py -
 * plus two states only a receipt can have, because they describe the absence of
 * a usable row: `missing` and `qr_unavailable` (select_receipt_qr in
 * services/receipt_service.py).
 *
 * They are not one "done or not" pair, and reading them that way is how a
 * rejection goes unread:
 *
 *   pending         queued, never left this device
 *   held            waiting on another document: a credit note waits for the
 *                   receipt it refers to to be VALID, not merely accepted
 *   accepted        submitted, ETA answered 202. The authority has NOT judged it
 *   validated       the authority accepted it. The only state that means that
 *   failed          the attempt did not land (network, credentials, a 5xx)
 *   rejected        ETA read the document and refused it; retrying cannot help
 *   invalid         ETA judged the submitted receipt Invalid, with reasons
 *   unconfirmed     the attempt went out and no answer came back
 *   abandoned       attempts ran out
 *   missing         enrolled branch, no tax reference for this invoice
 *   qr_unavailable  the reference is stored, the QR cannot be derived from it
 *
 * `accepted` reading as "accepted by the authority" is the exact confusion this
 * file exists to stop: a 202 is not an acceptance, and the two are not synonyms.
 * The same eleven values are documented where they are stored, on the `status`
 * column of apps/api/.../models/compliance.py: that column is the source, this
 * module is the client's copy of it, and a status added in one must be added to
 * the other or the screen renders its raw key.
 */

import { t } from './i18n';
import type { EReceiptRow } from './api';

/** A state the server can hand a screen. `null` is the case beside them: the
 *  branch is not enrolled, so there is no e-receipt and nothing to say. */
export type EReceiptState =
  | 'pending'
  | 'held'
  | 'accepted'
  | 'validated'
  | 'failed'
  | 'rejected'
  | 'invalid'
  | 'unconfirmed'
  | 'abandoned'
  | 'missing'
  | 'qr_unavailable';

/** The statuses the outbox row itself can hold, which is every state the
 *  compliance table can show: a row exists there, or it does not appear. */
export const ERECEIPT_QUEUE_STATES: readonly EReceiptState[] = [
  'pending',
  'held',
  'accepted',
  'validated',
  'failed',
  'rejected',
  'invalid',
  'unconfirmed',
  'abandoned',
];

/** States only a RECEIPT can report, because they describe the absence of a
 *  usable row: an enrolled branch with no tax reference for this sale, and a
 *  reference whose QR cannot be derived. No queue row ever carries one, so the
 *  compliance table has no column value for them. */
export const ERECEIPT_RECEIPT_ONLY_STATES: readonly EReceiptState[] = ['missing', 'qr_unavailable'];

/** Every state as data, so a test walks the list instead of a comment. */
export const ERECEIPT_STATES: readonly EReceiptState[] = [
  ...ERECEIPT_QUEUE_STATES,
  ...ERECEIPT_RECEIPT_ONLY_STATES,
];

/** The authority has accepted the document. Nothing else means that. */
export function isEreceiptAccepted(state: string | null | undefined): boolean {
  return state === 'validated';
}

/** A human has to do something; the queue will not clear this row on its own. */
const ATTENTION_STATES: ReadonlySet<string> = new Set([
  'failed',
  'rejected',
  'invalid',
  'unconfirmed',
  'abandoned',
]);

export function needsAttention(state: string | null | undefined): boolean {
  return state != null && ATTENTION_STATES.has(state);
}

/**
 * Does the receipt carry the "not sent yet" line?
 *
 * The rule is the paper's, not a second opinion: receipt_service._ereceipt_note
 * says nothing when the branch is off ETA (state null) and nothing once the
 * authority holds the document (accepted, validated), and prints a sentence for
 * everything else. A screen that stayed quiet where the paper speaks would be
 * quieter than the document it hands the customer, and a screen that spoke where
 * the paper is silent would be a second, drifting fact.
 *
 * `qr_unavailable` is the one state that needs its own sentence rather than
 * "not sent": the reference is stored, so the document did reach the authority.
 */
export function isEreceiptUnsent(state: string | null | undefined): boolean {
  if (state === null || state === undefined) return false;
  return state !== 'accepted' && state !== 'validated';
}

export type EReceiptTone = 'neutral' | 'warning' | 'success' | 'danger' | 'primary';

/** Badge tone per state. An unknown state falls to neutral, never to success. */
export function ereceiptTone(state: string | null | undefined): EReceiptTone {
  switch (state) {
    case 'validated':
      return 'success';
    case 'accepted':
      return 'primary';
    case 'pending':
    case 'held':
    case 'missing':
    case 'qr_unavailable':
      return 'warning';
    case 'failed':
    case 'rejected':
    case 'invalid':
    case 'unconfirmed':
    case 'abandoned':
      return 'danger';
    default:
      return 'neutral';
  }
}

/**
 * The compliance filter value for "everything the authority has not accepted".
 *
 * It is a question, not a stored status, and the server answers it as
 * `status != validated` rather than as a list of bad states: a state added
 * later must never default to looking accepted.
 */
export const ERECEIPT_NOT_ACCEPTED = 'not_accepted';

/** The other side of that same question, as a filter value. */
export const ERECEIPT_ACCEPTED = 'validated';

/**
 * The recorded reason a row needs a human, in the server's own words.
 *
 * Two fields carry it and they are not interchangeable: an Invalid verdict keeps
 * the authority's reasons (`invalid_reasons.reasons`, written when the verdict
 * lands), while every other failure keeps the error the attempt raised
 * (`last_error`). Printing `last_error` beside an Invalid verdict would show the
 * previous attempt's network error next to a judgement the authority had already
 * delivered.
 *
 * Null when nothing was recorded, which is a real answer: a row can be
 * `unconfirmed` with no error text at all.
 */
export function ereceiptReason(
  row: Pick<EReceiptRow, 'status' | 'last_error' | 'invalid_reasons'>,
): string | null {
  if (row.status === 'invalid') {
    const reasons = row.invalid_reasons?.reasons;
    if (reasons && reasons.length > 0) return reasons.join(' · ');
  }
  return row.last_error;
}

/**
 * THE REASON, READY TO RENDER IN THE SCREEN'S LANGUAGE.
 *
 * The API records WHY a row needs a human as a code plus its facts (`last_error_code`,
 * `last_error_params`), and this turns that into the two shapes a screen can actually show:
 *
 *   - `ours`        a sentence this product wrote. The sentence comes from the dictionary, in the
 *                   reader's language. The technical detail (an exception, a validator's complaint)
 *                   is returned SEPARATELY rather than interpolated, because it is Latin text and
 *                   dropping it inside an Arabic sentence moves the bidi of everything around it.
 *   - `quotation`   the authority's own words. An Arabic lead-in, then the authority's text set
 *                   apart and left in the language it was written in. Never translated: a
 *                   translated quotation is a paraphrase nobody can check against the document.
 *   - `legacy`      a row written before 2026-12-27, whose reason is a stored English sentence.
 *                   Shown as it is, with the label that says so, rather than guessed at.
 *
 * WHICH SHAPE IS DECIDED BY THE FACTS, NOT BY A LIST HERE. A quoted reason is one whose parameters
 * carry the authority's words (`authority_message`, or the `reasons` the verdict named); every
 * other code is ours. Keeping a second copy of the API's `QUOTED` list in this file would let the
 * two disagree silently, and the failure mode is an authority quotation rendered as if this
 * product had written it.
 */
export type EreceiptReasonView =
  | { kind: 'ours'; text: string; detail: string | null }
  | { kind: 'quotation'; lead: string; quoted: string | null }
  | { kind: 'legacy'; text: string };

type ReasonRow = Pick<
  EReceiptRow,
  'status' | 'last_error' | 'last_error_code' | 'last_error_params' | 'invalid_reasons'
>;

/** The authority's words inside a reason's parameters, or null when there are none. */
function quotationFrom(params: Record<string, unknown>): string | null {
  const message = typeof params.authority_message === 'string' ? params.authority_message.trim() : '';
  if (message !== '') return message;
  const reasons = Array.isArray(params.reasons)
    ? params.reasons.filter((r): r is string => typeof r === 'string' && r.trim() !== '')
    : [];
  if (reasons.length > 0) {
    const status = typeof params.status === 'string' ? params.status.trim() : '';
    return status === '' ? reasons.join(' · ') : `${status}: ${reasons.join(' · ')}`;
  }
  return null;
}

/**
 * THE SENTENCE FOR EACH CODE, AS A LITERAL KEY PER CODE.
 *
 * `t(`ereceipt.reason.${code}`)` would be a key with no author: the dynamic-key gate counted it the
 * moment it existed, and the token gate cannot read a template whose entries do not agree on their
 * tokens (three of these carry {attempts} or {delay_seconds}, the rest carry none). A literal line
 * per code costs fourteen lines and buys both gates: a code added to the API with no sentence is a
 * missing line in this table, which the test beside this file names, and a renamed dictionary entry
 * is a line the i18n gate sees is dead.
 *
 * A function rather than a string, because `t` reads the active locale when it is called: a map of
 * strings built at module load would freeze whichever language was active first.
 */
const REASON_SENTENCE: Record<string, (params: Record<string, string | number>) => string> = {
  adapter_error: () => t('ereceipt.reason.adapter_error'),
  authority_marked_invalid: () => t('ereceipt.reason.authority_marked_invalid'),
  authority_refused: () => t('ereceipt.reason.authority_refused'),
  branch_cannot_issue: () => t('ereceipt.reason.branch_cannot_issue'),
  config_fault: (params) =>
    t('ereceipt.reason.config_fault', { delay_seconds: params.delay_seconds ?? 0 }),
  document_unbuildable: () => t('ereceipt.reason.document_unbuildable'),
  no_device: () => t('ereceipt.reason.no_device'),
  no_device_credit_note: () => t('ereceipt.reason.no_device_credit_note'),
  no_device_drain: () => t('ereceipt.reason.no_device_drain'),
  payload_build_failed: () => t('ereceipt.reason.payload_build_failed'),
  retryable_exhausted: (params) =>
    t('ereceipt.reason.retryable_exhausted', { attempts: params.attempts ?? 0 }),
  // Added with the credit-note tax-system row (20261229000700): the API writes this code when a
  // return credits a sale whose tax system the device never recorded. It was in SENTENCES on the
  // API side and in both dictionaries, but had no line here - which is the blank cell this table
  // exists to prevent, and the reason the e-receipt reason test named it on 2db013a.
  sale_tax_system_unknown: (params) =>
    t('ereceipt.reason.sale_tax_system_unknown', { system: params.system ?? '' }),
  unconfirmed: () => t('ereceipt.reason.unconfirmed'),
  unconfirmed_exhausted: (params) =>
    t('ereceipt.reason.unconfirmed_exhausted', { attempts: params.attempts ?? 0 }),
  verdict_unavailable: () => t('ereceipt.reason.verdict_unavailable'),
};

/** The codes this build can render, so the test beside this file can compare it with the API's. */
export const ERECEIPT_REASON_CODES = Object.keys(REASON_SENTENCE);

export function ereceiptReasonView(row: ReasonRow): EreceiptReasonView | null {
  const code = row.last_error_code;
  const params = (row.last_error_params ?? {}) as Record<string, unknown>;

  if (code) {
    const quoted = quotationFrom(params);
    if (quoted !== null) {
      // The lead-in is ours; the quotation is not. A code with no lead-in sentence still gets the
      // quotation shown - the authority's words are the evidence, and losing them because a
      // sentence is missing would hide the refusal itself.
      return { kind: 'quotation', lead: REASON_SENTENCE[code]?.({}) ?? '', quoted };
    }
    const sentence = REASON_SENTENCE[code];
    if (sentence !== undefined) {
      const scalars: Record<string, string | number> = {};
      for (const [key, value] of Object.entries(params)) {
        if (typeof value === 'string' || typeof value === 'number') scalars[key] = value;
      }
      return {
        kind: 'ours',
        text: sentence(scalars),
        detail: typeof params.detail === 'string' && params.detail !== '' ? params.detail : null,
      };
    }
    // A code this build has no sentence for: show what the API stored rather than nothing, and let
    // the legacy label say why it is in English.
    return row.last_error ? { kind: 'legacy', text: row.last_error } : null;
  }

  // A row written before the code column existed. An Invalid verdict's reasons ARE the authority's
  // words even here, so they get the quotation treatment; anything else is stored English prose.
  if (row.status === 'invalid') {
    const reasons = row.invalid_reasons?.reasons;
    if (reasons && reasons.length > 0) {
      return {
        kind: 'quotation',
        lead: t('ereceipt.reason.authority_marked_invalid'),
        quoted: reasons.join(' · '),
      };
    }
  }
  return row.last_error ? { kind: 'legacy', text: row.last_error } : null;
}
