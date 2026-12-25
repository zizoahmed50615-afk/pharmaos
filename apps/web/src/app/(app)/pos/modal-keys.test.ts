import { describe, expect, it } from 'vitest';
import { modalOwnsScreen, type PosModalState } from './modal-keys';

const none: PosModalState = {
  payOpen: false,
  oversell: false,
  cancelSaleOpen: false,
  ddiModalOpen: false,
  rxPickerOpen: false,
  invoicesOpen: false,
  parkOpen: false,
  parkedOpen: false,
  alternativesOpen: false,
  belowCost: false,
  customerOpen: false,
};

describe('modalOwnsScreen', () => {
  it('lets the keys through when nothing is open', () => {
    expect(modalOwnsScreen(none)).toBe(false);
  });

  // THE TWO THAT WERE MISSING FROM THE KEY GUARD AND PRESENT IN THE OTHER LIST.
  it('owns the screen behind the cancel-sale confirmation', () => {
    expect(modalOwnsScreen({ ...none, cancelSaleOpen: true })).toBe(true);
  });

  it('owns the screen behind the invoices dialog', () => {
    expect(modalOwnsScreen({ ...none, invoicesOpen: true })).toBe(true);
  });

  // THE TWO THAT WERE IN THE KEY GUARD AND MISSING FROM THE OTHER LIST.
  it('owns the screen behind the park dialog', () => {
    expect(modalOwnsScreen({ ...none, parkOpen: true })).toBe(true);
  });

  it('owns the screen behind the parked-sales list', () => {
    expect(modalOwnsScreen({ ...none, parkedOpen: true })).toBe(true);
  });

  it('owns the screen for every dialog the two old lists named between them', () => {
    for (const key of Object.keys(none) as (keyof PosModalState)[]) {
      expect(modalOwnsScreen({ ...none, [key]: true })).toBe(true);
    }
  });
});

// THE SHEET THAT WAS NEVER A MODAL. It had a scrim, a Tab trap and an exit labelled «رجوع (Esc)»,
// with no Escape handler and no entry here - so the F-keys acted on the cart underneath it.
describe('the substitutes sheet', () => {
  it('owns the screen while it is open', () => {
    expect(modalOwnsScreen({ ...none, alternativesOpen: true })).toBe(true);
  });
});
