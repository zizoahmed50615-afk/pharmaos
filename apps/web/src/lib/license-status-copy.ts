/**
 * Which sentence a licence state gets, and why it cannot borrow someone else's.
 *
 * A DEVICE IS IN READ-ONLY MODE FOR MORE THAN ONE REASON, and the reasons are
 * different facts: the licence expired, the licence was issued for a different
 * machine and the window to replace it ran out, or the licence record on this
 * device was written by a newer build than this one understands. The old copy
 * said "expired" for all three, so a pharmacy whose machine had been replaced
 * was told its licence had run out — at the counter, on the screen that appears
 * when the till stops working.
 *
 * The reason is derived from facts the status surface already carries
 * (`device_mismatch`, and a `chain_schema:<version>` diagnostic). When nobody
 * passes those facts the answer is the sentence that claims no cause at all,
 * never the expiry one: an unstated reason is not evidence of expiry.
 *
 * Pure on purpose — no imports — so `scripts/check-license-status-copy.mjs` can
 * import it and walk every state without a browser or a build.
 */

export const READ_ONLY_EXPIRED = 'expired';
export const READ_ONLY_DEVICE_MISMATCH = 'device_mismatch';
export const READ_ONLY_CHAIN_SCHEMA = 'chain_schema_unknown';

export type LicenseFacts = {
  /** `device_mismatch` from GET /license/status. */
  device_mismatch?: boolean | null;
  /** `diagnostic` from GET /license/status, e.g. `chain_schema:3`. */
  diagnostic?: string | null;
};

/** Why this device is read-only, or null when the caller did not say. */
export function readOnlyReason(
  status: string | null | undefined,
  facts?: LicenseFacts,
): string | null {
  if (status !== 'read_only') return null;
  if (!facts) return null;
  if (facts.device_mismatch === true) return READ_ONLY_DEVICE_MISMATCH;
  if ((facts.diagnostic ?? '').startsWith('chain_schema:')) return READ_ONLY_CHAIN_SCHEMA;
  return READ_ONLY_EXPIRED;
}

/** The i18n key for a licence state. Every branch names one cause. */
export function licenseStatusKey(
  status: string | null | undefined,
  facts?: LicenseFacts,
): string {
  switch (status) {
    case 'active':
      return 'settings.software_license.st_active';
    case 'grace':
      return 'settings.software_license.st_grace';
    case 'unlicensed':
      return 'settings.software_license.st_unlicensed';
    // THE CORRECTION WINDOW IS SELLING, AND IT MUST SAY SO IN ITS OWN WORDS. It is not `active`
    // (the clock still disagrees with this device's own history) and it is not a refusal: the
    // pharmacy may sell until a date, and the sentence has to name that date or the till goes dark
    // one morning with no warning anyone can point to.
    case 'clock_correction':
      return 'settings.software_license.st_clock_correction';
    case 'read_only': {
      switch (readOnlyReason(status, facts)) {
        case READ_ONLY_EXPIRED:
          return 'settings.software_license.st_read_only_expired';
        case READ_ONLY_DEVICE_MISMATCH:
          return 'settings.software_license.st_read_only_device';
        case READ_ONLY_CHAIN_SCHEMA:
          return 'settings.software_license.st_read_only_unknown_chain';
        default:
          return 'settings.software_license.st_read_only_unspecified';
      }
    }
    case 'tamper':
    case 'clock_error':
      return 'errors.E-LIC-006';
    case 'key_lost':
      return 'errors.E-LIC-008';
    default:
      return 'errors.E-LIC-007';
  }
}
