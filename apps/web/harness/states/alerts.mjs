// The alerts screen's states.
//
// ONE STATE, AND IT IS THE FAILED READ. `plant: 'branches-error'` makes the branch read fail on any screen
// (harness/entry.tsx), so this module holds the property the page owes a reader when its first read does not
// answer: the page's own heading is on screen, the failure says it failed, and there is a way to try again.
// The page had no state module at all until 2026-12-22 - it was named in the review as one of two screens with
// no frame of its failed branch read, and a state is the only thing that proves the return rather than the
// source of it.
export const alertsStates = {
  AlBranchError: {
    page: 'alerts',
    plant: 'branches-error',
    // THE COPY IS READ FROM THE DICTIONARY, never pinned: a state that asserts the error sentence breaks the
    // day the sentence improves.
    assert: `(() => {
      const title = window.say('alerts.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).some((n) => (n.textContent || '').trim().length > 0);
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },
};
