/**
 * Pages whose content is on paper, not on screen.
 *
 * The receipt is `.receipt-print`, which globals.css sets to `display: none` on screen: the block
 * exists to be printed, and on a display it is deliberately not part of the page. Four gates walk
 * the harness's page list and measure what they find on screen - and every one of them found nothing
 * on the receipt and moved on. The font-weight gate is the one that said so out loud ("NOT MEASURED -
 * no text inside <main>"); the bidi, raw-key and rendered-contrast gates walked the same empty page
 * and reported a pass, which is the failure the whole gate programme exists to stop: a page that was
 * never looked at, counted as a page that was fine.
 *
 * So the receipt is measured where the receipt lives: under print media emulation, which is what a
 * printer sees. A page added to this set is a page whose content is not on the display, and it must
 * still be measured, not skipped.
 */
export const PRINT_ONLY = new Set(['receipt', 'rxprint', 'zreport']);

/**
 * Put the browser in the media the page is meant to be read in, before it is loaded.
 * Returns whether print media was applied, for a log line.
 */
export async function emulateForPage(send, page) {
  const print = PRINT_ONLY.has(page);
  await send('Emulation.setEmulatedMedia', { media: print ? 'print' : '' });
  return print;
}
