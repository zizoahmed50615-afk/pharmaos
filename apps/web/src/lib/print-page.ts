/**
 * Print one document on paper the size of that document.
 *
 * The page box cannot live in the stylesheet. `@page` is document-global: declaring the
 * receipt's roll there narrowed every other print job in the app to 80mm, including the
 * settings recovery key sheet, which shares the `.receipt-print` class and is a sheet a
 * person prints and keeps. Named pages do not rescue it - measured in this Chrome,
 * `@page receipt-roll { size: 80mm 297mm }` with `.receipt-sheet { page: receipt-roll }`
 * still printed Letter, two pages.
 *
 * So the page box is declared for the length of one print job, sized to the document:
 * measure the printable block, inject `@page { size: 80mm <height>mm }`, print, remove.
 * Measured before this existed: a 127mm receipt on a 297mm page left 175mm of blank roll
 * below it on every browser print, and with no `@page` at all the job came out on Letter
 * as two pages, the second one blank.
 */

const PX_PER_MM = 96 / 25.4;

/**
 * The height the document will have on paper.
 *
 * Measured on a CLONE, because the printable block is `display: none` on screen
 * (`.receipt-print`, globals.css) and a hidden box measures 0. The clone is laid out at the
 * paper's width with the print rules' own geometry - display:block, static, full width - in
 * an off-screen probe, so what is measured is the document's height at 80mm rather than its
 * height as a child of the screen it was rendered on.
 */
function heightOnPaperMm(el: HTMLElement, widthMm: number): number {
  const probe = document.createElement('div');
  probe.setAttribute('aria-hidden', 'true');
  probe.style.cssText = [
    'position:absolute',
    'top:0',
    'inset-inline-start:-10000px',
    `width:${widthMm}mm`,
    'visibility:hidden',
    'pointer-events:none',
  ].join(';');
  const clone = el.cloneNode(true) as HTMLElement;
  clone.style.display = 'block';
  clone.style.position = 'static';
  clone.style.width = '100%';
  clone.style.maxWidth = 'none';
  clone.style.margin = '0';
  probe.appendChild(clone);
  document.body.appendChild(probe);
  const px = clone.getBoundingClientRect().height;
  probe.remove();
  return px / PX_PER_MM;
}

/**
 * Print the document at `selector` on a page exactly as long as it is.
 *
 * `tailMm` is the paper left under the last line so a rounding error cannot push a blank
 * second page out of the printer, and `widthMm` is the roll: 80mm, or 58mm for the narrow
 * one. Call it in place of `window.print()` for roll documents only - a document printed on
 * a sheet keeps its own page box and must not be narrowed to the till's paper.
 */
export function printPageBox(selector: string, widthMm = 80, tailMm = 4): void {
  const el = document.querySelector<HTMLElement>(selector);
  if (!el) {
    window.print();
    return;
  }
  const heightMm = Math.ceil(heightOnPaperMm(el, widthMm)) + tailMm;
  const style = document.createElement('style');
  style.dataset.printPageBox = '';
  style.textContent = `@page { size: ${widthMm}mm ${heightMm}mm; margin: 0; }`;
  document.head.appendChild(style);
  // The rule must outlive the print dialog, so it is removed when the job ends rather than
  // when print() returns; the timer covers a dialog dismissed with no afterprint.
  const drop = () => {
    style.remove();
    window.removeEventListener('afterprint', drop);
  };
  window.addEventListener('afterprint', drop);
  window.setTimeout(drop, 120_000);
  window.print();
}
