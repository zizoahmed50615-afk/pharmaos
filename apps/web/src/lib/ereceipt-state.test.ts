/**
 * The e-receipt state vocabulary, and the three questions a screen asks of it.
 *
 * These are the rules the compliance column and the sale-screen line depend on,
 * so they are tested here rather than through a rendered page: the value is one
 * string, and every screen that shows it must answer "is the authority holding
 * this receipt" the same way. A wrong answer here is a pharmacy reading
 * «مقبول» over a receipt the authority never took.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { counted, RECEIPTS } from './arabic-count';
import {
  ERECEIPT_ACCEPTED,
  ERECEIPT_NOT_ACCEPTED,
  ERECEIPT_QUEUE_STATES,
  ERECEIPT_RECEIPT_ONLY_STATES,
  ERECEIPT_STATES,
  ereceiptReason,
  ereceiptTone,
  isEreceiptAccepted,
  isEreceiptUnsent,
  needsAttention,
} from './ereceipt-state';

const i18n = readFileSync(fileURLToPath(new URL('./i18n.ts', import.meta.url)), 'utf8');
// The two dictionaries in one file, split where `en:` opens. Both halves are
// checked separately: a key present in `ar` and missing from `en` renders the
// raw key in English, which is the failure this split exists to catch.
const [arHalf = '', enHalf = ''] = i18n.split(/\n {2}en: \{/);
const hasKey = (half: string, key: string) => half.includes(`'${key}':`);

describe('e-receipt state', () => {
  it('labels.every-queue-state-has-text: no row renders a raw key', () => {
    expect(arHalf.length).toBeGreaterThan(0);
    expect(enHalf.length).toBeGreaterThan(0);
    // Only the stored statuses: the table has no row to label for the two
    // receipt-only states, and a key for them would be text nobody can see.
    for (const state of ERECEIPT_QUEUE_STATES) {
      const key = `compliance.st_${state}`;
      expect(hasKey(arHalf, key), 'missing in ar: ' + key).toBe(true);
      expect(hasKey(enHalf, key), 'missing in en: ' + key).toBe(true);
    }
  });

  it('vocabulary.queue-states-plus-receipt-only-states-is-everything', () => {
    expect(ERECEIPT_STATES).toHaveLength(
      ERECEIPT_QUEUE_STATES.length + ERECEIPT_RECEIPT_ONLY_STATES.length,
    );
    const overlap = ERECEIPT_QUEUE_STATES.filter((state) =>
      ERECEIPT_RECEIPT_ONLY_STATES.includes(state),
    );
    expect(overlap).toEqual([]);
  });

  it('accepted.only-validated: a 202 is not a verdict', () => {
    const accepted = ERECEIPT_STATES.filter((state) => isEreceiptAccepted(state));
    expect(accepted).toEqual(['validated']);
    // The state whose label used to read «مقبول» is not one of them.
    expect(isEreceiptAccepted('accepted')).toBe(false);
    expect(isEreceiptAccepted(null)).toBe(false);
    expect(isEreceiptAccepted(undefined)).toBe(false);
  });

  it('unsent.follows-the-paper: silent exactly where the thermal roll is silent', () => {
    // receipt_service._ereceipt_note says nothing for these three.
    expect(isEreceiptUnsent(null)).toBe(false);
    expect(isEreceiptUnsent(undefined)).toBe(false);
    expect(isEreceiptUnsent('accepted')).toBe(false);
    expect(isEreceiptUnsent('validated')).toBe(false);
    // ... and prints a sentence for every other state.
    const speaking = ERECEIPT_STATES.filter((state) => isEreceiptUnsent(state));
    expect(speaking.sort()).toEqual(
      [
        'abandoned',
        'failed',
        'held',
        'invalid',
        'missing',
        'pending',
        'qr_unavailable',
        'rejected',
        'unconfirmed',
      ].sort(),
    );
  });

  it('attention.exactly-the-states-the-queue-cannot-clear', () => {
    const attention = ERECEIPT_STATES.filter((state) => needsAttention(state));
    expect(attention.sort()).toEqual(
      ['abandoned', 'failed', 'invalid', 'rejected', 'unconfirmed'].sort(),
    );
    // Waiting states are not "needs a human": they clear themselves.
    expect(needsAttention('pending')).toBe(false);
    expect(needsAttention('held')).toBe(false);
    expect(needsAttention('accepted')).toBe(false);
    expect(needsAttention('validated')).toBe(false);
    expect(needsAttention(null)).toBe(false);
  });

  it('tones.nothing-unknown-looks-accepted', () => {
    expect(ereceiptTone('validated')).toBe('success');
    expect(ereceiptTone('accepted')).toBe('primary');
    expect(ereceiptTone('pending')).toBe('warning');
    expect(ereceiptTone('failed')).toBe('danger');
    expect(ereceiptTone('invalid')).toBe('danger');
    // A state this build has never heard of must not be dressed as a success.
    expect(ereceiptTone('something_new')).toBe('neutral');
    expect(ereceiptTone(null)).toBe('neutral');
    const successes = ERECEIPT_STATES.filter((state) => ereceiptTone(state) === 'success');
    expect(successes).toEqual(['validated']);
  });

  it('filter.not-accepted-is-the-complement-of-validated', () => {
    expect(ERECEIPT_NOT_ACCEPTED).toBe('not_accepted');
    // The other chip is the one status that means accepted, by value: the server
    // compares against the same string.
    expect(ERECEIPT_ACCEPTED).toBe('validated');
  });

  it('reason.invalid-quotes-the-authority-not-the-last-error', () => {
    expect(
      ereceiptReason({
        status: 'invalid',
        last_error: 'connection reset by peer',
        invalid_reasons: { reasons: ['RIN mismatch', 'total mismatch'] },
      }),
    ).toBe('RIN mismatch · total mismatch');
    // No reasons recorded: the last error is better than a blank cell.
    expect(
      ereceiptReason({ status: 'invalid', last_error: 'connection reset', invalid_reasons: null }),
    ).toBe('connection reset');
    expect(
      ereceiptReason({ status: 'failed', last_error: 'ETA answered 503', invalid_reasons: null }),
    ).toBe('ETA answered 503');
    expect(
      ereceiptReason({ status: 'unconfirmed', last_error: null, invalid_reasons: null }),
    ).toBeNull();
  });

  it('count.four-arabic-bands-for-receipts', () => {
    expect(counted(1, RECEIPTS, 'ar')).toBe('إيصال واحد');
    expect(counted(2, RECEIPTS, 'ar')).toBe('إيصالان');
    expect(counted(2, RECEIPTS, 'ar', 'oblique')).toBe('إيصالين');
    expect(counted(3, RECEIPTS, 'ar')).toBe('3\u00A0إيصالات');
    expect(counted(10, RECEIPTS, 'ar')).toBe('10\u00A0إيصالات');
    expect(counted(11, RECEIPTS, 'ar')).toBe('11\u00A0إيصالاً');
    expect(counted(1, RECEIPTS, 'en')).toBe('1 receipt');
    expect(counted(4, RECEIPTS, 'en')).toBe('4 receipts');
  });
});
