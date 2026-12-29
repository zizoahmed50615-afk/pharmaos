import { describe, expect, it } from 'vitest';

import { applyScan, applyScanForReplacement, type ReceiveFields } from './gs1-replace';

/**
 * The six fields the audit named, asserted one at a time, because a fix that clears five of them
 * is the same defect with a smaller window. The GTIN case is the one a fix is most likely to miss:
 * it only shows when the new label carries no GTIN, so a naive "apply the scan over the form"
 * leaves the previous medicine's GTIN in place and nothing looks wrong.
 */

const previous: ReceiveFields = {
  batchNumber: 'B-AMOX-4417',
  expiry: '2027-03-31',
  quantity: '12',
  purchasePrice: '48.50',
  gtin: '06211001123456',
  serials: ['SN-1', 'SN-2'],
};

describe('a scan for a different medicine', () => {
  it('clears the batch number, expiry, quantity and purchase price of the previous medicine', () => {
    const next = applyScanForReplacement(previous, {
      batch_number: 'B-PARA-9001',
      expiry_date: '2028-01-31',
    });
    expect(next.batchNumber).toBe('B-PARA-9001');
    expect(next.expiry).toBe('2028-01-31');
    expect(next.quantity).toBe('');
    expect(next.purchasePrice).toBe('');
  });

  it('does not inherit the previous GTIN when the new label carries none', () => {
    const next = applyScanForReplacement(previous, {
      batch_number: 'B-PARA-9001',
      expiry_date: '2028-01-31',
    });
    expect(next.gtin).toBeNull();
  });

  it('takes the new GTIN when the new label carries one', () => {
    const next = applyScanForReplacement(previous, {
      batch_number: 'B-PARA-9001',
      expiry_date: '2028-01-31',
      gtin: '06211001999999',
    });
    expect(next.gtin).toBe('06211001999999');
  });

  it('carries no serial numbers from the previous medicine', () => {
    const next = applyScanForReplacement(previous, {
      batch_number: 'B-PARA-9001',
      serial_number: 'SN-9',
    });
    expect(next.serials).toEqual(['SN-9']);
  });

  it('leaves every previous field empty when the new label carries only a medicine', () => {
    const next = applyScanForReplacement(previous, {});
    expect(next).toEqual({
      batchNumber: '',
      expiry: '',
      quantity: '',
      purchasePrice: '',
      gtin: null,
      serials: [],
    });
  });
});

describe('a scan for the same medicine', () => {
  it('fills what the label carries and leaves the operator’s typing alone', () => {
    const next = applyScan(previous, { batch_number: 'B-AMOX-4417', expiry_date: '2027-04-30' });
    expect(next.batchNumber).toBe('B-AMOX-4417');
    expect(next.expiry).toBe('2027-04-30');
    expect(next.quantity).toBe('12');
    expect(next.purchasePrice).toBe('48.50');
    expect(next.gtin).toBe('06211001123456');
  });

  it('adds a serial once and does not duplicate a pack scanned twice', () => {
    const once = applyScan(previous, { serial_number: 'SN-3' });
    expect(once.serials).toEqual(['SN-1', 'SN-2', 'SN-3']);
    const twice = applyScan(once, { serial_number: 'SN-3' });
    expect(twice.serials).toEqual(['SN-1', 'SN-2', 'SN-3']);
  });
});
