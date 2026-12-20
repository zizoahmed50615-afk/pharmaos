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
