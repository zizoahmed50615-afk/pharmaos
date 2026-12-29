/**
 * One place decides how the interface talks about the DDI review state.
 *
 * Why this file exists: the release that ships today is `CLINICALLY_APPROVED`
 * and `machine_extracted` at the same time. A machine-extracted release may
 * still produce alerts, but the screen must not present it as a human review.
 * Keeping that decision in one pure function means the rule is testable and
 * cannot drift between the POS panel and the medication editor.
 *
 * Rule: a claim of review ("مُراجَع" / "معتمد") is only rendered when the API
 * says `review_verified` (review_basis === 'human_attested'). Everything else
 * renders as what it is, with a warning tone, never a success tone.
 */

export type ReviewBasis = 'human_attested' | 'machine_extracted' | 'unknown';

export type ClaimTone = 'success' | 'warning' | 'neutral';

export interface DdiClaim {
  tone: ClaimTone;
  key: string;
}

/**
 * The same claim, short enough to sit in one line beside the control that made it.
 *
 * The full sentence lives in the result card. The row is 342px wide at 390 with a button in it,
 * and a label that cannot fit its control is a control of the wrong shape - so the row carries
 * the shortest true form of the claim, never a truncated one. Truncating «حزمة بيانات التداخلات
 * غير متاحة» to «حزمة بيانات...» would say nothing at all.
 */
export function ddiStatusShortKey(status: string, reviewVerified: boolean): string {
  switch (status) {
    case 'dataset_unavailable':
      return 'pos.ddi_short_unavailable';
    case 'dataset_unattested':
      return 'pos.ddi_short_unattested';
    case 'review_required':
      return 'pos.ddi_short_review';
    case 'interaction_warning':
      return 'pos.ddi_short_alert';
    case 'completed_no_approved_interactions':
      return reviewVerified ? 'pos.ddi_short_clear' : 'pos.ddi_short_clear_unverified';
    default:
      return 'pos.ddi_short_incomplete';
  }
}

/**
 * Status badge for the POS interaction panel.
 *
 * `reviewVerified` comes from the server (`review_verified`), never from the
 * client's own guess about the dataset.
 */
export function ddiStatusClaim(status: string, reviewVerified: boolean): DdiClaim {
  switch (status) {
    case 'dataset_not_bundled':
      // How this build is provisioned, not a fault: the panel must not send a
      // pharmacist to support for a dataset that no build of this product carries.
      return { tone: 'warning', key: 'pos.ddi_dataset_not_bundled' };
    case 'dataset_unavailable':
      // A configured path that does not hold a dataset: this one is a fault.
      return { tone: 'warning', key: 'pos.ddi_dataset_unavailable' };
    case 'dataset_unattested':
      // Distinct from completed_no_approved_interactions on purpose: "nothing
      // was checked" and "checked and nothing found" are different claims, and
      // only the second one is a result. Warning tone, never success.
      return { tone: 'warning', key: 'pos.ddi_dataset_unattested' };
    case 'check_failed_or_incomplete':
      return { tone: 'warning', key: 'pos.ddi_incomplete' };
    case 'review_required':
      return { tone: 'warning', key: 'pos.ddi_review_required' };
    case 'interaction_warning':
      return { tone: 'warning', key: 'pos.ddi_test_warning' };
    case 'completed_no_approved_interactions':
      // The only case that used to render green. Green means "we checked the
      // whole basket and found nothing", which is only honest when a human
      // stands behind the pairs in the release.
      return reviewVerified
        ? { tone: 'success', key: 'pos.ddi_no_approved' }
        : { tone: 'warning', key: 'pos.ddi_no_approved_unverified' };
    default:
      return { tone: 'neutral', key: 'pos.ddi_unknown' };
  }
}

/** Label for the alert counter: "approved" is a claim, so it needs the same gate. */
export function ddiAlertsLabelKey(reviewVerified: boolean): string {
  return reviewVerified ? 'pos.ddi_alerts' : 'pos.ddi_alerts_unverified';
}

/** One line stating how the release was reviewed, shown next to the status. */
export function ddiReviewBasisKey(basis: ReviewBasis | null | undefined): string {
  switch (basis) {
    case 'human_attested':
      return 'pos.ddi_review_basis_human';
    case 'machine_extracted':
      return 'pos.ddi_review_basis_machine';
    default:
      return 'pos.ddi_review_basis_unknown';
  }
}

/**
 * How one medicine's identity was established, for the panel that decides
 * whether to dispense.
 *
 * 'reviewed' - a pharmacist picked these ingredients.
 * 'machine'  - the catalogue's own extraction matched them, with a confidence.
 * 'missing'  - there is no mapping, so this medicine cannot be checked at all.
 */
export type IdentityBasis = 'reviewed' | 'machine' | 'missing';

const IDENTITY_RANK: Record<IdentityBasis, number> = {
  reviewed: 0,
  machine: 1,
  missing: 2,
};

/**
 * The basis for a whole basket is its weakest link.
 *
 * A basket is what gets dispensed, so its headline is the least certain thing
 * in it: one machine-matched medicine makes the basket machine-matched even
 * beside nineteen signed-off ones, and one medicine with no mapping makes the
 * basket not-checkable. Averaging, or letting the majority speak, would let a
 * single reviewed line launder nineteen auto-matched ones.
 *
 * null when there is nothing to say - an empty basket has no basis.
 */
export function basketIdentityBasis(bases: ReadonlyArray<IdentityBasis>): IdentityBasis | null {
  if (bases.length === 0) return null;
  return bases.reduce<IdentityBasis>(
    (worst, basis) => (IDENTITY_RANK[basis] > IDENTITY_RANK[worst] ? basis : worst),
    'reviewed',
  );
}

/**
 * Medication editor badge: the mapping list is only "reviewed" when every row
 * is a human act. One machine-matched row makes the whole list unverified,
 * because the badge describes the list a pharmacist is looking at.
 */
export function ingredientReviewClaim(
  rows: ReadonlyArray<{ review_verified?: boolean }>,
): DdiClaim | null {
  if (rows.length === 0) return null;
  const allVerified = rows.every((row) => row.review_verified === true);
  return allVerified
    ? { tone: 'success', key: 'catalog.ddi_ingredients_reviewed' }
    : { tone: 'warning', key: 'catalog.ddi_ingredients_unverified' };
}

/**
 * The line the panel shows about the identity behind the check.
 *
 * Warning tone for anything but a pharmacist's own review, and the missing case
 * is its own sentence rather than a quiet "no interactions": a medicine the
 * system could not check must never read as one it checked and found clear.
 */
export function identityBasisClaim(basis: IdentityBasis | null | undefined): DdiClaim {
  switch (basis) {
    case 'reviewed':
      return { tone: 'neutral', key: 'pos.ddi_identity_reviewed' };
    case 'machine':
      return { tone: 'warning', key: 'pos.ddi_identity_machine' };
    case 'missing':
      return { tone: 'warning', key: 'pos.ddi_identity_missing' };
    default:
      return { tone: 'neutral', key: 'pos.ddi_identity_missing' };
  }
}
