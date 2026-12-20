/**
 * The panel's two "no dataset" states must not read the same.
 *
 * `dataset_not_bundled` is how this build is provisioned - no dataset may be
 * redistributed in it - and `dataset_unavailable` is a configured path that
 * holds nothing, which someone can fix. Sending a pharmacist to support for
 * the first one is the defect this file exists to prevent.
 */
import { describe, expect, it } from 'vitest';

import { ddiStatusClaim } from './ddi-claim';

describe('ddiStatusClaim: the empty states', () => {
  it('says this build ships no dataset rather than "unavailable"', () => {
    expect(ddiStatusClaim('dataset_not_bundled', false)).toEqual({
      tone: 'warning',
      key: 'pos.ddi_dataset_not_bundled',
    });
  });

  it('keeps the broken-path state separate and still a warning', () => {
    expect(ddiStatusClaim('dataset_unavailable', false)).toEqual({
      tone: 'warning',
      key: 'pos.ddi_dataset_unavailable',
    });
  });

  it('never renders either empty state as a clean result', () => {
    for (const status of ['dataset_not_bundled', 'dataset_unavailable']) {
      expect(ddiStatusClaim(status, true).tone).not.toBe('success');
    }
  });
});
