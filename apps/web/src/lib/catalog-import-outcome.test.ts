/**
 * The answer is read from the field that names it, not inferred from two booleans.
 *
 * Every case here is a report whose `dry_run`/`aborted` DISAGREE with its `outcome`, which
 * is the only way to prove the screen follows the discriminator: with the old inference
 * these tests fail, because the old code would have offered "apply" on an applied import
 * and treated an aborted one as a success.
 */
import { describe, expect, it } from 'vitest';

import type { CatalogImportReport } from './api';
import { canApply, isAborted } from './catalog-import-outcome';

/**
 * A report carrying only the fields these two decisions read.
 *
 * The real type has a dozen counts, and the point of the test is the contradiction between
 * the flags and the named answer - filling the counts would add noise, not proof. The cast
 * is the price of testing the decision rather than the payload.
 */
function report(over: Partial<CatalogImportReport>): CatalogImportReport {
  return {
    branch_id: 'b1',
    outcome: 'preview',
    dry_run: true,
    total: 3,
    batches: 0,
    quantity_total: '0',
    ...over,
  } as CatalogImportReport;
}

describe('the import answer', () => {
  it('an applied import is not applyable, whatever dry_run says', () => {
    // The contradiction: dry_run true (the old "this is a preview" signal) but the server
    // says applied. The discriminator wins.
    expect(canApply(report({ outcome: 'applied', dry_run: true }))).toBe(false);
  });

  it('an aborted execute is aborted, whatever the aborted flag says', () => {
    expect(isAborted(report({ outcome: 'aborted', dry_run: false, aborted: false }))).toBe(true);
  });

  it('a preview is applyable, even if the booleans look like an execute', () => {
    expect(canApply(report({ outcome: 'preview', dry_run: false }))).toBe(true);
    expect(isAborted(report({ outcome: 'preview', dry_run: false }))).toBe(false);
  });
});
