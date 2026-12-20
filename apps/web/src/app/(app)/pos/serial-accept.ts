// A PACK SERIAL BELONGS TO ONE DRUG, AND THE SCREEN MUST KNOW WHICH.
//
// captureSerial accepted any code that parsed to a serial number and attached it to whatever line
// the cashier was on. A serial from a different box therefore ended up on this line and, through
// it, on the patient's record - a track-and-trace entry for a pack that was never dispensed. The
// GS1 answer already names the drug it belongs to; the check is to compare, and to refuse with the
// other drug's name rather than with "GTIN mismatch".
export type SerialVerdict =
  | { ok: true }
  | { ok: false; reason: 'no_serial' }
  | { ok: false; reason: 'other_drug'; otherName: string }
  | { ok: false; reason: 'gtin_mismatch'; otherName: string }
  | { ok: false; reason: 'no_gtin' };

export function checkSerial(input: {
  lineMedicationId: string;
  /** The catalogue's GTIN for the line's drug, when it has one. */
  lineGtin?: string | null;
  parsed: {
    gtin: string | null;
    serial: string | null;
    medication: { id: string; name: string } | null;
  };
}): SerialVerdict {
  const { parsed } = input;
  if (!parsed.serial) return { ok: false, reason: 'no_serial' };
  // THE STRONGEST FACT FIRST: the parse says which drug the pack is. A serial from another drug is
  // refused whatever its GTIN says.
  if (parsed.medication && parsed.medication.id !== input.lineMedicationId) {
    return { ok: false, reason: 'other_drug', otherName: parsed.medication.name };
  }
  if (input.lineGtin && parsed.gtin && input.lineGtin !== parsed.gtin) {
    return {
      ok: false,
      reason: 'gtin_mismatch',
      otherName: parsed.medication?.name ?? '',
    };
  }
  // A LINE WHOSE DRUG HAS NO GTIN CANNOT VALIDATE A SERIAL AT ALL. Accepting it anyway is the same
  // choice as offering name-matched substitutes: when the data that makes the check possible is
  // missing, refuse rather than guess.
  if (!input.lineGtin && !parsed.medication) return { ok: false, reason: 'no_gtin' };
  return { ok: true };
}
