import { visibleAssertion, OV_DUPLICATES, AUDIT_SHEET_DUPLICATES } from './_shared.mjs';

export const homeStates = {
  S10bootFailure: {
    page: 'home',
    query: 'failure-connection',
    assert: `(() => {
      const alert = document.querySelector('[role=alert]');
      const text = alert ? alert.innerText : '';
      const namesKind = text.includes('قاعدة البيانات غير قابلة للوصول');
      const namesIncident = text.includes('inc-9f2c4a');
      // The check is on what the SCREEN says, not on the whole document: the fixture's own
      // machinery can carry an address, and an assertion that reads it is asserting the harness.
      // Plain substring tests: a regex inside a template literal is one escaping mistake away
      // from asserting the wrong thing, and this one has to be readable by whoever reads the state.
      const noDsn =
        text.indexOf('postgres') === -1 &&
        text.indexOf('://') === -1 &&
        text.indexOf('5432') === -1 &&
        text.indexOf('127.0.0.1') === -1;
      return { ok: namesKind && namesIncident && noDsn, namesKind, namesIncident, noDsn };
    })()`,
  },

  // S8: the clear refused because the licence record is damaged, and the acceptance step offered
  // beside the refusal as its own act. The refusal must name the entry number and the failure, and
  // the acceptance must ask for that same number back - the numbers are the server's, shown as
  // sent. This is round evidence: the acceptance routes are still with the queue, so no real
  // server in this tree can produce this answer.
};
