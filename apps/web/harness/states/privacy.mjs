/**
 * /privacy - the two screens (plan 4.1), and the one thing the frames have to prove.
 *
 * THE STATE THAT MATTERS IS THE PREVIEW BEFORE THE BUTTON. 4.3's value is that a person is told what
 * survives the erasure BEFORE they press it, so the frame has to show three sentences at once: the
 * fields that will be cleared, the records that stay with their end date, and the marker the allergy
 * warning survives as (4.2). A frame of this screen with an empty clinical record would prove
 * nothing about the decision it exists for, which is why the fixture person carries one.
 *
 * THE ACCESS SCREEN IS ITS OWN STATE, because the two are different promises: one hands a person a
 * copy of what is held, the other ends their identity. A single frame cannot be both.
 *
 * THESE STATES ASSERT STRUCTURE, NOT COPY (check:state-copy-literals). A state that pins a sentence
 * the dictionary owns goes red exactly when the sentence improves, and the only way back to green is
 * to undo the improvement. So each assertion reads a `data-privacy-*` hook the screen publishes, or a
 * number, or a date the fixture put there - and never a sentence the product owns. The two Arabic
 * strings that remain are DATA the API writes into the record (the erasure marker) and the fixture's
 * own person (a name and a phone that must be ABSENT), neither of which is a dictionary value.
 */

// THE HARNESS ADDRESSES A RECORD WITH `id=` AND A SCREEN WITH `tab=`, both as plain params on the
// capture page's own URL - the same two the customer profile is mounted with.
const PERSON = 'cus-harness-0007';

