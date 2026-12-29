import { describe, expect, it } from 'vitest';

import { suggestedOrder } from './stock-suggestion';

// The same fixture the API test uses: trigger 100, 61 on hand -> 39. If the SQL and this function
// ever disagree, one of the two tests fails.
describe('suggested order quantity', () => {
  it('is the trigger minus what is on hand', () => {
    expect(suggestedOrder(100, 61)).toBe(39);
  });

  it('never suggests less than one unit', () => {
    expect(suggestedOrder(100, 100)).toBe(1);
    expect(suggestedOrder(100, 140)).toBe(1);
  });

  it('suggests nothing when there is no trigger at all', () => {
    expect(suggestedOrder(0, 5)).toBe(0);
  });
});
