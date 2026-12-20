/**
 * The users screen's states.
 *
 * WHY THIS FILE DID NOT EXIST UNTIL NOW, AND WHY THAT MATTERS. `grep -rn "page: 'users'" harness/states/`
 * returned nothing: the screen that decides who exists and what they may do had no declared state, so no
 * run could shoot it in any composition but the happy one, and its four row-action failure states have
 * never had a frame - not because nobody got to them, but because a screen with no declared state cannot
 * be shot at all. That is a structural gap, not a backlog item, and it reproduces for every screen nobody
 * registered.
 *
 * `harness/states.mjs` is the shared registry and stays single-writer, so this file is written here and
 * the one import line is added there.
 *
 * NOT DECLARED YET, ON PURPOSE: the four row-action failures (a refused disable, a refused delete, a
 * failed password reset, a failed role change). They need `HARNESS_CLICK` plus a forced failure on the
 * mutation's own path, and a capture of that today shows the list unchanged with no toast - either the
 * toast is gone before the settle or the fail path does not match a mutation the way it matches a list
 * read. Declaring them before that question is answered would produce four frames with no evidence in
 * them, which is the one thing this lane does not ship.
 */
export const usersStates = {
  // THE READ FAILS. A whole-list failure must not read as "there are no users": an admin who sees an empty
  // screen concludes the pharmacy has no staff, and the support call is about the wrong thing. The
  // assertion asks for the sentence that names the failure AND a retry that is a real, enabled, on-screen
  // button - the difference between a screen that explains itself and a screen that ends in an apology.
  usersFailed: {
    page: 'users',
    error: '/api/v1/users',
    assert: `(() => {
      const text = document.body.innerText;
      const buttons = Array.from(document.querySelectorAll('button'));
      const retry = buttons.find((b) => (b.textContent || '').replace(/\\s+/g, ' ').trim() === 'إعادة المحاولة');
      const box = retry ? retry.getBoundingClientRect() : null;
      const retryIsReal = !!retry && !retry.disabled && retry.getAttribute('aria-disabled') !== 'true' && !!box && box.width > 0 && box.height > 0;
      // STRUCTURE, NOT COPY: a row carries a role select, so zero selects means no row was rendered and
      // the failure card is not standing in front of a list that quietly arrived.
      const rows = document.querySelectorAll('select').length;
      const says = (retry && retry.parentElement ? retry.parentElement.textContent || '' : '').trim().length > 20;
      return { ok: !!retryIsReal && rows === 0 && says, retry: !!retry, retryIsReal, rows, says };
    })()`,
  },
};
