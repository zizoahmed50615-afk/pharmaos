import { describe, expect, it } from 'vitest';

import { basketIdentityBasis, identityBasisClaim, type IdentityBasis } from './ddi-claim';

describe('basketIdentityBasis: a basket reports its weakest link', () => {
  it('ddi.basket-basis.all-reviewed-is-reviewed', () => {
    expect(basketIdentityBasis(['reviewed', 'reviewed', 'reviewed'])).toBe('reviewed');
  });

  it('ddi.basket-basis.one-machine-match-makes-the-basket-machine', () => {
    // Nineteen signed-off lines do not launder one auto-matched one.
    const bases: IdentityBasis[] = [
      ...Array.from({ length: 19 }, () => 'reviewed' as const),
      'machine',
    ];
    expect(basketIdentityBasis(bases)).toBe('machine');
  });

  it('ddi.basket-basis.one-unmapped-medicine-makes-the-basket-not-checkable', () => {
    expect(basketIdentityBasis(['reviewed', 'machine', 'missing'])).toBe('missing');
  });

  it('ddi.basket-basis.an-empty-basket-has-no-basis', () => {
    expect(basketIdentityBasis([])).toBeNull();
  });

  it('ddi.basket-basis.order-does-not-matter', () => {
    expect(basketIdentityBasis(['missing', 'reviewed'])).toBe('missing');
    expect(basketIdentityBasis(['reviewed', 'missing'])).toBe('missing');
  });
});

describe('identityBasisClaim: the panel never turns "not checked" into a result', () => {
  it('ddi.identity-claim.missing-is-never-a-success-tone', () => {
    // "We could not check this" and "we checked and it is clear" are different
    // facts; only a pharmacist's own match may read as settled.
    const claim = identityBasisClaim('missing');
    expect(claim.key).toBe('pos.ddi_identity_missing');
    expect(claim.tone).toBe('warning');
  });

  it('ddi.identity-claim.machine-match-is-labelled', () => {
    expect(identityBasisClaim('machine')).toEqual({
      tone: 'warning',
      key: 'pos.ddi_identity_machine',
    });
  });

  it('ddi.identity-claim.reviewed-is-neutral-not-a-celebration', () => {
    expect(identityBasisClaim('reviewed')).toEqual({
      tone: 'neutral',
      key: 'pos.ddi_identity_reviewed',
    });
  });
});
