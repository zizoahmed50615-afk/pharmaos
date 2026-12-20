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
    s.parkedOpen
  );
}
