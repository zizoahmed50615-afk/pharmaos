import { describe, expect, it } from 'vitest';

import { enumLabel, operationCount } from '@/lib/enums';

describe('enumLabel', () => {
  it('gives the Arabic word for every payment method the API sends', () => {
    expect(enumLabel('payment_method', 'cash')).toBe('نقدي');
    expect(enumLabel('payment_method', 'card')).toBe('بطاقة');
    expect(enumLabel('payment_method', 'store_credit')).toBe('رصيد المتجر');
  });

  it('gives a word for an invoice status, not the database value', () => {
    expect(enumLabel('invoice_status', 'completed')).toBe('مكتملة');
  });

  it('keeps a value this build has no word for, rather than rendering nothing', () => {
    expect(enumLabel('payment_method', 'cheque')).toBe('cheque');
  });

  it('renders an em dash for a missing value', () => {
    expect(enumLabel('payment_method', null)).toBe('—');
  });
});

describe('operationCount', () => {
  it('agrees with the number, which is what "3 صفحة" did not', () => {
    expect(operationCount(1)).toBe('1 عملية');
    expect(operationCount(2)).toBe('2 عمليتان');
    expect(operationCount(3)).toBe('3 عمليات');
    expect(operationCount(11)).toBe('11 عملية');
  });
});
