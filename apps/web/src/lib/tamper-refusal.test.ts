import { describe, expect, it } from 'vitest';

import { readTamperRefusal } from './api';

/**
 * The API's cause names are what arrive (licensing/recovery.py): `chain`, `store_ahead_of_chain`,
 * `store_corrupt`, `key_unavailable`, `chain_unreadable`. The screen switches on its own vocabulary.
 * When the two disagreed, a damaged chain rendered the store acceptance panel and asked a person to
 * type the store's head into a form the server would refuse. These tests pin the translation.
 */
describe('readTamperRefusal', () => {
  it("maps the API's chain cause to the chain panel", () => {
    const r = readTamperRefusal({
      cause: 'chain',
      can_accept: true,
      first_bad_seq: 7,
      failure: 'hash_mismatch',
      head_seq: 9,
    });
    expect(r.cause).toBe('chain_damaged');
    expect(r.can_accept).toBe(true);
    expect(r.first_bad_seq).toBe(7);
  });

  it("maps the API's wiped-mirror cause to its own arm, not to unknown", () => {
    // store_wiped reaches the screen from _cause_snapshot (the state a flagged device LOADS with),
    // not from a refusal, and it was computed and dropped there until 2026-12-26. 'unknown' is the
    // default that swallows exactly this class of mismatch, so it is the assertion.
    const r = readTamperRefusal({ cause: 'store_wiped', stores: ['registry'], can_accept: false });
    expect(r.cause).toBe('store_missing');
    expect(r.stores).toEqual(['registry']);
    expect(r.can_accept).toBe(false);
  });

  it("maps the API's store-ahead cause to the store panel, with its numbers", () => {
    const r = readTamperRefusal({
      cause: 'store_ahead_of_chain',
      stores: ['statefile'],
      claimed_head_seq: 12,
      db_head_seq: 9,
    });
    expect(r.cause).toBe('store_ahead');
    expect(r.stores).toEqual(['statefile']);
    expect(r.claimed_head_seq).toBe(12);
    expect(r.db_head_seq).toBe(9);
  });

  it('keeps the corrupt store cause and the stores that failed', () => {
    const r = readTamperRefusal({ cause: 'store_corrupt', stores: ['registry', 'statefile'] });
    expect(r.cause).toBe('store_corrupt');
    expect(r.stores).toEqual(['registry', 'statefile']);
    expect(r.can_accept).toBe(false);
  });

  it('still accepts the screen-side spellings', () => {
    expect(readTamperRefusal({ cause: 'chain_damaged' }).cause).toBe('chain_damaged');
    expect(readTamperRefusal({ cause: 'store_ahead' }).cause).toBe('store_ahead');
  });

  it('maps the two causes check:cause-arms found with no arm', () => {
    // Both were falling through to 'unknown', so a device that could not reach its clock key, or whose
    // history could not be read, was told nothing - including the one thing that is true of both.
    expect(readTamperRefusal({ cause: 'key_unavailable' }).cause).toBe('key_unavailable');
    expect(readTamperRefusal({ cause: 'chain_unreadable' }).cause).toBe('chain_unreadable');
  });

  it('treats a cause it does not know as unknown rather than guessing one', () => {
    expect(readTamperRefusal({ cause: 'something_the_api_adds_later' }).cause).toBe('unknown');
    expect(readTamperRefusal(null).cause).toBe('unknown');
  });
});
