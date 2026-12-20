// THE HARNESS SAYS WHEN A CLICK OR A TYPE MISSED. THIS IS WHAT READS IT.
//
// entry.tsx sets `data-open-missing` on the body when a `click=` or `type=` selector finds nothing, so a run
// cannot shoot a frame that looks like the state and is not. Until this file existed nothing in the repo read
// it: the harness wrote it twice and no gate or state ever asked. Five gates click or type, and every one of
// them would have reported green on the default state after a rename, because the only signal that the state
// never opened was sitting on the body unread.
//
// Same shape as the fault that started this audit - a signal produced and never consumed - which is why the
// reader lives in one place and the gates call it rather than each rolling their own.
export const OPEN_MISSING_EXPRESSION = 'document.body.getAttribute("data-open-missing")';

/** The selector the harness could not find during this run, or null when everything it was asked to open opened. */
export async function openedMissing(send) {
  const result = await send('Runtime.evaluate', {
    expression: OPEN_MISSING_EXPRESSION,
    returnByValue: true,
  });
  const value = result?.result?.value;
  return typeof value === 'string' && value.length ? value : null;
}

/** The sentence a gate prints when its click missed: which selector, and what it measured instead. */
export function missedMessage(where, selector) {
  return `${where}: the click or type on ${selector} found nothing in the page, so this row measured the DEFAULT state and not the state it names`;
}
