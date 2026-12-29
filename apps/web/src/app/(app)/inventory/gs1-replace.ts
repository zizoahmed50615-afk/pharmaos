/**
 * WHAT A SCAN DOES TO THE RECEIVE FORM, as a pure function so it can be tested without a browser.
 *
 * The form is filled from three places - a GS1 scan, the operator's keyboard, and a medicine chosen
 * by hand - and one of them replaces the medicine the rest of the form belongs to. When that
 * happens the old medicine's facts must not survive the replacement: a batch number from the pack
 * in the previous box, an expiry from it, a quantity and a cost typed for it, a GTIN the new label
 * did not carry, and the serial numbers of the packs already scanned for it.
 *
 * A receipt recorded against the previous medicine's batch and expiry is a stock movement on the
 * wrong lot, which is the kind of error nobody sees until a recall or a stocktake.
 */

export interface ReceiveFields {
  batchNumber: string;
  expiry: string;
  quantity: string;
  purchasePrice: string;
  gtin: string | null;
  serials: string[];
}

export interface ScannedFields {
  batch_number?: string | null;
  expiry_date?: string | null;
  gtin?: string | null;
  serial_number?: string | null;
}

/** The fields a scan supplies, merged into what the form already holds. */
export function applyScan(prev: ReceiveFields, data: ScannedFields): ReceiveFields {
  const next: ReceiveFields = { ...prev };
  if (data.batch_number) next.batchNumber = data.batch_number;
  if (data.expiry_date) next.expiry = data.expiry_date;
  if (data.gtin) next.gtin = data.gtin;
  if (data.serial_number) {
    const s = data.serial_number;
    next.serials = prev.serials.includes(s) ? prev.serials : [...prev.serials, s];
  }
  return next;
}

/**
 * The same scan, for a pack that belongs to a DIFFERENT medicine than the form is filled for.
 *
 * Every field the previous medicine owned is cleared first, then the scan is applied - so a value
 * the new label does not carry is empty rather than inherited. Clearing then applying, rather than
 * applying and then clearing what looks stale, is what makes the GTIN case right: a new pack with
 * no GTIN leaves the field empty, and there is no way to tell "the scan had none" from "the scan
 * was never applied" after the fact.
 */
export function applyScanForReplacement(prev: ReceiveFields, data: ScannedFields): ReceiveFields {
  const cleared: ReceiveFields = {
    batchNumber: '',
    expiry: '',
    quantity: '',
    purchasePrice: '',
    gtin: null,
    // A serial number identifies one pack, and every pack in the list was scanned for the previous
    // medicine. Carrying one forward would attach the wrong serial to this receipt.
    serials: [],
  };
  return applyScan(cleared, data);
}
