import { visibleAssertion, OV_DUPLICATES, AUDIT_SHEET_DUPLICATES } from './_shared.mjs';

export const tillsStates = {
  ACCt: {
    page: 'tills',
    duplicates: {
      text: [
        {
          pattern: 'نقاط البيع والبوابة',
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
        {
          pattern: 'مفتوح',
          reason:
            'one setting stated in the two places that read it and change it: the verdict card says what the gateway currently reports about LAN access, and the switch card carries the badge on the control that changes it. The word repeats because the value does',
        },
        {
          pattern: '192.168.1.31',
          reason:
            'the divergence panel exists to put «what the gateway admits now» beside «what the till log requires», and a comparison whose two sides are not allowed to repeat an address could not be made. The third copy is the till row own device address, which is the same address as a fact about that till rather than about the file',
        },
        {
          pattern: '192.168.1.32',
          reason:
            'the second address of the same comparison: allowed in the file, required by the log, and the device address of the second till. Same reason as the first',
        },
      ],
    },
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const body = document.body.innerText;
      const gateway = /حالة البوابة/.test(body);
      const counts = /النشط: 2 من 3/.test(body);
      const addresses = (body.match(/192\.168\.1\.3[12]/g) || []).length;
      return { ok: rows.length === 3 && gateway && counts && addresses >= 4, rows: rows.length, gateway, counts, addresses };
    })()`,
  },

  // The two states the scorer could not score: what the screen says when the answer is
  // nothing, and what it says when the answer never came. `fail` answers 500; `plant=empty`
  // answers 200 with an empty list, which is the shape a broken read used to take. Both are
  // declared here so a frame cannot be shot of a state the assertion did not confirm.
  // PLANTED, AND THE PACK SAYS SO. `error` answers 500; `plant=empty` answers 200 with an
  // empty list, which is the shape a broken read used to take. A planted empty and a real
  // empty are the same pixels and different evidence, so this state is named as planted
  // wherever it is cited.
  ACCtError: {
    page: 'tills',
    error: '/api/v1/tills/status',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const alert = Array.from(document.querySelectorAll('[role=alert]')).filter(vis);
      const retry = Array.from(document.querySelectorAll('button')).filter((b) => vis(b) && /إعادة المحاولة/.test(b.textContent || ''));
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter(vis);
      const healthy = /حالة البوابة/.test(document.body.innerText);
      return { ok: alert.length > 0 && retry.length > 0 && rows.length === 0 && !healthy, alert: alert.length, retry: retry.length, rows: rows.length, healthy };
    })()`,
  },

  // Money that moved through a CLOSED drawer after it closed. The two sentences that replaced
  // silence in 0c8cd131, photographed: one with a figure beside its timestamp, one saying nothing
  // moved and dating that too. Both planted - the fixture carries no post_close - so a frame of
  // them is a frame of the sentence, not of the pharmacy's own day.
};
