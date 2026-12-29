import { describe, expect, it } from 'vitest';
import { checkSerial } from './serial-accept';

const line = { lineMedicationId: 'm1', lineGtin: '6221000123456' };

describe('checkSerial', () => {
  it('accepts a serial that belongs to the line drug', () => {
    expect(
      checkSerial({
        ...line,
        parsed: {
          gtin: '6221000123456',
          serial: 'SN-1',
          medication: { id: 'm1', name: 'أموكسيسيلين' },
        },
      }),
    ).toEqual({ ok: true });
  });

  it('refuses a serial from another drug and names that drug', () => {
    const v = checkSerial({
      ...line,
      parsed: {
        gtin: '6221000999999',
        serial: 'SN-2',
        medication: { id: 'm9', name: 'باراسيتامول' },
      },
    });
    expect(v).toEqual({ ok: false, reason: 'other_drug', otherName: 'باراسيتامول' });
  });

  it('refuses a GTIN that differs from the line drug when the parse names no drug', () => {
    const v = checkSerial({
      ...line,
      parsed: { gtin: '6221000999999', serial: 'SN-3', medication: null },
    });
    expect(v.ok).toBe(false);
    expect(v.ok === false && v.reason).toBe('gtin_mismatch');
  });

  it('refuses every serial when the line drug has no GTIN and the parse names no drug', () => {
    const v = checkSerial({
      lineMedicationId: 'm1',
      lineGtin: null,
      parsed: { gtin: '6221000123456', serial: 'SN-4', medication: null },
    });
    expect(v).toEqual({ ok: false, reason: 'no_gtin' });
  });

  it('refuses a code with no serial number', () => {
    const v = checkSerial({
      ...line,
      parsed: { gtin: '6221000123456', serial: null, medication: null },
    });
    expect(v).toEqual({ ok: false, reason: 'no_serial' });
  });
});
