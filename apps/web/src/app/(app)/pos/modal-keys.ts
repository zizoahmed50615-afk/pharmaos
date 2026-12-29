// WHICH DIALOGS OWN THE KEYBOARD, IN ONE PLACE.
//
// There were two lists. `modalOwnsScreen` hid and disabled the bar's controls behind
// payOpen, oversell, cancelSaleOpen, ddiModalOpen, rxPickerFor and invoicesOpen; the keydown
// handler returned early on payOpen, ddiModalOpen, rxPickerFor, parkOpen, parkedOpen and
// oversell. So F-keys stayed live behind the cancel-sale confirmation and the invoices dialog -
// a shortcut that empties the cart behind a dialog asking whether to empty the cart - and the
// bar stayed live behind the parked-sales dialogs. One predicate, used by both.
export type PosModalState = {
  payOpen: boolean;
  oversell: boolean;
  cancelSaleOpen: boolean;
  ddiModalOpen: boolean;
  rxPickerOpen: boolean;
  invoicesOpen: boolean;
  parkOpen: boolean;
  parkedOpen: boolean;
  /**
   * THE SUBSTITUTES SHEET, which was not a Modal and therefore never named here.
   *
   * It draws its own scrim, traps Tab inside itself, and has no Escape handler at all - while its
   * own exit button is labelled «رجوع (Esc)». So Escape did nothing on the one overlay drawn over
   * the cart, and F8, Delete, F4 and F9 acted on the sale underneath it: a shortcut that deletes a
   * line, or takes payment, behind a sheet the cashier is still deciding in. It is in the predicate
   * now, and the sheet listens for Escape itself (the key handler is not the only way in).
   */
  alternativesOpen: boolean;
  /**
   * THE BELOW-COST PROMPT (E-POS-002 / E-POS-003). A decision the cashier has to make about a line
   * already in the cart, so the keys that edit the cart behind it are exactly the ones that must
   * not fire while it is up.
   */
  belowCost: boolean;
  /**
   * THE CUSTOMER DRAWER. It covers the sale while the cashier picks who is buying, so F4 (pay),
   * F8 (substitutes) and Delete must be dead behind it - the same rule as every other overlay,
   * and the reason this key exists here rather than as a local flag in the page: a surface the
   * predicate cannot see is a surface whose shortcuts stay live behind it.
   */
  customerOpen: boolean;
};

/** True when a dialog owns the screen: the bar is not drawn and the keys do nothing. */
export function modalOwnsScreen(s: PosModalState): boolean {
  return (
    s.payOpen ||
    s.oversell ||
    s.cancelSaleOpen ||
    s.ddiModalOpen ||
    s.rxPickerOpen ||
    s.invoicesOpen ||
    s.parkOpen ||
    s.parkedOpen ||
    s.alternativesOpen ||
    s.belowCost ||
    s.customerOpen
  );
}
