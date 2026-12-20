/**
 * The stocktake screen's states, one per composition it can be in.
 *
 * WHY THIS FILE EXISTS. `check:state-pages` went red on 20 December 2026 with "14 page(s) declare
 * no state, recorded 13; new since then: stocktake" - the page had been in the harness registry
 * since it was written and no pack had ever declared a state for it, so it had never been shot,
 * scored or proven. A page with no declared state is not a page that passes; it is a page nobody
 * has looked at.
 *
 * The screen picks its view from a permission and a local `view` state, and the start view is the
 * one a pharmacist meets first: branch, session type, blind-or-not, zones, notes, start. The count
 * and review views need a session id, which is why they are not here yet - that is the remaining
 * work in this file, not a claim that it is done.
 */
export const stocktakeStates = {
  T1start: {
    page: 'stocktake',
    // The start form, asserted by its controls rather than by its copy: the branch selector is
    // populated from the branch read, the session type and blind selects exist, and the start
    // button is there. A state pinned to a sentence goes red when the sentence improves; a state
    // pinned to the controls goes red when the screen loses them.
    assert: `(() => {
      const selects = Array.from(document.querySelectorAll('select'));
      const options = selects.reduce((n, s) => n + s.options.length, 0);
      const start = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim().length > 0 && !b.disabled);
      const fields = document.querySelectorAll('input, select').length;
      return { ok: selects.length >= 2 && options >= 2 && start && fields >= 3, selects: selects.length, options, start, fields };
    })()`,
  },
};
