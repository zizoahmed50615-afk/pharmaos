// The receivables screen's states.
//
// ONE STATE, AND IT IS THE FAILED READ - the same property as the alerts module, on the screen that reads the
// branch list before it can read a single debtor. A pharmacy that cannot read its branches must still be able
// to tell which screen it is looking at, and BranchReadFailed renders the error and the retry only.
export const receivablesStates = {
  RcBranchError: {
    page: 'receivables',
    plant: 'branches-error',
    assert: `(() => {
      const title = window.say('receivables.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).some((n) => (n.textContent || '').trim().length > 0);
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },
};
