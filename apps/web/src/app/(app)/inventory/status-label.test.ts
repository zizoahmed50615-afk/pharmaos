import { describe, expect, it } from 'vitest';
import { statusLabelFor } from './status-label';

describe('statusLabelFor', () => {
  it('translates the five statuses the API sends', () => {
    for (const s of ['active', 'quarantined', 'recalled', 'expired', 'depleted']) {
      const out = statusLabelFor(s);
      expect(out.startsWith('inventory.status_')).toBe(false);
      expect(out.length).toBeGreaterThan(0);
    }
  });

  it('does not print a dictionary key for a status it has never seen', () => {
    // The defect this file exists for: `t(`inventory.status_${s}`)` returns the key itself when the
    // dictionary has no entry, so the first status the API adds renders as `inventory.status_x`.
    const out = statusLabelFor('in_transit');
    expect(out.includes('inventory.status_')).toBe(false);
    expect(out).toContain('in_transit');
  });
});
