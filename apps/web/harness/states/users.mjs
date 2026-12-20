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
/**
 * The failure toast, asserted structurally: it is on screen, it says something longer than a label, and
 * it carries a close control of its own. No product sentence is pinned - the copy may improve tomorrow
 * and this assertion must not go red when it does.
 */
const TOAST_ASSERT = `(() => {
  // THE TOAST STACK IS \`display: contents\`, so the element that carries role=status has a zero box and
  // the rows inside it are the toasts. Asserting on the container finds nothing and reads as "no toast";
  // the first version of this assertion did exactly that and would have declared the state unshootable.
  const status = document.querySelector('[role="status"][aria-live="polite"]');
  const rows = status ? Array.from(status.children).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; }) : [];
  const toast = rows[0] || null;
  const close = toast ? toast.querySelector('button') : null;
  const box = close ? close.getBoundingClientRect() : null;
  const says = toast ? (toast.textContent || '').trim().length > 20 : false;
  // The close control is a target like any other: 44 square, measured here rather than assumed.
  const closeIsFloor = !!box && box.width >= 44 && box.height >= 44;
  return { ok: !!toast && says && !!close && closeIsFloor, toast: !!toast, says, close: !!close, closeBox: box ? Math.round(box.width) + 'x' + Math.round(box.height) : null };
})()`;

export const usersStates = {
  // THE LIST ITSELF. Three states in this pack were undeclared captures and their sidecars carried
  // `assertion: null` - a picture with no claim behind it. This is the claim for the plain list: the
  // rows are there, each carries its role select, the add control is on screen, and the failure card
  // is not. Structural, so a copy change cannot turn it red.
  usersList: {
    page: 'users',
    assert: `(() => {
      const selects = document.querySelectorAll('select').length;
      const add = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim().length > 0 && !b.disabled);
      const failure = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === 'إعادة المحاولة');
      const rows = document.querySelectorAll('[data-user-row], li, article').length;
      return { ok: selects >= 3 && !!add && !failure, selects, add: !!add, failure, rows };
    })()`,
  },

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

  // THE THREE ROW ACTIONS THAT CAN BE DRIVEN BY A CLICK, each failing on its own path.
  //
  // `&fail=` IS AN EXACT PATHNAME MATCH (`entry.tsx`), so a state names the whole path with the fixture's
  // own id in it: '/active' is not a pathname any request carries, so a run that names it intercepts
  // nothing and looks exactly like a run that intercepted and recovered. The id is u2, the row whose
  // actions are enabled - u1 is the signed-in person and its controls are drawn disabled on purpose.
  //
  // The assertion is the toast: it must be on screen, must name the failure, and must carry its own close
  // control. A refusal that arrives as silence is the defect these states exist to catch - the row looks
  // unchanged and the admin cannot tell whether the press happened.
  usersDeactivateRefused: {
    page: 'users',
    clicks: 'text=تعطيل',
    error: '/api/v1/users/u2/active',
    assert: TOAST_ASSERT,
  },

  usersDeleteRefused: {
    page: 'users',
    // The row's «حذف» opens a confirm dialog and the dialog's own «حذف» is the press that sends the
    // request; two steps, in that order, or the second click lands on the list.
    // STEPS ARE SEPARATED BY `;`, not by `|` - a `|` is part of the needle and the run reports the whole
    // string as a control it never found. AND THE SECOND STEP NAMES THE DIALOG, not the word: the row's
    // «حذف» stays in the DOM behind the modal, so `text=حذف` twice clicks the row twice, no request is
    // sent, and the run reports an interception that never fired - which is exactly the trap the render
    // harness now refuses on. `[role="dialog"] button:last-of-type` is the dialog's own confirm.
    clicks: 'text=حذف; css=[role="dialog"] button:last-of-type',
    error: '/api/v1/users/u2',
    assert: TOAST_ASSERT,
  },

  usersResetRefused: {
    page: 'users',
    clicks: 'text=إعادة تعيين كلمة المرور; css=[role="dialog"] button:last-of-type',
    error: '/api/v1/users/u2/reset-password',
    assert: TOAST_ASSERT,
  },

  // NOT DECLARED: the refused role change. The role is a `select`, and its onChange opens the confirm
  // dialog; a click step cannot open a native select, so this state needs a `change` step in the harness
  // before it can be shot. Naming it here rather than leaving the gap silent.
};
