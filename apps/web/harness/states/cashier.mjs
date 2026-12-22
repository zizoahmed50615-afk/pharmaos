export const cashierStates = {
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
      const failed = alert && !/النقدية المتوقعة بالدرج/.test(body);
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
    // THE POINT CARD AND THE SHIFT CARD SHOW THE SAME DRAWER TERMS, IN TWO SCOPES. The parent's order of
    // 22 Dec was to drop «(اليوم، هذه النقطة)» from the point card's six labels - the suffix forced every
    // one of them onto two lines in a 194px tile - and to let the card titles carry the scope. The cost is
    // that a term and its figure appear twice on one page, which is what the pack's duplicate scan reports:
    // the same drawer's opening float, its deposit and its withdrawal, each stated by the card that shows
    // the session and again by the card that shows the counter's day. They agree now (that was the earlier
    // defect, two cards disagreeing about one drawer), and the titles «آخر وردية» and «تقرير Z ليوم … —
    // هذه النقطة» are what says which scope a reader is in.
    duplicates: {
      text: [
        // THE LABEL IS READ FROM THE DICTIONARY, NOT PINNED. A declaration that spells the copy out goes red
        // the day the copy improves, and check-state-copy-literals counts it as a pin on rendered text - the
        // debt that gate exists to retire. `window` does not exist when Node imports a state module, hence the
        // globalThis guard the other cashier states already carry.
        {
          get pattern() {
            return globalThis.window?.say?.('cashier.float') ?? 'cashier.float';
          },
          unit: 'page',
          reason: 'the opening float, stated by the shift card and again by the point card; the titles name the scope',
        },
        { text: '500.00 ج.م', unit: 'page', reason: 'the opening float, drawn once per card' },
        {
          get pattern() {
            return globalThis.window?.say?.('cashier.till_z_cash_in') ?? 'cashier.till_z_cash_in';
          },
          unit: 'page',
          reason: 'the deposit movement, drawn once per card',
        },
        { text: '100.00 ج.م', unit: 'page', reason: 'the deposited amount, drawn once per card' },
        { text: '1 حركة', unit: 'page', reason: 'a movement count of one, under two different movement labels' },
        {
          get pattern() {
            return globalThis.window?.say?.('cashier.till_z_cash_out') ?? 'cashier.till_z_cash_out';
          },
          unit: 'page',
          reason: 'the withdrawal movement, drawn once per card',
        },
        { text: '50.00 ج.م', unit: 'page', reason: 'the withdrawn amount, drawn once per card' },
      ],
    },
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
    // THE POINT CARD AND THE SHIFT CARD SHOW THE SAME DRAWER TERMS, IN TWO SCOPES. The parent's order of
    // 22 Dec was to drop «(اليوم، هذه النقطة)» from the point card's six labels - the suffix forced every
    // one of them onto two lines in a 194px tile - and to let the card titles carry the scope. The cost is
    // that a term and its figure appear twice on one page, which is what the pack's duplicate scan reports:
    // the same drawer's opening float, its deposit and its withdrawal, each stated by the card that shows
    // the session and again by the card that shows the counter's day. They agree now (that was the earlier
    // defect, two cards disagreeing about one drawer), and the titles «آخر وردية» and «تقرير Z ليوم … —
    // هذه النقطة» are what says which scope a reader is in.
    duplicates: {
      text: [
        // THE LABEL IS READ FROM THE DICTIONARY, NOT PINNED. A declaration that spells the copy out goes red
        // the day the copy improves, and check-state-copy-literals counts it as a pin on rendered text - the
        // debt that gate exists to retire. `window` does not exist when Node imports a state module, hence the
        // globalThis guard the other cashier states already carry.
        {
          get pattern() {
            return globalThis.window?.say?.('cashier.float') ?? 'cashier.float';
          },
          unit: 'page',
          reason: 'the opening float, stated by the shift card and again by the point card; the titles name the scope',
        },
        { text: '500.00 ج.م', unit: 'page', reason: 'the opening float, drawn once per card' },
        {
          get pattern() {
            return globalThis.window?.say?.('cashier.till_z_cash_in') ?? 'cashier.till_z_cash_in';
          },
          unit: 'page',
          reason: 'the deposit movement, drawn once per card',
        },
        { text: '100.00 ج.م', unit: 'page', reason: 'the deposited amount, drawn once per card' },
        { text: '1 حركة', unit: 'page', reason: 'a movement count of one, under two different movement labels' },
        {
          get pattern() {
            return globalThis.window?.say?.('cashier.till_z_cash_out') ?? 'cashier.till_z_cash_out';
          },
          unit: 'page',
          reason: 'the withdrawal movement, drawn once per card',
        },
        { text: '50.00 ج.م', unit: 'page', reason: 'the withdrawn amount, drawn once per card' },
      ],
    },
    // NO DECLARATIONS LEFT, AND THAT IS THE RESULT. The cashier states used to declare 19 collisions
    // between the shift card and the day card; the day sheet now names its period and its till, and
    // the duplicate gate keys on the label as well as the text, so 17 were deleted and the states
    // still shot. The last two exempted nothing - the gate reported them as matching no group - and
    // a declaration that exempts nothing is a rule nobody is enforcing, kept in a list that reads as
    // if someone were.
    assert: `(() => {
      const vis = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
      const body = document.body.innerText;
      const drawer = /النقدية المتوقعة بالدرج/.test(body);
      const expected = /1,610\\.00/.test(body);
      // THE SESSION THIS SCREEN DESCRIBES IS CLOSED, and the assertion says so: the day report carries
      // it closed at 4:05 م with counted cash, and the seal and the variance both belong to that close.
      // It used to assert «مفتوحة», which is how a screen showing a closed drawer as open passed.
      // THE ASSERTION HOLDS THE TWO SOURCES TO EACH OTHER, not to a remembered state. The header reads
      // sessions/current and the seal reads the day report; the badge and the close time have to agree
      // with the drawer the Z card sealed, or the screen is showing two truths about one shift. Asserting
      // «مفتوحة» is what let the contradiction survive every round - a guard that declares one source
      // right makes a divergence permanent.
      const closed = /مغلقة/.test(body);
      const closedAt = /أُغلقت في/.test(body);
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
      const longestRun = (key) => (window.say(key).split(/\{[^}]*\}/).map((s) => s.trim()).filter(Boolean).sort((a, b) => b.length - a.length)[0] || '');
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
      const stillSentence = (window.say('cashier.post_close_none').split(/\{[^}]*\}/).map((s) => s.trim()).filter(Boolean).sort((a, b) => b.length - a.length)[0] || '');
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
