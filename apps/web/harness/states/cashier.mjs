export const cashierStates = {
  // THE MORNING AFTER THE CLOSE (part 3's exit condition, seen by the person who has to explain it).
  // One invoice cancelled after its drawer closed: the day's COMPLETED sales fall by 30.00 and the
  // announced figure does not move, and a settlement of -30.00 is the document that names the change.
  // The assertion is the pair itself - the two tiles must show DIFFERENT figures, the announced one
  // must be the larger, and the settlement line must be present with its count - because a screen
  // that shows one number under two labels is the defect this row exists for.
  // A DAY WITH NOTHING TO RECONCILE. The settlement line must be PRESENT and say there are none -
  // a line that vanishes when it has nothing to report and a line that reports zero are different
  // facts, and a reader who cannot tell them apart cannot tell "nothing happened after the close"
  // from "this screen does not tell me about the close". The two figures must also agree here: on a
  // day nobody cancelled anything, what the drawer announced and what is completed now are one number.
  CASHday: {
    page: 'cashier',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const tile = (hook) => Array.from(document.querySelectorAll('[data-cashier-stat="' + hook + '"]')).filter(vis)[0] || null;
      const text = (el) => (el ? (el.textContent || '').trim() : '');
      const num = (el) => {
        const m = text(el).match(/-?[0-9,]+[.][0-9]{2}/);
        return m ? Number(m[0].replace(/,/g, '')) : null;
      };
      const completed = tile('sales-completed-now');
      const announced = tile('sales-announced-at-close');
      const settlements = tile('settlements-after-close');
      // ONE ORDER AT EVERY WIDTH. In RTL the first tile in the DOM is the rightmost, so completed sits
      // to the right of announced and the pair reads completed-then-announced. A grid that reflowed the
      // pair the other way at some width would show the same two figures in the opposite order to the
      // same person on two devices - the smallest version of the confusion this screen exists to end -
      // and no static check would see it, because both orders are correct on their own.
      const rb = completed ? completed.getBoundingClientRect() : null;
      const ab = announced ? announced.getBoundingClientRect() : null;
      const sameRow = !!rb && !!ab && Math.abs(rb.top - ab.top) < 8;
      const orderHolds = !!rb && !!ab && (sameRow ? rb.right > ab.right + 1 : rb.top < ab.top - 1);
      const card = document.querySelector('[data-ov-zreport]');
      if (card) card.scrollIntoView({ block: 'start' });
      const none = window.say('cashier.settlements_none');
      return {
        ok:
          !!completed &&
          !!announced &&
          !!settlements &&
          num(completed) !== null &&
          num(completed) === num(announced) &&
          num(settlements) === null &&
          orderHolds &&
          text(settlements).includes(none),
        completed: num(completed),
        announced: num(announced),
        settlements: text(settlements).slice(0, 80),
        order: orderHolds ? (sameRow ? 'row' : 'stack') : 'WRONG',
      };
    })()`,
  },
  CASHannounced: {
    page: 'cashier',
    query: 'announced',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const tile = (hook) => Array.from(document.querySelectorAll('[data-cashier-stat="' + hook + '"]')).filter(vis)[0] || null;
      const text = (el) => (el ? (el.textContent || '').trim() : '');
      const completed = tile('sales-completed-now');
      const announced = tile('sales-announced-at-close');
      const settlements = tile('settlements-after-close');
      const num = (el) => {
        const m = text(el).match(/-?[0-9,]+[.][0-9]{2}/);
        return m ? Number(m[0].replace(/,/g, '')) : null;
      };
      // ONE ORDER AT EVERY WIDTH. In RTL the first tile in the DOM is the rightmost, so completed sits
      // to the right of announced and the pair reads completed-then-announced. A grid that reflowed the
      // pair the other way at some width would show the same two figures in the opposite order to the
      // same person on two devices - the smallest version of the confusion this screen exists to end -
      // and no static check would see it, because both orders are correct on their own.
      const rb = completed ? completed.getBoundingClientRect() : null;
      const ab = announced ? announced.getBoundingClientRect() : null;
      const sameRow = !!rb && !!ab && Math.abs(rb.top - ab.top) < 8;
      const orderHolds = !!rb && !!ab && (sameRow ? rb.right > ab.right + 1 : rb.top < ab.top - 1);
      // THE FRAME HAS TO SHOW THE CARD, NOT THE SHELL. At 1440 the Z report sits below the fold and the
      // app shell is the viewport height, so a "full page" capture is the shell. The card's own top is
      // the scroll position that shows the title and the first tile rows at both widths; centring the
      // card (the harness's ?scroll=target:) puts the narrow frame's figures above their labels.
      const card = document.querySelector('[data-ov-zreport]');
      if (card) card.scrollIntoView({ block: 'start' });
      const c = num(completed);
      const a = num(announced);
      const st = num(settlements);
      return {
        ok:
          !!completed &&
          !!announced &&
          !!settlements &&
          c !== null &&
          a !== null &&
          st !== null &&
          a > c &&
          st === -30 &&
          orderHolds &&
          text(settlements).includes(window.say('cashier.settlements_after_close')) &&
          text(completed).includes(window.say('cashier.total_sales_completed_now')) &&
          text(announced).includes(window.say('cashier.total_sales_as_announced')),
        completed: c,
        announced: a,
        settlements: st,
        order: orderHolds ? (sameRow ? 'row' : 'stack') : 'WRONG',
        tiles: { completed: !!completed, announced: !!announced, settlements: !!settlements },
      };
    })()`,
  },
  // THE FAILED BRANCH READ KEEPS THE PAGE'S NAME. One switch (`?query=branches-error`) makes the branch
  // read fail on any screen, so this is a state rather than a fixture. The assertion is the whole point of
  // the row: the page's own heading has to be in the viewport while the read has failed, because a reader
  // who lost the read must not also lose the answer to "which screen is this".
  ACCcBranchError: {
    page: 'cashier',
    plant: 'branches-error',
    assert: `(() => {
      const body = document.body.innerText;
      const title = window.say('cashier.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      // THE FAILURE IS AN ALERT ELEMENT, not a word: the sentence comes from the dictionary and this row
      // must not pin copy. An alert in the body plus no drawer figure on the page is the failed state.
      const alert = !!document.querySelector('[role="alert"]');
      // THE WORDING COMES FROM THE DICTIONARY, not from a literal in this file: a regex that finds an
      // element by the words on screen is a pin whatever its syntax, and a pin on copy fails the day
      // somebody edits a sentence for a good reason. window.say is the same dictionary the screen reads.
      const failed = alert && !body.includes(window.say('cashier.expected'));
      const retry = Array.from(document.querySelectorAll('button')).some((n) => (n.textContent || '').trim().length > 0);
      return { ok: titled && failed && retry, titled, failed, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },

  // THE OPEN DRAWER, WHICH EVERY OTHER FRAME LACKED. Deposit, withdraw and close are gated on the
  // session being open, and every state in this file served a closed one, so the controls a cashier uses
  // at the counter were in no capture at all. This is the same session open, with the same figures.
  ACCcOpen: {
    page: 'cashier',
    query: 'shift-open',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const body = document.body.innerText;
      const open = /مفتوحة/.test(body);
      const controls = Array.from(document.querySelectorAll('button')).filter(vis).map((b) => b.textContent || '');
      const deposit = controls.some((c) => c.includes(window.say('cashier.cash_in_action')));
      const withdraw = controls.some((c) => c.includes(window.say('cashier.cash_out_action')));
      const close = controls.some((c) => c.includes(window.say('cashier.close')));
      return { ok: open && deposit && withdraw && close, open, deposit, withdraw, close };
    })()`,
  },

  ACCc: {
    page: 'cashier',
    // NO DECLARATIONS LEFT, AND THAT IS THE RESULT. The cashier states used to declare 19 collisions
    // between the shift card and the day card; the day sheet now names its period and its till, and
    // the duplicate gate keys on the label as well as the text, so 17 were deleted and the states
    // still shot. The last two exempted nothing - the gate reported them as matching no group - and
    // a declaration that exempts nothing is a rule nobody is enforcing, kept in a list that reads as
    // if someone were.
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const body = document.body.innerText;
      const drawer = body.includes(window.say('cashier.expected'));
      const expected = /1,610\\.00/.test(body);
      // THE SESSION THIS SCREEN DESCRIBES IS CLOSED, and the assertion says so: the day report carries
      // it closed at 4:05 م with counted cash, and the seal and the variance both belong to that close.
      // It used to assert «مفتوحة», which is how a screen showing a closed drawer as open passed.
      // THE ASSERTION HOLDS THE TWO SOURCES TO EACH OTHER, not to a remembered state. The header reads
      // sessions/current and the seal reads the day report; the badge and the close time have to agree
      // with the drawer the Z card sealed, or the screen is showing two truths about one shift. Asserting
      // «مفتوحة» is what let the contradiction survive every round - a guard that declares one source
      // right makes a divergence permanent.
      const closed = body.includes(window.say('cashier.status_closed'));
      const closedAt = body.includes(window.say('cashier.closed_at'));
      // WHAT CLOSED THIS GAP WAS THE FIXTURE, NOT AN ASSERTION. The header reads sessions/current and the
      // seal reads the day report; they disagreed because two fixtures described one shift, and the
      // answer was to serve ONE row from both (entry.tsx: DAY_SESSION_ROWS is built from the
      // current-session fixture). Agreement is structural now, so there is nothing here to compare - and
      // a DOM comparison of the two sentences was attempted and abandoned, because they format the time
      // differently and guessing their shapes with a regex is the wrong way to build a guard. Do not
      // rebuild it.
      const agree = closed && closedAt;
      const tiles = Array.from(document.querySelectorAll('p')).filter((p) => vis(p) && /tabular-nums/.test(p.className)).length;
      
return { ok: drawer && expected && closed && closedAt && agree && tiles >= 5, drawer, expected, closed, closedAt, agree, tiles };
    })()`,
  },

  // THE SALE THAT CANNOT COMPLETE, WHICH IS NOT THE SAME AS ONE THAT FAILED. The endpoint answers the
  // maintenance gate's 503 with a Retry-After, so the till's in-flight state has a frame: a cashier
  // watching a patient wait needs the product to say it is still trying, and a screen that says
  // nothing is indistinguishable from one that has stopped.
  // THE CASHIER'S OWN IN-FLIGHT MOMENT, WHICH IS THE OPEN-SESSION POST AND NOT A SALE.
  // This state hung `/api/v1/pos/sale` - an endpoint the cashier page never calls - so the 503 never
  // fired, nothing was pending, and the assertion failed with the busy sentence absent and no control
  // disabled. Measured 22 Dec 2026 on the frame: `{says:false, disabled:0}`. A state whose selector
  // addresses another screen's request is a state that photographs the resting page and calls it busy.
  // The page's own pending control is the open-session submit: `openMut.isPending` disables the button
  // and swaps its label to «جارٍ الفتح…», so the frame is taken with that request hanging and the
  // button pressed.
  ACCcBusy: {
    page: 'cashier',
    // NO OPEN SHIFT, so the page renders the form whose button is the pending control.
    drawer: 'closed',
    hang: '/api/v1/cashier/sessions/open',
    clicks: 'css=[data-open-session]',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const buttons = Array.from(document.querySelectorAll('button')).filter(vis);
      const busy = buttons.filter((b) => b.disabled && (b.textContent || '').includes(window.say('cashier.opening')));
      const idle = buttons.filter((b) => (b.textContent || '').trim() === window.say('cashier.open'));
      return {
        ok: busy.length > 0 && idle.length === 0,
        busy: busy.length,
        idle: idle.length,
        disabled: buttons.filter((b) => b.disabled).length,
      };
    })()`,
  },

  ACCcError: {
    page: 'cashier',
    error: '/api/v1/cashier/sessions/current',
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const alert = Array.from(document.querySelectorAll('[role=alert]')).filter(vis);
      const retry = Array.from(document.querySelectorAll('button')).filter((b) => vis(b) && /إعادة المحاولة/.test(b.textContent || ''));
      const openForm = Array.from(document.querySelectorAll('input')).filter((i) => vis(i) && /رصيد البداية/.test(i.getAttribute('aria-label') || ''));
      const noShift = /لا توجد وردية/.test(document.body.innerText);
      return { ok: alert.length > 0 && retry.length > 0 && openForm.length === 0 && !noShift, alert: alert.length, retry: retry.length, openForm: openForm.length, noShift };
    })()`,
  },

  // A CLOSED DRAWER THAT MUST NOT ACT. The card printed «مفتوحة» as a constant and gated its
  // deposit, withdrawal and cancel on permissions alone, so a session arriving closed would have
  // shown a green open badge over three live controls on a drawer somebody had already counted.
  // The endpoint only returns an open drawer today, which is why nothing caught it - the screen
  // claimed a state it never read. This state answers a closed session (?drawer=closed) and
  // requires the card to say so and to offer nothing. The knob and this state arrive together
  // with the fix; a knob no state uses is a state nobody renders.
  ACCcClosedDrawer: {
    page: 'cashier',
    // `query` is the harness's own selector key (see the list in render.mjs); a state key that is
    // not on that list is silently dropped and the frame is of a state nobody asked for.
    query: 'shift-closed',
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('cashier.title') ?? 'cashier.title';
        },
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const badge = Array.from(document.querySelectorAll('span, div')).filter((n) => vis(n) && (n.textContent || '').trim() === 'مغلقة').length;
      const live = Array.from(document.querySelectorAll('button')).filter((b) => vis(b) && /إيداع نقد في الدرج|سحب نقد من الدرج|إغلاق الوردية/.test(b.textContent || '')).map((b) => (b.textContent || '').trim());
      const open = /مفتوحة/.test(document.body.innerText);
      const expected = /1,610\\.00/.test(document.body.innerText);
      return { ok: badge > 0 && live.length === 0 && !open && expected, badge, live, open, expected };
    })()`,
  },

  ACCcPostClose: {
    page: 'cashier',
    plant: 'postclose',
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('cashier.title') ?? 'cashier.title';
        },
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    // EXISTING IS NOT VISIBLE. This sentence is the reason the state exists, and a frame named for it
    // would be trusted even if the sentence sat a thousand pixels below the fold: an existence check
    // passes on a paragraph nobody can see, and the pack would then file a layout finding against a
    // layout that was never the problem. So the sentence's own rect has to meet the viewport, and the
    // geometry travels in the pack beside the verdict.
    assert: `(() => {
      const body = document.body.innerText;
      // READ FROM THE DICTIONARY, NOT TYPED INTO THE STATE. The sentence carries {count}/{amount}/{at}
      // placeholders, and it OPENS with one - so the head before the first placeholder is empty and matching it
      // would assert nothing. The longest literal run between placeholders is the part of the sentence the
      // screen always shows, and a copy change moves the state with it instead of breaking it.
      const longestRun = (key) => (window.say(key).split(/{[^}]*}/).map((s) => s.trim()).filter(Boolean).sort((a, b) => b.length - a.length)[0] || '');
      const movedSentence = longestRun('cashier.post_close_alert');
      const moved = body.includes(movedSentence);
      const amount = /150\\.00/.test(body);
      const dated = /23:04|11:04/.test(body);
      const el = Array.from(document.querySelectorAll('p, div, span')).filter((n) => (n.textContent || '').includes(movedSentence) && !Array.from(n.children).some((child) => (child.textContent || '').includes(movedSentence)))[0] || null;
      // THE PANEL SCROLLS, THE WINDOW DOES NOT. Measured 2026-12-21: the document is exactly the
      // viewport height at every arm and the main element is the scroller (client 659 against
      // scroll 1723 at 768), so a marker at 934 is not clipped - it is below the fold of a region
      // that scrolls. An assertion that measures against window.innerHeight without scrolling
      // first therefore fails on a layout that is correct. It scrolls to the sentence first.
      if (el) el.scrollIntoView({ block: 'center' });
      const b = el ? el.getBoundingClientRect() : null;
      const inView = !!b && b.top < window.innerHeight && b.bottom > 0;
      return { ok: moved && amount && dated && inView, moved, amount, dated, inView, top: b ? Math.round(b.top) : null, vp: window.innerHeight };
    })()`,
  },

  ACCcPostCloseZero: {
    page: 'cashier',
    plant: 'postclose-zero',
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('cashier.title') ?? 'cashier.title';
        },
          reason:
            'the shell names the open screen twice - the page heading and the tab in the strip - and the tab is the shell, not this screen',
        },
      ],
    },
    // Same rule as the moved arm: the zero sentence is the state's whole reason to exist, so it has to
    // be in the viewport, not merely in the document. The absent arm has no frame at all - a state with
    // no sentence is photographed by saying nothing about it, and this one says something.
    assert: `(() => {
      const body = document.body.innerText;
      const stillSentence = (window.say('cashier.post_close_none').split(/{[^}]*}/).map((s) => s.trim()).filter(Boolean).sort((a, b) => b.length - a.length)[0] || '');
      const still = body.includes(stillSentence);
      const dated = /23:04|11:04/.test(body);
      const el = Array.from(document.querySelectorAll('p, div, span')).filter((n) => (n.textContent || '').includes(stillSentence) && !Array.from(n.children).some((child) => (child.textContent || '').includes(stillSentence)))[0] || null;
      const b = el ? el.getBoundingClientRect() : null;
      const inView = !!b && b.top < window.innerHeight && b.bottom > 0;
      return { ok: still && dated && inView, still, dated, inView, top: b ? Math.round(b.top) : null, vp: window.innerHeight };
    })()`,
  },
  // ============================ /audit ============================
  // The audit trail. Seven states: a window with entries, a past window with none, a window
  // whose entries are all filtered out, a ledger whose chain no longer holds, a healthy chain
  // after a check, the same broken chain with the named entry opened, and one entry's evidence
  // block expanded. Each assertion reads the screen's own words, so a state that stopped
  // applying fails the run instead of writing a frame of the default.
  //
  // A3broken, A6intact and A7reach are DRIVEN states: the chain is verified by pressing the
  // screen's own button (the screen does not verify on load - see the page's header), so the
  // run that shoots them passes HARNESS_CLICKS and a longer settle. A run without that click
  // fails the assertion rather than shooting the resting card.
};