export const privacyStates = {
  // THE ERASURE SCREEN, PREVIEW FIRST.
  PR1preview: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    // privacy.view is held by pharmacist, branch_manager and super_admin and by nobody else: the
    // default harness role does not have it, and the first frame was the permission refusal.
    role: 'pharmacist',
    id: PERSON,
    tab: 'erasure',
    assert: `(() => {
      const preview = !!document.querySelector('[data-privacy-preview]');
      const scrubRows = document.querySelectorAll('[data-privacy-scrub-row]').length;
      const keep = Array.from(document.querySelectorAll('[data-privacy-keep-row]'));
      const keepUntil = keep.map((r) => r.getAttribute('data-privacy-keep-until'));
      const keepCounts = keep.map((r) => r.getAttribute('data-privacy-keep-rows'));
      const band = document.querySelector('[data-privacy-safety-band]');
      const button = document.querySelector('[data-privacy-erase-button]');
      // The marker is a RECORD the API writes into the flag, not a dictionary sentence: what has to
      // survive is those words, and the state that stopped asserting them would stop proving 4.2.
      const marker = !!band && band.textContent.includes('حساسية مسجَّلة — هوية مسحوبة');
      // The marker is a warning, not one row in a wall: it has to sit inside the preview card, above
      // the button that ends the identity.
      const beforeButton =
        !!band && !!button && band.getBoundingClientRect().top < button.getBoundingClientRect().top;
      return {
        ok: preview && scrubRows === 6 && keep.length === 2 && keepUntil.includes('2031-12-30') &&
            keepCounts.includes('7') && marker && !!button && beforeButton,
        preview, scrubRows, keep: keep.length, keepUntil, keepCounts, marker,
        button: !!button, beforeButton,
      };
    })()`,
  },

  // THE FRAME THAT PROVES THE PRESS DID WHAT THE SCREEN SAID. Without it the preview is an
  // assertion: three sentences about what will survive, and nothing showing that the erasure then
  // left exactly that. The identity has to be gone from the page - her name and her phone both,
  // read from the fixture rather than from the dictionary - while the record classes keep their end
  // dates and the allergy marker keeps its words with nobody attached to them.
  PR3erased: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    id: 'cus-harness-erased',
    tab: 'erasure',
    // NAMELESS BY DESIGN, AND THE GATE IS TOLD SO. The composition gate refuses a run in which no tab
    // carried a record name, because that is an abstention rather than a pass. This state is the one
    // legitimate exception: the person it renders has been erased, so there is no name for the tab to
    // carry and a name in this frame would mean the erasure did not happen.
    nameless:
      'the person this state renders has had their identity erased, so no record name exists for a tab to carry - a named tab here would be the defect',
    assert: `(() => {
      const erased = !!document.querySelector('[data-privacy-erased]');
      const person = document.querySelector('[data-privacy-chosen]');
      const unnamed = person ? person.getAttribute('data-privacy-named') === 'false' : false;
      const text = document.body.innerText;
      const nameGone = !text.includes('هدى شعبان');
      const phoneGone = !text.includes('01001234567');
      const keep = Array.from(document.querySelectorAll('[data-privacy-keep-row]'));
      const keepUntil = keep.map((r) => r.getAttribute('data-privacy-keep-until'));
      const keepCounts = keep.map((r) => r.getAttribute('data-privacy-keep-rows'));
      const band = !!document.querySelector('[data-privacy-safety-band]');
      const historyRows = document.querySelectorAll('[data-privacy-history-row]').length;
      const noButton = !document.querySelector('[data-privacy-erase-button]');
      const scrubRows = document.querySelectorAll('[data-privacy-scrub-row]').length;
      return {
        ok: erased && unnamed && nameGone && phoneGone && keep.length === 2 &&
            keepUntil.includes('2031-12-30') && keepCounts.includes('7') && band &&
            historyRows === 1 && noButton && scrubRows === 0,
        erased, unnamed, nameGone, phoneGone, keep: keep.length, keepUntil, keepCounts, band,
        historyRows, noButton, scrubRows,
      };
    })()`,
  },

  // THE DIALOG THAT ENDS AN IDENTITY, OPENED THE WAY A PHARMACIST OPENS IT: tick that you read what
  // survives, then press. The trigger is disabled until the box is ticked, so the state ticks it
  // first - a state that clicked a disabled button would photograph a dialog that never opened and
  // report the resting page as the confirmation.
  //
  // WHAT IT ASSERTS IS THE POINT OF THE DIALOG: it names the person, by the name and the phone the
  // record holds, and its declared action bar is on screen. Those are the fixture's own facts, not
  // dictionary sentences, so improving the wording cannot turn this red.
  PR4eraseDialog: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    id: PERSON,
    tab: 'erasure',
    // TWO STEPS, ONE HANDSHAKE. The first step ticks the box and the second presses the button; the
    // dialog driver walks them in order and reports the page done only when the dialog is on screen.
    // A parallel `click=` chain sets the same done marker, and the runner then captures the page
    // before the dialog opens - which is exactly what the first attempt did.
    dialog: '["#privacy-confirm-box","[data-privacy-erase-button]"]',
    assert: `(() => {
      const panel = document.querySelector('[role="dialog"]');
      const text = panel ? (panel.textContent || '') : '';
      const namesPerson = text.includes('هدى شعبان عبد الرحمن السيد') && text.includes('01001234567');
      const actions = panel
        ? panel.querySelectorAll('[data-dialog-actions] button, [data-dialog-actions] a[href]').length
        : 0;
      const buttons = panel ? panel.querySelectorAll('button').length : 0;
      return { ok: !!panel && namesPerson && actions >= 2, panel: !!panel, namesPerson, actions, buttons };
    })()`,
  },

  // THE ACCESS SCREEN OF A PERSON WHOSE IDENTITY IS GONE. The screen a pharmacist opens after an
  // erasure to answer "what do you still hold about them": the identity is absent, the counts are
  // not, and the export has to still work on what is left.
  PR5erasedAccess: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    id: 'cus-harness-erased',
    tab: 'access',
    nameless:
      'the person this state renders has had their identity erased, so no record name exists for a tab to carry - a named tab here would be the defect',
    assert: `(() => {
      const person = document.querySelector('[data-privacy-chosen]');
      const unnamed = person ? person.getAttribute('data-privacy-named') === 'false' : false;
      const text = document.body.innerText;
      const nameGone = !text.includes('هدى شعبان');
      const phoneGone = !text.includes('01001234567');
      const csv = document.querySelector('[data-privacy-export="csv"]');
      const consents = document.querySelectorAll('[data-privacy-consent]').length;
      const held = document.querySelectorAll('[data-privacy-keep-row]').length;
      // THE TWO SENTENCES THAT ANSWER «WHY IS THIS STILL HERE?»: the consent that reads «سارية» after
      // an erasure, and the exports still on offer. Asserted by the hooks the page writes, not by the
      // words, so improving the wording cannot turn this red.
      const survives = !!document.querySelector('[data-privacy-consent-survives]');
      const remains = !!document.querySelector('[data-privacy-export-remains]');
      return { ok: unnamed && nameGone && phoneGone && !!csv && consents > 0 && held === 2 &&
                   survives && remains,
               unnamed, nameGone, phoneGone, csv: !!csv, consents, held, survives, remains };
    })()`,
  },

  // A PERSON WITH NOTHING ON FILE. "We hold nothing" and "the read failed" look identical on a
  // screen that only draws what it found, so the frame has to show which one this is.
  PR6noRecords: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    id: 'cus-harness-empty',
    tab: 'erasure',
    assert: `(() => {
      const text = document.body.innerText;
      const keep = document.querySelectorAll('[data-privacy-keep-row]').length;
      const scrub = document.querySelectorAll('[data-privacy-scrub-row]').length;
      const band = !!document.querySelector('[data-privacy-safety-band]');
      const button = !!document.querySelector('[data-privacy-erase-button]');
      // the page must not be claiming a failure: no retry control is on screen
      const retry = Array.from(document.querySelectorAll('button')).some((b) =>
        (b.textContent || '').includes('إعادة'),
      );
      // THE EMPTY CARD SAYS SO. Without this the state was green on a screen that drew the heading
      // «سيبقى، وبأي أساس» over an empty list, which reads as a load that failed.
      const saysNothing = !!document.querySelector('[data-privacy-keep-none]');
      return { ok: keep === 0 && scrub === 6 && !band && button && !retry && saysNothing,
               keep, scrub, band, button, retry, saysNothing, textLen: text.length };
    })()`,
  },

  // A PHARMACIST WITHOUT privacy.view. The screen has to refuse in words that name the permission,
  // not render an empty page that reads as "no data".
  PR7refusal: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'cashier',
    id: PERSON,
    tab: 'access',
    nameless:
      'the screen refuses before it reads a person, so there is no record name for a tab to carry - a name here would mean the refusal did not happen',
    assert: `(() => {
      const text = document.body.innerText;
      // The refusal is the shared one: a lock and the E-AUTH-002 sentence. It does NOT name the
      // permission it wanted - recorded here as a fact about the screen, not asserted as correct.
      const refused = !!document.querySelector('[role="img"]');
      const noTabs = !document.querySelector('[data-privacy-chosen]');
      const noForm = !document.querySelector('[data-privacy-erase-button]');
      // THE REFUSAL NAMES WHAT TO GRANT. «تواصل مع مالك النظام» sends a pharmacist to ask for
      // «صلاحية» and the owner has to guess which; the page now prints the code it wanted, and the
      // hook carries it so the assertion does not depend on the sentence around it.
      const hook = document.querySelector('[data-require-permission]');
      const named = hook ? hook.getAttribute('data-require-permission') || '' : '';
      const codes = named.split(' ').filter(Boolean);
      const namesPermission = codes.includes('privacy.view') && codes.every((c) => text.includes(c));
      return {
        ok: refused && noTabs && noForm && namesPermission,
        refused, noTabs, noForm, namesPermission, named, textLen: text.length,
      };
    })()`,
  },

  // THE SEARCH DROPDOWN. Typing two characters asks the API, and the answer is a list of people a
  // pharmacist picks from - the one interaction on the page nobody had photographed.
  PR8search: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    nameless:
      'the search answered a list and nothing is chosen yet, so no record name exists for a tab to carry - the list itself is the subject',
    // THE STEP THE DRIVER READS. `type: '#privacy-search|هدى'` was a key nothing consumed - render.mjs
    // drives `clicks`, one step per entry, and a typing step is `type=<css selector>::<value>`. The
    // first frame was the resting page wearing this state's name.
    clicks: 'type=[id=privacy-search]::هدى',
    assert: `(() => {
      const input = document.querySelector('#privacy-search');
      const typed = input ? input.value : null;
      const rows = document.querySelectorAll('[data-privacy-search-hit]').length;
      const choose = document.querySelectorAll('[data-privacy-search-hit] button').length;
      const none = !!document.querySelector('[data-privacy-search-none]');
      const text = document.body.innerText;
      const person = text.includes('هدى شعبان');
      return { ok: typed === 'هدى' && rows === 1 && choose === 1 && !none && person,
               typed, rows, choose, none, person };
    })()`,
  },

  // THE SAME FIELD, A TERM THAT MATCHES NOBODY. A search that only ever finds someone proves half
  // of itself: the line that says so is the half a pharmacist reads at the counter when the person
  // is not in this branch's book.
  PR9searchNone: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    clicks: 'type=[id=privacy-search]::زززز',
    nameless:
      'nothing is chosen in this state and the search found nobody, so there is no record name for a tab to carry',
    assert: `(() => {
      const input = document.querySelector('#privacy-search');
      const typed = input ? input.value : null;
      const rows = document.querySelectorAll('[data-privacy-search-hit]').length;
      const none = !!document.querySelector('[data-privacy-search-none]');
      const retry = Array.from(document.querySelectorAll('button')).some((b) =>
        (b.textContent || '').includes('إعادة'),
      );
      return { ok: typed === 'زززز' && rows === 0 && none && !retry, typed, rows, none, retry };
    })()`,
  },

  // THE NETWORK, NOT THE SERVER. There is no service worker and no manifest in this product, so
  // there is no offline path to shoot: with no network the application cannot load at all. The
  // nearest thing a pharmacist meets is a read that fails while the rest of the screen is up - the
  // counter with the connection dropping mid-shift - and that is what this state is.
  //
  // It asserts the two ways this can lie: the failure must be visible with a way to retry, and the
  // page must NOT say «لا شيء محفوظ» while the read is failing, because "we hold nothing" and "we
  // could not ask" are the same blank space to a reader.
  PR10readFailed: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    id: PERSON,
    tab: 'access',
    error: '/api/v1/subjects/cus-harness-0007/erasure/preview',
    assert: `(() => {
      const text = document.body.innerText;
      // BY ROLE, NOT BY SENTENCE: the error band is an alert and the retry is the button inside it.
      // Matching the dictionary's words would pin copy the product owns (check:state-copy-literals).
      const alerts = Array.from(document.querySelectorAll('[role="alert"]'));
      const alerted = alerts.length > 0;
      // the retry sits beside the band, not inside it: the alert is the sentence, the button is the
      // cure. So look one level up, in the box that holds both.
      const retry = alerts.some((a) => a.parentElement && a.parentElement.querySelector('button'));
      const saidNothing = !!document.querySelector('[data-privacy-held-none]');
      // the rest of the screen is still up: the consents and the retention table did not fail
      const consents = document.querySelectorAll('[data-privacy-consent]').length;
      const retention = !!document.querySelector('[data-privacy-retention]');
      return { ok: retry && alerted && !saidNothing && consents > 0 && retention,
               retry, alerted, saidNothing, consents, retention, textLen: text.length };
    })()`,
  },

  // THE ACCESS SCREEN: what we hold, the notice it was consented under, and the export as a link.
  PR2access: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    // privacy.view is held by pharmacist, branch_manager and super_admin and by nobody else: the
    // default harness role does not have it, and the first frame was the permission refusal.
    role: 'pharmacist',
    id: PERSON,
    assert: `(() => {
      const csv = document.querySelector('[data-privacy-export="csv"]');
      const json = document.querySelector('[data-privacy-export="json"]');
      const href = csv ? csv.getAttribute('href') : null;
      const isDocument = href !== null && href.includes('/access-export');
      const consents = document.querySelectorAll('[data-privacy-consent]').length;
      const live = document.querySelectorAll(
        '[data-privacy-consent][data-privacy-consent-live="true"]',
      ).length;
      const notice = !!document.querySelector('[data-privacy-notice]');
      const retentionRows = document.querySelectorAll('[data-privacy-retention] tbody tr').length;
      const held = document.querySelectorAll('[data-privacy-keep-row]').length;
      return {
        ok: isDocument && !!json && consents > 0 && live === 1 && notice && retentionRows === 4 &&
            held === 2,
        href, isDocument, consents, live, notice, retentionRows, held,
      };
    })()`,
  },
};
