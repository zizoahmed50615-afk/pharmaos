export const miscStates = {
  RepBranchError: {
    page: 'reports',
    plant: 'branches-error',
    // THE PAGE'S NAME SURVIVES A FAILED READ. `plant: 'branches-error'` makes the branch read fail on any
    // screen (harness/entry.tsx), so this row exists to hold one property: the page's own heading is in the
    // viewport while the read has failed. The copy is read from the dictionary, never pinned - a state that
    // asserts the error sentence breaks the day the sentence improves.
    assert: `(() => {
      const title = window.say('reports.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).length > 0;
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },

  // THE CODES THIS SCREEN USED TO PRINT RAW, and the English sentence it printed on an Arabic page.
  // `?query=health-codes` answers production's own shapes: a `database_ahead_of_code` reason, a dotted
  // audit action, three failed external operations with none pending, and the two service details
  // exactly as the API builds them (English prose). The assertion forbids an identifier anywhere in the
  // page text and forbids the English words, so the frame cannot pass while either is on screen.
  HLcodes: {
    page: 'health',
    query: 'health-codes',
    assert: `(() => {
      const body = document.body.innerText || '';
      const snake = /[a-z]+_[a-z_]+/.test(body);
      const dottedHits = (body.match(/(^|[^a-z])[a-z]+[.][a-z]+([^a-z]|$)/g) || []).slice(0, 4);
      const dotted = dottedHits.length > 0;
      const english = body.includes('credentials') || body.includes('configured') || body.includes('channel');
      const reason = body.includes(window.say('health.detail_database_ahead_of_code'));
      const action = body.includes(window.say('health.detail_ereceipt_failed'));
      const failed = body.includes('فشل: 3');
      const note = body.includes('محاكي: لا تُرسل فواتير حقيقية');
      const badge = Array.from(document.querySelectorAll('span,div')).find((el) => (el.textContent || '').trim() === 'فشل: 3');
      const badgeBox = badge ? badge.getBoundingClientRect() : null;
      // ONE UNIT SYSTEM, AND A CHIP IS A CHIP. Latin units (ms, GB, MB) beside Arabic ones on the same
      // screen, a percentage before the figures it measures, and a state pill stretched to the card
      // width - which reads as a progress bar that has not moved - are three separate defects that a
      // reader meets in the first minute.
      const latinUnit = /[0-9]\\s?(ms|GB|MB|KB|TB)\\b/.test(body);
      const percentFirst = /\\([0-9]+%\\)\\s*[0-9]/.test(body);
      const pills = Array.from(document.querySelectorAll('span')).filter((el) => /^(غير متاحة|يحتاج انتباه|فشل: 3|حالة المساحة|مشكلة حرجة)$/.test((el.textContent || '').trim()));
      const stretched = pills.filter((el) => el.getBoundingClientRect().width > 240).map((el) => Math.round(el.getBoundingClientRect().width));
      const schemaId = /[0-9]{14}/.test(body);
      // A WARNING SAID TWICE TEACHES THE READER TO SKIM BOTH. The page banner and the backup card
      // carried the same sentence twelve centimetres apart; it may appear once.
      const backupSentence = (body.match(/لا يوجد مسار نسخة احتياطية ثانٍ/g) || []).length;
      return { ok: !snake && !dotted && !english && reason && action && failed && note && !!badgeBox && badgeBox.width > 0 && !latinUnit && !percentFirst && stretched.length === 0 && !schemaId && backupSentence === 1, backupSentence, snake, dottedHits, english, reason, action, failed, note, latinUnit, percentFirst, stretched, schemaId };
    })()`,
  },
  // THE TWO ROWS BELOW THE FOLD, IN PIXELS. The services card and the errors table carry two of the
  // fixes above and sit under the fold at both widths, so the frame that proved the codes were gone
  // asserted text nobody could see. This state scrolls the app's own container to the end and requires
  // both boxes on screen - the assertion is what makes the frame evidence rather than a scroll.
  // Reproduce with HARNESS_SCROLL=4000 (the value clamps at each width's own end).
  HLcodesBottom: {
    page: 'health',
    query: 'health-codes',
    scroll: 4000,
    assert: `(() => {
      const on = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0 && b.top >= 0 && b.bottom <= window.innerHeight; };
      const pick = (txt) => Array.from(document.querySelectorAll('p,td')).filter((e) => (e.textContent || '').includes(txt));
      const note = pick('محاكي')[0] || null;
      const err = pick('فشل إرسال')[0] || null;
      const env = Array.from(document.querySelectorAll('p,td,span')).find((e) => (e.textContent || '').trim() === 'الإنتاج') || null;
      // A PRINTER'S ADDRESS IS NOT A FLOAT. The uptime defect read «13.58333333333334 س», so the check
      // asks for a long fraction next to an hour mark rather than for any number with a point in it -
      // 192.168.1.42 is a correct value and failed the first version of this line.
      const float = /[0-9]+[.][0-9]{3,}\\s*س/.test(document.body.innerText || '');
      return { ok: !!note && !!err && on(note) && on(err) && !!env && !float, note: !!note && on(note), err: !!err && on(err), env: !!env, float };
    })()`,
  },
  // THE SCREEN'S OWN LOADING OUTPUT: a spinner while the read is out.
  HLloading: {
    page: 'health',
    query: 'health-loading',
    assert: `(() => {
      const spin = Array.from(document.querySelectorAll('[class*="animate-spin"], [role="status"], svg')).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      // The shell's navigation is always on screen, so "the page has no text" is the wrong test: the
      // loading output is a spinner where the report would be, and no report content.
      const loaded = (document.body.innerText || '').includes('حالة قاعدة البيانات');
      return { ok: spin.length > 0 && !loaded, spin: spin.length, loaded };
    })()`,
  },
  // AND ITS ERROR OUTPUT: the sentence and the refresh button, which is what a failed read leaves.
  HLerror: {
    page: 'health',
    query: 'health-error',
    assert: `(() => {
      const body = document.body.innerText || '';
      const sentence = body.includes('تعذر تحميل تقرير صحة النظام');
      const button = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === 'تحديث');
      const box = button ? button.getBoundingClientRect() : null;
      return { ok: sentence && !!box && box.width > 0, sentence, button: !!box };
    })()`,
  },

  // THE ATTENTION LIST WITH VERDICTS IN IT. No state had ever shot the health page with a verdict, so
  // the only place a code, its context and its sentence render was unphotographed - including after the
  // verdicts were changed to carry {code, context}. This asserts four verdicts, the numbers from
  // `context` in the sentence (5 and 120 from one, 3 from another), a code in `detail` rendered as
  // itself, and the list on screen. It belongs in a states/health.mjs when the registry splits again.
  HLverdicts: {
    page: 'health',
    query: 'health-verdicts',
    assert: `(() => {
      // THE NAVIGATION IS ALSO A LIST. At 1440 the sidebar's <ul> is the first one on the page, so the
      // state finds the attention list by its own words rather than by being first: the list that
      // carries a verdict sentence, then the box it sits in for the on-screen check.
      const all = Array.from(document.querySelectorAll('ul'));
      const box = all.find((ul) => (ul.textContent || '').indexOf('الإيصالات') !== -1) || null;
      const items = box ? Array.from(box.querySelectorAll('li')) : [];
      const text = items.map((li) => (li.textContent || '').replace(/\\s+/g, ' ').trim()).join(' | ');
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0 && b.bottom > 0 && b.top < window.innerHeight; };
      const numbers = text.includes('5') && text.includes('120') && text.includes('3');
      const stalled = text.indexOf('الإيصالات') !== -1;
      // AN IDENTIFIER IN A SENTENCE IS THE SAME DEFECT AS AN UNSUBSTITUTED PLACEHOLDER, and the one a
      // reader cannot decode. The API sends codes; the screen owes words. So the list may not carry a
      // snake_case token, and the printer line must be the human sentence and nothing after it.
      const noCode = !/[a-z]+_[a-z_]+/.test(text);
      const noBraces = !text.includes('{') && !text.includes('}');
      const printer = items.length > 2 ? (items[2].textContent || '').trim() : '';
      const printerIsWords = printer === 'الطابعة لا تستجيب';
      // The backup card's issue line carries the other code that used to be prose in the fixture.
      const body = document.body.innerText || '';
      const noRawCodes = !body.includes('printer_connect_failed') && !body.includes('secondary_destination_missing');
      return { ok: items.length === 4 && numbers && stalled && noCode && noBraces && printerIsWords && noRawCodes && !!box && onScreen(box), items: items.length, numbers, noCode, noBraces, printer, printerIsWords, noRawCodes, text: text.slice(0, 240) };
    })()`,
  },

  S1: {
    page: 'pos',
    cart: '',
    open: '',
    error: '',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) =>
        Array.from(tr.querySelectorAll('button')).some((b) => b.textContent.trim() === '✕')).length;
      const empty = document.body.innerText.includes('السلة فارغة');
      return { ok: rows === 0 && empty, rows, empty };
    })()`,
  },
  // S1d draft restored, and a price moved while it sat. The cart is back and the
  // banner says so by name and by line: the old price, the new one, and whose cart it
  // was. A cart silently restored at yesterday's price is a wrong sale with a confident
  // total, so the frame has to show the sentence, not only the lines.
  S1d: {
    page: 'pos',
    cart: 'draft-price',
    open: '',
    error: '',
    assert: `(() => {
      const banner = document.querySelector('[data-pos-draft-banner="restored"]');
      const changes = document.querySelector('[data-pos-draft-price-changes]');
      const text = (changes ? changes.textContent : '') || '';
      const namesTheLine = text.includes('باراسيتامول');
      const showsBoth = text.includes('12.00') && text.includes('14.50');
      const rows = document.querySelectorAll('tbody tr').length;
      return { ok: !!banner && !!changes && namesTheLine && showsBoth && rows >= 2, banner: !!banner, changes: !!changes, namesTheLine, showsBoth, rows };
    })()`,
  },
  // S1e draft restored, and the shelf cannot cover one line any more. The line comes
  // back flagged with what was wanted and what is there - never silently short, which
  // is a sale that fails at the counter after the patient has been told the total.
  //
  // THE WARNING IS INFORMATION, NOT A PERMISSION (20261218000100). A pharmacy's count
  // is frequently stale, so a short line warns and Pay stays ENABLED: the till does not
  // refuse a sale because its own number is wrong. The drawer is open here on purpose -
  // a capture of this state with the shift shut shows the open-shift button and never
  // the Pay control at all, which is how a disabled button was mistaken for a passing
  // one.
  S1e: {
    page: 'pos',
    cart: 'draft-stock',
    open: '',
    error: '',
    drawer: 'open',
    assert: `(() => {
      const banner = document.querySelector('[data-pos-draft-banner="restored"]');
      const short = document.querySelector('[data-pos-draft-out-of-stock]');
      const text = (short ? short.textContent : '') || '';
      const namesTheLine = text.includes('أموكسيسيلين');
      const pay = Array.from(document.querySelectorAll('button')).find((b) => /(دفع|تحصيل)/.test(b.textContent || ''));
      const payEnabled = !!pay && !pay.disabled;
      return { ok: !!banner && !!short && namesTheLine && payEnabled, banner: !!banner, short: !!short, namesTheLine, payEnabled, text: text.replace(/\\s+/g, ' ').trim().slice(0, 120) };
    })()`,
  },
  // S2 active input with results open: the panel is painted with rows in it.
  S2: {
    page: 'pos',
    cart: '',
    open: 'results',
    error: '',
    // The panel is found by its own hook rather than by a class string: the class changed
    // when the panel was anchored to its field, and an assertion that breaks because a
    // style changed is an assertion about a style. Its meaning is unchanged - the panel
    // exists and has rows in it.
    // Result buttons, not the panel's children: the panel holds a heading and a note as
    // well as results, so a count of its children passes with a result missing and fails
    // with one added. The hook is on each result, so the count is of results.
    assert: `(() => {
      const panel = document.querySelector('[data-pos-results]');
      const results = Array.from(document.querySelectorAll('[data-pos-result]'));
      const labelled = results.filter((el) => (el.textContent || '').trim().length > 0).length;
      return { ok: !!panel && results.length > 0 && labelled === results.length, results: results.length, labelled, panel: !!panel };
    })()`,
  },
  // S3 populated: three lines.
  S3: {
    page: 'pos',
    cart: '1',
    open: '',
    error: '',
    // L2.4: the sentence that says the sale cannot complete has to be on the screen,
    // not merely in the DOM. It passes at this commit because the layout moved it into
    // the first viewport, not because anything fixed it deliberately, so the assertion
    // is what holds that position against the next layout change.
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) =>
        Array.from(tr.querySelectorAll('button')).some((b) => b.textContent.trim() === '✕')).length;
      const banner = Array.from(document.querySelectorAll('[role="status"],[role="alert"]')).find((el) =>
        (el.textContent || '').includes('لا يمكن إتمام البيع'));
      const b = banner ? banner.getBoundingClientRect() : null;
      const inView = !!b && b.top < window.innerHeight && b.bottom > 0;
      // Exactly one live copy of the sentence, and it has to be the one in view. A
      // second copy appearing again fails this pack instead of being ignored by a
      // probe that takes the first match.
      const live = Array.from(document.querySelectorAll('[role="status"],[role="alert"]'))
        .filter((el) => (el.textContent || '').includes('لا يمكن إتمام البيع'));
      // One verdict on the screen. The in-cart element must never carry it, so a
      // later copy-paste cannot put a second "the sale cannot complete" back.
      const inCart = document.querySelector('[data-pos-stock-banner]');
      const inCartHasVerdict = !!inCart && (inCart.textContent || '').includes('لا يمكن إتمام البيع');
      return { ok: rows === 3 && inView && live.length === 1 && !inCartHasVerdict, rows, bannerTop: b ? Math.round(b.top) : null, vp: window.innerHeight, inView, liveCopies: live.length, inCartHasVerdict, inCartText: inCart ? (inCart.textContent || '').replace(/\\s+/g, ' ').trim() : null };
    })()`,
  },
  // S5 blocked: the heavy cart with lines short, and the two things the screen now says
  // about it: the per-row shortage sentence, and the bar's roll-up heading.
  // The old assertion looked for «لا يمكن إتمام البيع», a banner removed on purpose in
  // 04e0713e ("the sale screen stops repeating itself"). Do not re-add it here.
  // THE ALTERNATIVES SHEET, WHICH HAS NEVER BEEN IN A PACK. The control exists only on a line the
  // shelf cannot supply (page.tsx:2349 in the phone row, :3398 in the table row), so this state is
  // S5's shortage cart plus one click on that control. Until tonight the click ran on a 1600 ms
  // timer AFTER the state assertion had been judged, so every frame filed as "alternatives" was a
  // photograph of the cart - and four seats scored it as a state they were never shown.
  alternatives: {
    page: 'pos',
    cart: 'heavy',
    open: '',
    error: '',
    // THE CLICK BELONGS TO THE STATE. It lived only in a shell variable, so a lane that named the
    // state and nothing else captured a cart with no sheet on it and had to reason about a frame it
    // never rendered. A state that cannot open its own sheet is not a state.
    clicks: 'css=[data-pos-alternatives-open]',
    assert: `(() => {
      const sheet = document.querySelector('[data-pos-alternatives]');
      // VISIBLE IS NOT IN VIEW. The first version of this assertion tested width and height, and it
      // passed a 1440 frame in which the sheet was open at the end of the page, off-screen, behind a
      // scrim that dimmed the cart and showed nothing else. A box that exists below the fold is not
      // a sheet the cashier can see.
      const vis = (el) => {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < window.innerHeight;
      };
      const line = document.querySelector('[data-pos-alternatives-line]');
      const close = document.querySelector('[data-pos-alternatives-close]');
      const empty = document.querySelector('[data-pos-alternatives-empty]');
      // A SHEET THAT NAMES A COUNT AND LISTS NOTHING IS THE DEFECT THIS COUNTS. The first version of
      // this assertion checked the sheet, its visibility and its close control, and passed a panel
      // with 560px of empty white where the options belong - a seat had to read the pixels to find
      // it. The options are counted now and the count must reach one, so an empty list is a red.
      const options = Array.from(document.querySelectorAll('[data-pos-alternatives] [data-pos-alt-option]')).filter(
        (el) => el.getBoundingClientRect().width > 0,
      ).length;
      const rows = options;
      // THE SHEET MUST NOT BE CLIPPED BY THE THING IT LIVES IN, AND MUST NOT COVER THE CONTROL THAT
      // TAKES THE MONEY. Measured in flow: top 832, bottom 1259 against a bar top of 839 and a
      // 1000px viewport - the last option was unreachable and the panel ran 259px past the screen.
      // Both are assertions now, because both were found by shooting a frame and neither had to be.
      const barEl = document.querySelector('[data-pos-bar]');
      const barTop = barEl ? barEl.getBoundingClientRect().top : window.innerHeight;
      const sheetRect = sheet ? sheet.getBoundingClientRect() : null;
      const sheetClearsBar = !!sheetRect && sheetRect.bottom <= barTop + 1;
      const optionEls = Array.from(document.querySelectorAll('[data-pos-alt-option]'));
      const lastOption = optionEls.length ? optionEls[optionEls.length - 1].getBoundingClientRect() : null;
      // INSIDE THE VIEWPORT IS NOT INSIDE THE PANEL. This asked only the viewport question, so it
      // passed a third option whose price line and «أضف» were half drawn by the sheet's own bottom
      // edge - a control that is on screen and outside the box that clips it is not visible, and
      // the frame showed it while the assertion said it was fine. Both questions now.
      const lastOptionInSheet =
        !!lastOption && !!sheetRect && lastOption.top >= sheetRect.top - 1 && lastOption.bottom <= sheetRect.bottom + 1;
      const lastOptionInView =
        !!lastOption && lastOption.top >= 0 && lastOption.bottom <= window.innerHeight && lastOptionInSheet;
      const names = line ? (line.textContent || '').replace(/\\s+/g, ' ').trim() : '';
      // THE SCROLL IS ALLOWED NOW, SO WHAT IT IS ALLOWED FOR IS ASSERTED. Opening the sheet scrolls the
      // cart so the row being replaced stays readable above the panel; a capture may scroll, but a
      // frame in which that row ended up off-screen or behind the sheet is a picture of the defect
      // the scroll exists to prevent. The row is found by the sheet's own line name, not by index,
      // so a reordered cart cannot make the check look at a different row.
      // THE NAME, NOT THE LINE FACTS. The data-pos-alternatives-line element is the read-only
      // «المطلوب: علبة واحدة · إجمالي السطر» sentence, so matching a row on it found nothing and the
      // check failed on a frame that was fine. The product name has its own hook now.
      const nameEl = document.querySelector('[data-pos-alternatives-name]');
      const head = (nameEl ? nameEl.textContent : '').replace(/\\s+/g, ' ').trim();
      const rowFor = head
        ? Array.from(document.querySelectorAll('[data-pos-qty]'))
            // THE ROW, NOT THE STEPPER. At narrow the cart is a list of cards and the qty field's
            // parent is the stepper, so parentElement measured a 44px box that can sit anywhere -
            // including above the sheet - while the row it belongs to was behind it. The card carries
            // data-pos-line; the table row is a tr.
            .map((el) => el.closest('[data-pos-line], tr'))
            .find((r) => r && (r.textContent || '').replace(/\\s+/g, ' ').includes(head))
        : null;
      const rowRect = rowFor ? rowFor.getBoundingClientRect() : null;
      const sheetTopEdge = sheetRect ? sheetRect.top : window.innerHeight;
      // THE SHEET ONLY COVERS THE CART AT PHONE WIDTH. Below sm it is fixed over the cart and the row
      // must clear its top edge; at sm and up it is a popover beside the cart, and asking the row to
      // sit above the panel's top there is asking for something the layout does not do - measured at
      // 1440, the row is at 824 and the panel's top is 340, and the row is perfectly readable. The
      // overlay test is the panel's width against the viewport, so it follows the composition rather
      // than naming a breakpoint twice.
      const overlays = !!sheetRect && sheetRect.width >= window.innerWidth * 0.9;
      // WHERE THE SHEET COVERS THE CART, THE ROW CANNOT BE ABOVE IT AND DOES NOT HAVE TO BE. The
      // sheet restates the line it is deciding for - drug, quantity, line total - and that
      // restatement is what the cashier reads. Measured at 390: row 689..943, sheet top 192, so
      // the old row-scroll was moving the page without ever getting the row clear. At sm and up
      // the sheet sits beside the cart and the row must simply be in the viewport.
      const unlinked = (sheet && sheet.getAttribute('data-pos-alternatives-basis')) === 'none';
      const rowInView = overlays
        ? true
        : !!rowRect && rowRect.top >= 0 && rowRect.bottom <= window.innerHeight;
      return {
        // A SHEET THAT OFFERS NOTHING IS THE CORRECT SHEET WHEN THE SUBSTANCE IS NOT LINKED. This
        // fixture answers basis 'none' with name-matched items in the payload, and the screen must
        // draw none of them: options === 0 and the empty state visible is the pass, and options > 0
        // with a 'none' basis is the wrong-medicine defect this state exists to catch.
        ok:
          vis(sheet) &&
          names.length > 0 &&
          !!close &&
          (unlinked ? options === 0 && vis(empty) : !vis(empty) && options > 0) &&
          sheetClearsBar &&
          (unlinked ? true : lastOptionInView) &&
          rowInView,
        rowInView,
        rowRect: rowRect ? { top: Math.round(rowRect.top), bottom: Math.round(rowRect.bottom), sheetTop: Math.round(sheetTopEdge) } : null,
        sheet: !!sheet, sheetVisible: vis(sheet), namesLine: names.slice(0, 60),
        close: !!close, emptyShown: vis(empty), controls: rows,
        sheetClearsBar, clearance: sheetRect ? Math.round(barTop - sheetRect.bottom) : null,
        lastOptionInView,
        lastOptionInSheet,
        basis: sheet ? sheet.getAttribute('data-pos-alternatives-basis') : null,
      };
    })()`,
  },
  S5: {
    page: 'pos',
    cart: 'heavy',
    open: '',
    error: '',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) =>
        Array.from(tr.querySelectorAll('button')).some((b) => b.textContent.trim() === '✕')).length;
      const vis = (el) => { const r = el.getBoundingClientRect(); return r.top < window.innerHeight && r.bottom > 0 && r.width > 0; };
      const shortLines = Array.from(document.querySelectorAll('[id^="pos-shortage-"]'));
      const shortVisible = shortLines.filter(vis);
      // THE ROLL-UP FOR A FRESH CART IS THE BAR'S OWN LINE, NOT THE DRAFT BANNER. This term used to read
      // [data-pos-draft-out-of-stock], which exists in exactly one place - pos-draft-banner.tsx:152 - and
      // renders only when the banner's kind is 'restored', so on a fresh heavy cart it is CORRECTLY absent
      // and the assertion was red about a control this state never shows. The bar's roll-up is
      // pos.bar_shortage at pos/page.tsx («{lines}: المخزون غير كافٍ»), so that sentence is what is asked for.
      const rollupHead = Array.from(document.querySelectorAll('body *')).filter((el) => {
        const own = Array.from(el.childNodes)
          .filter((n) => n.nodeType === 3)
          .map((n) => n.textContent)
          .join(' ')
          .trim();
        return own.includes('المخزون غير كافٍ');
      });
      const rollupVisible = rollupHead.filter(vis);
      const rollupText = rollupHead.length ? (rollupHead[0].textContent || '').replace(/\\s+/g, ' ').trim() : null;
      const stale = Array.from(document.querySelectorAll('[role="status"],[role="alert"]'))
        .filter((el) => (el.textContent || '').includes('لا يمكن إتمام البيع')).length;
      // PRESENCE AND VIEWPORT ARE TWO FACTS, and one count merged them. A 20-row cart at 390 shows a few rows,
      // so "the shortage sentence is visible" is a statement about scroll position as much as about the
      // product: measured shortVisible 0 at 390 and 1 at 1440 on the same tree, which reads as a defect and is
      // arithmetic. The assertion now asks whether the sentence EXISTS for the rows that have it, and reports
      // where it is on screen separately. The roll-up heading is asked the same way, but its number was 0 at
      // BOTH widths, which scroll cannot explain - a heading does not scroll out of a cart it sits above.
      const shortPresent = shortLines.filter((el) => (el.textContent || '').trim().length > 0).length;
      return {
        ok: rows === 20 && shortPresent > 0 && rollupHead.length > 0 && stale === 0,
        rows,
        shortPresent, shortInViewport: shortVisible.length, shortLines: shortLines.length,
        shortText: shortLines.length ? (shortLines[0].textContent || '').replace(/\\s+/g, ' ').trim() : null,
        rollupPresent: rollupHead.length, rollupInViewport: rollupVisible.length, rollupText,
        staleVerdictCopies: stale,
        vp: window.innerHeight,
      };
    })()`,
  },
  // S6 record attached: the customer's own name is on the page.
  S6: {
    page: 'pos',
    cart: 'payable',
    open: 'customer',
    error: '',
    assert: `(() => {
      const named = document.body.innerText.includes('أحمد سمير');
      return { ok: named, named };
    })()`,
  },
  // Reuse the route's restored Rx cart: unlinked prescription, not a picker dialog.
  S14: {
    page: 'pos',
    cart: 'payable',
    open: '',
    error: '',
    stock: 'slow',
    assert: `(async () => {
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      const rect = (el) => { if (!el) return null; const b = el.getBoundingClientRect(); return [Math.round(b.top), Math.round(b.bottom), Math.round(b.height)]; };
      const rows = () => Array.from(document.querySelectorAll('tbody tr')).filter((tr) => Array.from(tr.querySelectorAll('button')).some((b) => b.textContent.trim() === '✕'));
      const pay = () => Array.from(document.querySelectorAll('button')).find((b) => /(دفع|تحصيل)/.test(b.textContent));
      const notice = () => document.querySelector('[data-pos-stock-notice]');
      const snap = () => ({ rows: rows().map(rect), pay: rect(pay()), notice: rect(notice()), doc: document.scrollingElement.scrollHeight });
      const before = snap();
      let waited = 0;
      while (document.querySelectorAll('[data-pos-stock-unknown]').length === 0 && waited < 9000) { await sleep(100); waited += 100; }
      const after = snap();
      const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
      const cues = document.querySelectorAll('[data-pos-stock-unknown]').length;
      return {
        ok: cues === 1 && same(before.rows, after.rows) && same(before.pay, after.pay) && same(before.notice, after.notice) && before.doc === after.doc,
        cues,
        waited,
        rowTopsDelta: after.rows.map((r, i) => r[0] - (before.rows[i] ? before.rows[i][0] : r[0])),
        rowHeightsDelta: after.rows.map((r, i) => r[2] - (before.rows[i] ? before.rows[i][2] : r[2])),
        payTopDelta: before.pay && after.pay ? after.pay[0] - before.pay[0] : null,
        noticeHeightDelta: before.notice && after.notice ? after.notice[2] - before.notice[2] : null,
        docHeightDelta: after.doc - before.doc,
        cueText: (document.querySelector('[data-pos-stock-unknown]') || {}).textContent || null,
      };
    })()`,
  },
  // S13 the transition: blocked at first paint, cleared by one decrement while the
  // page is open. The capture is the blocked frame; the sidecar measures the clear.
  S13: {
    page: 'pos',
    cart: 'tight',
    open: '',
    error: '',
    // The transition this state can produce is blocked -> cleared, one decrement while the
    // page is open. The reverse, a clear line becoming blocked again, is the one the fixtures
    // could not produce, so the frame carries that limit in its own pack rather than letting a
    // picture of a banner imply a transition it did not exercise.
    caveat:
      'blocked -> cleared only; the reverse, a clear line becoming blocked again, is not exercised by this capture and remains unproven',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) =>
        Array.from(tr.querySelectorAll('button')).some((b) => b.textContent.trim() === '✕')).length;
      const live = Array.from(document.querySelectorAll('[role="status"],[role="alert"]'))
        .filter((el) => (el.textContent || '').includes('لا يمكن إتمام البيع'));
      const top = live.length ? live[0].getBoundingClientRect() : null;
      const inView = !!top && top.top < window.innerHeight && top.bottom > 0;
      const pay = Array.from(document.querySelectorAll('button')).find((b) => /(دفع|تحصيل)/.test(b.textContent));
      return { ok: rows === 2 && live.length === 1 && inView && !!pay && pay.disabled, rows, liveCopies: live.length, bannerTop: top ? Math.round(top.top) : null, vp: window.innerHeight, inView, payDisabled: pay ? pay.disabled : null };
    })()`,
  },
  // S12 the failed-scan toast: the only error surface for a failed scan, alive for 3,000 ms.
  S12: {
    page: 'pos',
    cart: 'payable',
    open: 'scanfail',
    error: 'scan',
    // The assertion is the hit test, not a z-index comparison: the pay control must be the
    // element at its own centre while the error is on screen. The error itself is now the
    // persistent line under the scan box, and the toast is gone from this path.
    // Three facts, recorded together, because a hit test alone would pass the state that
    // matters at 390. At sm and up the totals bar is sticky, so the error and the pay button
    // share the viewport and the question is whether the error covers the control. Below sm
    // the bar is in flow under a long cart, so the button starts 515px below the fold and
    // the honest question is whether the reason for the failure survives the scroll to the
    // action. So: scroll the button into view, then measure whether its centre is uncovered,
    // whether the handler is reachable there, and whether the error text is still on screen
    // at that moment. The third is recorded and does not gate the pack - a cashier who pays
    // with the reason gone from the screen is a product decision to make, not a red frame.
    assert: `(async () => {
      const err = document.querySelector('[data-pos-scan-error]');
      const pay = Array.from(document.querySelectorAll('button')).find((b) => /(دفع|تحصيل)/.test(b.textContent));
      if (!err || !pay) return { ok: false, error: !!err, pay: !!pay };
      const inView = (r) => r.top < window.innerHeight && r.bottom > 0;
      const box = (r) => ({ top: Math.round(r.top), left: Math.round(r.left), width: Math.round(r.width), height: Math.round(r.height) });
      const before = pay.getBoundingClientRect();
      const errBefore = err.getBoundingClientRect();
      const wasInView = inView(before);
      pay.scrollIntoView({ block: 'center' });
      await new Promise((r2) => requestAnimationFrame(() => requestAnimationFrame(r2)));
      const r = pay.getBoundingClientRect();
      const eb = err.getBoundingClientRect();
      const at = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      const hitPay = at === pay || pay.contains(at);
      const atName = at ? at.tagName.toLowerCase() + (at.className && typeof at.className === 'string' ? '.' + at.className.trim().split(/\\s+/).slice(0, 2).join('.') : '') : null;
      const atText = at ? (at.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 30) : null;
      // The rule the state is really about, and the sentence the pack carries so it survives
      // the next layout change: the reason for the last failure must be visible at the moment
      // the pay control is reachable. At sm and up the banner above satisfies it; below sm the
      // totals bar carries its own line, because scrolling to pay takes the banner off screen.
      const barLine = document.querySelector('[data-pos-pay-failure]');
      const barInView = !!barLine && inView(barLine.getBoundingClientRect());
      const reasonVisible = inView(eb) || barInView;
      return {
        ok: hitPay && reasonVisible,
        rule: 'the reason for the last failure is visible at the moment the pay control is reachable',
        reasonVisible,
        reasonVia: inView(eb) ? 'banner' : barInView ? 'totals bar line' : null,
        hitPay,
        payWasInViewBeforeScroll: wasInView,
        payBoxBefore: box(before),
        payBox: box(r),
        payDisabled: pay.disabled,
        atPoint: { tag: atName, text: atText, isPay: at === pay, insidePay: at ? pay.contains(at) : null },
        errBoxBefore: box(errBefore),
        errBox: box(eb),
        errVisibleWithPay: inView(eb),
        finding: reasonVisible ? null : 'the reason the sale failed is off screen at the moment the pay control is reachable',
        text: err.textContent.trim().slice(0, 26),
      };
    })()`,
  },

  // ------------------------------- reports -------------------------------
  // The reports screen's state matrix (charter L0.4). Each one names the page
  // parameters it needs, so the sweeps that ride the end of every capture pass walk a
  // page with something to look at instead of a NOT MEASURED row. Run with
  // HARNESS_PAGE=reports; the assertion is what makes the frame evidence rather than a
  // picture of whatever happened to be on screen.
  //
  // R1 is the state a pharmacist meets first: today..today, which is ONE bucket. The
  // fixture used to answer a sixteen-day payload whatever was asked, so this state is
  // also the proof that the filter and the chart now agree.
  R1: {
    page: 'reports',
    query: '',
    range: '',
    tab: 'sales',
    role: '',
    assert: `(() => {
      const h1 = document.querySelector('h1');
      // The six tiles are read by their labels, not by a class name: the label is what a reader
      // sees, and a class-based count measured the harness's own DOM rather than the screen.
      const text = document.body.innerText;
      // THE SIX TILES BY THEIR DICTIONARY SENTENCES, NOT BY THE STRINGS ON SCREEN. Each label is
      // moneyLabel(t(key), currency) - the sentence plus the unit the tile appends - so a literal here
      // pinned the sentence AND the unit, and went red on the next copy change. The rendered text still
      // contains the sentence, so the filter reads the same tiles and follows the dictionary.
      const tiles = ['reports.gross_sales', 'reports.net_sales', 'reports.tax_total',
        'reports.refunds_total', 'reports.invoice_count', 'reports.avg_invoice']
        .map((key) => window.say(key))
        .filter((label) => text.includes(label));
      const surfaces = document.querySelectorAll('.recharts-surface').length;
      const tickValues = document.querySelectorAll('.recharts-cartesian-axis-tick-value').length;
      return { ok: !!h1 && h1.textContent.includes('التقارير') && tiles.length === 6 && surfaces === 1 && tickValues >= 2,
        tiles: tiles.length, surfaces, tickValues };
    })()`,
  },
  R3: {
    page: 'reports',
    query: '',
    range: '30',
    tab: 'sales',
    role: '',
    assert: `(() => {
      const ticks = [...document.querySelectorAll('.recharts-cartesian-axis-tick-value')]
        .map((t) => t.textContent.trim())
        .filter((t) => t.includes('/'));
      // Short dates: two numbers around a slash, and no four-digit year anywhere in a tick.
      const short = ticks.length > 0 && ticks.every((t) => t.includes('/') && !/\\d{4}/.test(t));
      const text = document.body.innerText;
      const tiles = ['reports.gross_sales', 'reports.avg_invoice']
        .map((key) => window.say(key))
        .filter((label) => text.includes(label)).length;
      return { ok: ticks.length >= 5 && short && tiles === 2,
        ticks: ticks.length, short, tiles, sample: ticks.slice(0, 3) };
    })()`,
  },
  // R4 heavy: twenty top items, the first name over 60 characters - the state that breaks a
  // table row, and the one no fixture had ever rendered.
  R4: {
    page: 'reports',
    query: 'heavy',
    range: '30',
    tab: 'sales',
    role: '',
    assert: `(() => {
      const tables = [...document.querySelectorAll('table')];
      const top = tables[tables.length - 1];
      const rows = top ? top.querySelectorAll('tbody tr').length : 0;
      const longest = top ? Math.max(0, ...[...top.querySelectorAll('tbody td')].map((td) => td.textContent.trim().length)) : 0;
      return { ok: rows === 20 && longest >= 60, rows, longest };
    })()`,
  },
  // R5 the inventory tab, whose figures come from three endpoints that had no fixture at all
  // until tonight: the stock-level table with a row at zero, a low row and a row with no shelf.
  R5: {
    page: 'reports',
    query: '',
    range: '',
    tab: 'inventory',
    role: '',
    assert: `(() => {
      const rows = document.querySelectorAll('tbody tr').length;
      const lowOnly = [...document.querySelectorAll('label')].some((l) => l.textContent.includes('المنخفض/النافد فقط'));
      const statuses = [...document.querySelectorAll('tbody tr')].map((tr) => tr.textContent).join(' ');
      const states = /نافد/.test(statuses) && /منخفض/.test(statuses);
      return { ok: rows >= 6 && lowOnly && states, rows, lowOnly, states };
    })()`,
  },
  // R8 error: the report request answers 500. What the page does with that is the finding
  // this state exists to record - it is captured as it IS, not as it should be.
  // R12 the seven-figure layout fixture (L8.4). A LAYOUT FIXTURE, not a product state: every money
  // figure is scaled by a hundred so the tiles carry seven digits. The assertion is the point - the
  // figure has to FIT its box, not merely be drawn, because the defect this state exists for was a
  // number clipped inside a box that never overflowed the card.
  R12: {
    page: 'reports',
    query: 'seven',
    range: '30',
    tab: 'sales',
    role: '',
    assert: `(() => {
      const cards = [...document.querySelectorAll('div')].filter((d) => {
        const v = d.querySelector(':scope > div.text-2xl, :scope > div.text-lg');
        const l = d.querySelector(':scope > div');
        return v && l && (l.textContent || '').includes(window.say('reports.gross_sales'));
      });
      const card = cards[0];
      if (!card) return { ok: false, reason: 'no tile' };
      const v = card.querySelector(':scope > div.text-2xl, :scope > div.text-lg');
      const digits = (v.textContent.match(/[0-9]/g) || []).length;
      const fits = v.scrollWidth <= v.clientWidth + 1;
      return { ok: digits >= 7 && fits, digits, fits, scrollW: v.scrollWidth, clientW: v.clientWidth, fontSize: getComputedStyle(v).fontSize, value: v.textContent.trim() };
    })()`,
  },
  R8: {
    page: 'reports',
    query: 'error',
    range: '',
    tab: 'sales',
    role: '',
    assert: `(() => {
      const text = document.body.innerText;
      // THE FIXED CONTRACT: a failed request says it failed and offers a retry, and it does NOT
      // say the range was empty. Before the QueryState change this assertion recorded the defect
      // (empty === true, retry === false); now it holds the fix in place.
      const empty = text.includes('لا بيانات في هذا المدى');
      const failed = text.includes('تعذر إتمام العملية');
      const retry = [...document.querySelectorAll('button')].some((b) => b.textContent.trim() === 'إعادة المحاولة');
      return { ok: !empty && failed && retry, empty, failed, retry };
    })()`,
  },
  // R9 loading: a request that never answers.
  R9: {
    page: 'reports',
    query: 'loading',
    range: '',
    tab: 'sales',
    role: '',
    assert: `(() => {
      const spinners = document.querySelectorAll('[role="status"]').length;
      const text = document.body.innerText;
      return { ok: spinners >= 1 && !text.includes('لا بيانات في هذا المدى'), spinners };
    })()`,
  },
  // R6 a pharmacist: reports.inventory only, so ONE tab and no money tier.
  R6: {
    page: 'reports',
    query: '',
    range: '',
    tab: '',
    role: 'pharmacist',
    assert: `(() => {
      const strips = [...document.querySelectorAll('[role="tablist"]')];
      const top = strips.length ? [...strips[0].querySelectorAll('[role="tab"]')].map((b) => b.textContent.trim()) : [];
      const all = [...document.querySelectorAll('[role="tab"]')].map((b) => b.textContent.trim());
      const hasMoneyTab = all.includes('الربحية') || all.includes('الموردون');
      return { ok: top.length === 1 && top[0] === 'المخزون' && !hasMoneyTab, top, hasMoneyTab };
    })()`,
  },
  // R7 a role with no report permission at all: the screen must say so rather than render
  // an empty page. errors.E-AUTH-002 is the sentence it says.
  R7: {
    page: 'reports',
    query: '',
    range: '',
    tab: '',
    role: 'viewer',
    assert: `(() => {
      const text = document.body.innerText;
      const denied = text.includes('ليست لديك صلاحية لهذا الإجراء');
      const tabs = document.querySelectorAll('[role="tab"]').length;
      return { ok: denied && tabs === 0, denied, tabs };
    })()`,
  },

  // R10 and R11: the two report tabs that had no capture at all. The customers tab is the one
  // place the page shows a named person beside their spend, and the suppliers tab is the only
  // purchase-side view; both were unmeasured until round 2.
  R10: {
    page: 'reports',
    query: '',
    range: '30',
    tab: 'customers',
    role: '',
    assert: `(() => {
      const text = document.body.innerText;
      const tiles = text.includes('إجمالي إنفاق العملاء') || text.includes('صافي الإنفاق');
      const rows = document.querySelectorAll('tbody tr').length;
      const chart = document.querySelectorAll('.recharts-surface').length;
      return { ok: tiles && rows >= 3 && chart >= 1, tiles, rows, chart };
    })()`,
  },
  R11: {
    page: 'reports',
    query: '',
    range: '30',
    tab: 'suppliers',
    role: '',
    assert: `(() => {
      const text = document.body.innerText;
      const rows = document.querySelectorAll('tbody tr').length;
      const chart = document.querySelectorAll('.recharts-surface').length;
      return { ok: text.includes('المورد') && rows >= 2 && chart >= 1, rows, chart };
    })()`,
  },

  // ===================== /compliance?tab=variances =====================
  // The oversold-stock view (oversell_variances, 20261218000100). Each state asserts what the
  // screen says, not what the fixture contains: a row count for the populated frame, the empty
  // sentence for the empty one, the error sentence and its retry for the failure, twenty-five
  // rows plus a pager that names 26 for the boundary, and the absent money columns for a caller
  // who may not see cost.
  // EVERY ONE OF THESE COUNTS WHAT IS VISIBLE, NOT WHAT IS IN THE DOM. The table and the card list are
  // both rendered at every width - the table is `hidden md:block`, the cards `md:hidden` - so a query on
  // `[data-ov-row]` returns three rows at 390 where the reader sees none. An assertion that counts hidden
  // nodes is satisfied by a blank panel, which is the exact failure this screen was declared blocked on.
  // THE COMPLIANCE BANNER'S UNREADABLE STATES. The component answered all three with `return null`, so
  // a failed read, an empty payload and a read still in flight were one blank strip - and on a
  // compliance screen a blank strip reads as "nothing to report", which is the one thing it does not
  // mean. One state per fact, each asserting its own sentence is on screen and that the other two are
  // not, so a change that collapses them back into one branch fails here.
};
