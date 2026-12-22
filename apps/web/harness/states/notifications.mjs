// The notification centre's states.
//
// Five states, each asserting the screen's own numbers: the list, the two-branch
// composition where the bell and the header legitimately differ, a list longer than a
// page (the pager, proved by the page turn reaching the server), the empty state, and a
// failed read - the state whose only honest answer is that it failed.
export const notificationsStates = {
  NotifBranchError: {
    page: 'notifications',
    plant: 'branches-error',
    // THE PAGE'S NAME SURVIVES A FAILED READ. `plant: 'branches-error'` makes the branch read fail on any
    // screen (harness/entry.tsx), so this row exists to hold one property: the page's own heading is in the
    // viewport while the read has failed. The copy is read from the dictionary, never pinned - a state that
    // asserts the error sentence breaks the day the sentence improves.
    assert: `(() => {
      const title = window.say('notifications.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).length > 0;
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },

  // ======================= /notifications =======================
  // The centre's states, declared for the reason the settings and POS states are: a frame is
  // evidence of the state the run ASSERTED, not of the state it asked for. Every assertion
  // below reads the screen's own numbers, so a variant that stopped applying throws instead
  // of quietly photographing the default list.

  // N1 the list: four rows, three unread, one read, and the rail's badge equal to the header's
  // number. That last clause is the defect this screen was swept for - the two used to be
  // drawn from different populations - so it is asserted, not assumed.
  N1notifList: {
    page: 'notifications',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = document.querySelectorAll('[data-notif-row]');
      const unread = document.querySelectorAll('[data-notif-read="unread"]');
      const read = document.querySelectorAll('[data-notif-read="read"]');
      const header = document.querySelector('[data-notif-unread]');
      const headerCount = header ? Number(header.getAttribute('data-notif-unread-count')) : null;
      const badge = document.querySelector('[data-rail-unread]');
      // The rail is a desktop composition: at 390 the whole nav is collapsed into the menu, so
      // there is no badge to compare and "absent" is the correct reading there, not a failure.
      // Where it IS drawn, it has to say the same number as the header - that equality is the
      // defect this screen was swept for.
      const railDrawn = !!badge && vis('[data-rail-unread]').length > 0;
      const badgeText = railDrawn ? (badge.textContent || '').trim() : null;
      const agree = badgeText === null || badgeText === String(headerCount);
      return { ok: rows.length === 4 && unread.length === 3 && read.length === 1 && headerCount === 3 && agree, rows: rows.length, unread: unread.length, read: read.length, headerCount, badgeText, railDrawn };
    })()`,
  },

  // N2 two branches: the header's number is the branch's and the difference from the rail's
  // roll-up is SAID. Without the second branch the sentence cannot exist, so its presence is
  // what proves the variant applied.
  N2notifElsewhere: {
    page: 'notifications',
    query: 'branches-many',
    assert: `(() => {
      const sel = document.querySelector('[data-notif-branch]');
      const options = sel ? sel.querySelectorAll('option').length : 0;
      const elsewhere = document.querySelector('[data-notif-elsewhere]');
      const count = elsewhere ? Number(elsewhere.getAttribute('data-notif-elsewhere')) : null;
      const header = document.querySelector('[data-notif-unread]');
      const headerCount = header ? Number(header.getAttribute('data-notif-unread-count')) : null;
      return { ok: options === 2 && count === 2 && headerCount === 3, options, count, headerCount };
    })()`,
  },

  // N3 a list longer than a page: the screen says how much of it it is showing.
  N3notifTruncated: {
    page: 'notifications',
    query: 'truncated',
    // A PAGER IS PROVED BY THE PAGE TURN, NOT BY THE BUTTON. The assertion reads the first
    // row's id, presses «التالي», waits for the answer, and reads it again: the fixture
    // stamps every row with the skip the request carried, so «skip20-» is the server being
    // asked for page 2 rather than a label changing. It then returns to page 1, so the frame
    // is the state the assertion names and not the state the probe left behind.
    assert: `(async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const firstId = () => {
        const row = document.querySelector('[data-notif-row]');
        return row ? row.getAttribute('data-notif-row') : null;
      };
      const rangeText = () => {
        const el = document.querySelector('[data-notif-range]');
        return el ? (el.textContent || '').trim() : null;
      };
      const btn = (sel) => document.querySelector(sel);
      const pager = document.querySelector('[data-notif-pager]');
      const total = pager ? Number(pager.getAttribute('data-notif-pager')) : null;
      const page1 = { id: firstId(), range: rangeText(), prev: btn('[data-notif-prev]')?.disabled, next: btn('[data-notif-next]')?.disabled };
      btn('[data-notif-next]').click();
      await sleep(900);
      const page2 = { id: firstId(), range: rangeText(), prev: btn('[data-notif-prev]')?.disabled, next: btn('[data-notif-next]')?.disabled };
      btn('[data-notif-prev]').click();
      await sleep(900);
      const back = { id: firstId(), range: rangeText() };
      const ok = total === 240
        && String(page1.id).startsWith('skip0-')
        && String(page2.id).startsWith('skip20-')
        && page1.prev === true && page1.next === false
        && page2.prev === false
        && String(back.id).startsWith('skip0-');
      return { ok, total, page1, page2, back };
    })()`,
  },

  // N4 nothing to show: the empty state, and no row pretending otherwise.
  N4notifEmpty: {
    page: 'notifications',
    query: 'empty',
    assert: `(() => {
      const text = document.body.innerText || '';
      const rows = document.querySelectorAll('[data-notif-row]').length;
      const said = text.includes('لا توجد إشعارات');
      const header = document.querySelector('[data-notif-unread]');
      return { ok: rows === 0 && said && !header, rows, said, header: header ? header.textContent : null };
    })()`,
  },

  // N5 the read failed: the screen must SAY which thing failed. The empty state's sentence is the
  // lie this state exists to catch, and the generic sentence alone was the second defect: it named
  // no subject, so the reader learned that "the operation" failed on a screen where one operation
  // exists. The sentence now comes from formatLoadErrorMessage with this screen's subject in it,
  // the same composer the inventory lane uses, and it renders inside the panel beside the retry -
  // which is also why there is no second line under it any more. That second line said the same
  // thing one paragraph lower, 300px away from the sentence it belonged to, measured at 390.
  N5notifFailed: {
    page: 'notifications',
    error: '/api/v1/notifications',
    assert: `(() => {
      const text = document.body.innerText || '';
      const retry = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').includes('إعادة المحاولة'));
      const emptyLie = text.includes('لا توجد إشعارات');
      const rows = document.querySelectorAll('[data-notif-row]').length;
      // The count endpoint can answer while the list cannot, so «تعليم الكل كمقروء» must
      // not be on offer here: it would clear rows the reader never saw.
      const readAll = document.querySelectorAll('[data-notif-read-all]').length;
      const namesCause = text.includes('تعذر تحميل قائمة الإشعارات');
      // A next step stated twice is a defect a frame cannot show: both sentences are true and the
      // duplicate reads as emphasis. Count it.
      // EXACTLY ONE, AND IT NAMES A PERSON. This was written as at-most-one and passed at zero: an
      // upper bound is not a requirement, so it certified a fix that had deleted the escalation
      // along with the duplicate. One next step, and it names who to tell. (No backticks in this
      // comment: the whole assertion is a template literal, and one closed it - the run died with
      // "1 is not a function" before a single frame was written.)
      const stepMentions = (text.match(/أبلغ[^.]*المدير/g) || []).length;
      const strayHint = document.querySelectorAll('[data-notif-error-hint]').length;
      return { ok: retry && !emptyLie && rows === 0 && readAll === 0 && namesCause && stepMentions === 1 && strayHint === 0, retry, emptyLie, rows, readAll, namesCause, stepMentions, strayHint };
    })()`,
  },

  // N7 THE WRITE THAT IS STILL OUT. Every other state on this screen is a read, and a frame of a
  // control pressed and not yet answered is the one state where a second press becomes a second
  // write. The fixture holds the answer back for six seconds and counts the requests; the assertion
  // presses twice and requires exactly one request and a disabled control.
  N7notifReadAllPending: {
    page: 'notifications',
    query: 'pending-write',
    assert: `(async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const b = document.body;
      const btn = document.querySelector('[data-notif-read-all]');
      if (!btn) return { ok: false, why: 'no read-all control' };
      btn.click();
      await sleep(300);
      const disabledWhileOut = btn.disabled;
      const start = b.getAttribute('data-notif-write-start');
      const endAtFirst = b.getAttribute('data-notif-write-end');
      btn.click();
      await sleep(300);
      const posts = Number(b.getAttribute('data-notif-write-posts') || '0');
      return { ok: disabledWhileOut === true && !!start && endAtFirst === null && posts === 1, disabledWhileOut, start: !!start, endAtFirst, posts };
    })()`,
  },

  // N8 the same question for the per-row control, which is the one a thumb hits by accident.
  N8notifReadOnePending: {
    page: 'notifications',
    query: 'pending-write',
    assert: `(async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const b = document.body;
      const btn = document.querySelector('[data-notif-mark-read]');
      if (!btn) return { ok: false, why: 'no mark-read control' };
      btn.click();
      await sleep(300);
      const disabledWhileOut = btn.disabled;
      const start = b.getAttribute('data-notif-write-start');
      const endAtFirst = b.getAttribute('data-notif-write-end');
      btn.click();
      await sleep(300);
      const posts = Number(b.getAttribute('data-notif-write-posts') || '0');
      return { ok: disabledWhileOut === true && !!start && endAtFirst === null && posts === 1, disabledWhileOut, start: !!start, endAtFirst, posts };
    })()`,
  },

  // N6 THE VIEW THE PAGER LEADS TO. N3 presses «التالي» and comes back before the shutter, so the
  // second page existed as a JSON line and in no frame - and a pager is the one control whose whole
  // purpose is the view nobody shot. This state presses and STAYS: the frame is page 2, and the
  // assertion proves it is page 2 by the row id the fixture stamped with the skip it was asked for.
  N6notifPage2: {
    page: 'notifications',
    query: 'truncated',
    assert: `(async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const next = document.querySelector('[data-notif-next]');
      if (!next) return { ok: false, why: 'no next control' };
      next.click();
      await sleep(1400);
      const row = document.querySelector('[data-notif-row]');
      const range = document.querySelector('[data-notif-range]');
      const prev = document.querySelector('[data-notif-prev]');
      const id = row ? row.getAttribute('data-notif-row') : null;
      const text = range ? (range.textContent || '').trim() : null;
      const prevDisabled = prev ? prev.disabled : null;
      return { ok: String(id).startsWith('skip20-') && /21/.test(text || '') && prevDisabled === false, id, text, prevDisabled };
    })()`,
  },
};
