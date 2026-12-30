import { rawIdentifierSweep } from './_shared.mjs';

// NO STATE HERE DECLARES A DUPLICATE REPETITION ANY MORE. Five were declared when the screen was a
// composed list - one person named on five rows, the newest-entry tile reading the same number as
// the first row's position. The grid groups a repetition by the unit it repeats in and this page
// produces none: the pack reports `duplicates.text: []` on every arm. render.mjs refuses a
// declaration with no unit (it exempts nothing), and a declaration that matches nothing is a note
// about a defect that is no longer there, so they are gone rather than carried as coverage. If a
// repetition returns, the pack names it undeclared and the fix is to name the unit it turns on.
export const auditStates = {
  A1pop: {
    page: 'audit',
    query: '',
    // Two declared repetitions, each a fact about this screen rather than a second
    // rendering of one fact:
    //   - a person who did five of the twelve things is named on five rows. Each row states
    //     its own actor; the same name on five rows is the ledger working.
    //   - the newest-entry tile and the first row's position read the same number because
    //     the newest entry IS the first row. Both are labelled («آخر قيد» / «رقم القيد»).
    duplicates: { text: [], role: [] },
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = vis('[data-audit-row]');
      const actions = vis('[data-audit-action]').map((el) => (el.textContent || '').trim());
      const amounts = vis('[data-audit-amount]').map((el) => (el.textContent || '').trim());
      // THE SAME FIGURE, PRINTED ONCE, WHEREVER THE COMPOSITION PUTS IT. Above sm the amount has
      // its own column; at 390 it rides in the pinned cell. Count both routes, refuse both at once.
      const pinnedAmounts = vis('[data-audit-amount-pinned]').map((el) => (el.textContent || '').trim());
      const moneyCells = amounts.concat(pinnedAmounts);
      const moneyWithUnitAll = moneyCells.filter((a) => /ج\\.م/.test(a));
      const printedTwice = amounts.length > 0 && pinnedAmounts.length > 0;
      const glosses = vis('[data-audit-gloss]').map((el) => (el.textContent || '').trim());
      const actors = vis('[data-audit-actor]');
      const branches = vis('[data-audit-branch]').map((el) => (el.textContent || '').trim());
      const times = vis('[data-audit-time]');
      const entries = vis('[data-audit-summary-entries]');
      // EVERY CELL OF THE SHEET, NOT THE ROWS THE CHECK WAS WRITTEN FOR. A raw license_state key
      // reached a pharmacist inside the reference column while this assertion passed, because it
      // only read the action labels. The fix then read the row's cells - the ROW - and the
      // expansion is not a row: it is a second tr with one colSpan cell, so the eight-line details
      // block was outside the population and discount_amount sat in a label there while this
      // returned zero. The population is the sheet.
      //
      // A literal island is not a raw key. An unnamed metadata key is printed as its own VALUE
      // inside the code element with data-i18n-code, which is the product saying "this is a stored name, not a
      // translation that failed"; the sweep skips those nodes for the same reason check-raw-keys
      // does, and still refuses a key that reached a label or a cell as text.
      // THE SWEEP IS ONE FUNCTION, NOT THIS STATE'S OWN REGEX. It lives in states/_shared.mjs so the
      // frame that opens the block sweeps with the same rule; a second copy is how the row's cells
      // came to be the population while the block sat outside it. WHAT THIS FRAME CANNOT SEE: the
      // block, because A1pop is the everyday frame and the disclosure is closed here. A8details runs
      // the same sweep over the block cell and over this sheet with the block open, and that is the
      // frame a raw key in the expansion has to fail.
      const sweepOf = ${rawIdentifierSweep.toString()};
      const sheetSweep = sweepOf(document.querySelector('[data-audit-grid]'));
      const rawKeys = sheetSweep.hits;
      const named = branches.filter((b) => !/مسجّل/.test(b));
      const branchless = branches.length - named.length;
      // THE HEIGHT IS MEASURED, NOT ARGUED: a frame that carries the row's own box turns the
      // arithmetic into an observation.
      const firstRow = rows[0];
      const rowHeight = firstRow ? Math.round(firstRow.getBoundingClientRect().height) : null;
      const gridEl = document.querySelector('[data-audit-grid]');
      const sheetBox = gridEl ? gridEl.parentElement : null;
      const rowsFitting = rowHeight && sheetBox ? Math.floor(sheetBox.clientHeight / rowHeight) : null;
      const moneyWithUnit = amounts.filter((a) => /ج\\.م/.test(a));
      // One numeral system for data numbers: no Arabic-Indic digit may appear in the page.
      const arabicIndic = (document.body.innerText.match(/[\u0660-\u0669]/g) || []);
      return {
        ok: rows.length === 12 && rawKeys.length === 0 && actors.length === 12
          && branches.length === 12 && branchless === 3
          && times.length === 12 && entries.length === 1
          && glosses.length === rows.length && glosses.every((g) => g.length > 0)
          && rowHeight !== null && rowHeight >= 40 && rowHeight <= 60
          && moneyCells.length === 6 && moneyWithUnitAll.length === moneyCells.length
          && !printedTwice
          && arabicIndic.length === 0,
        rows: rows.length, rawKeys, sheetTextNodes: sheetSweep.nodes, amounts: amounts.length, moneyWithUnit: moneyWithUnit.length,
        glosses: glosses.length, actors: actors.length, branches: branches.length,
        branchless, namedBranches: named.length, rowHeight, rowsFitting,
        times: times.length, arabicIndic,
      };
    })()`,
  },
  // A PAST WEEK WITH NO ACTIVITY, in the ledger the populated state shows. The earlier frame
  // claimed an empty 13-19 December beside a populated 13-19 December, which no pharmacy can
  // produce; and its only act widened a window that already reached the newest entry, so the
  // act could not change the answer. There is no act now: the sentence points at the date
  // fields, which always can.
  A2empty: {
    page: 'audit',
    query: 'audit-past-window',
    // THE WINDOW IS THE FIELDS', NOT THE FIXTURE'S. The sentence names the period the reader
    // chose, so the page's two date fields are driven to the past week the fixture answers for
    // (harness/entry/params.ts). A state that left them at today's default week while the fixture
    // answered for November would shoot a sentence about a window nobody selected.
    // The driver fires at 1,600ms and the default settle is 1,500: without its own beat the state
    // is judged before the fields move.
    settle_ms: '3000',
    assert: `(() => {
      const text = document.body.innerText;
      const empty = document.querySelector('[data-empty-state]');
      const rows = document.querySelectorAll('[data-audit-row]').length;
      const buttons = Array.from(document.querySelectorAll('[data-empty-state] button')).map((b) => (b.textContent || '').trim());
      const arabicIndic = (text.match(/[\u0660-\u0669]/g) || []);
      return {
        ok: !!empty && rows === 0
          && text.includes(window.say('audit.empty_title'))
          && text.includes('غيّر الفترة من الحقلين')
          && text.includes('01/11/2026') && text.includes('07/11/2026')
          && buttons.length === 0
          && arabicIndic.length === 0
          && !document.body.hasAttribute('data-open-missing'),
        empty: !!empty, rows, buttons, arabicIndic,
        datesMoved: text.includes('01/11/2026') && text.includes('07/11/2026'),
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  // THE STATE THE FACT TABLE CLAIMED AND NO FRAME CARRIED: a search with no match, in a window
  // that has entries. Its headline is not the period's, its act is the one that can change the
  // answer, and the actors tile is scoped by its own label while the filter beside it still
  // offers the four people in the window - two populations, both stated.
  A5filtered: {
    page: 'audit',
    query: 'audit-filtered',
    // THE FILTER HAS TO BE ON, NOT JUST ANSWERED. The fixture returned no rows and the state had
    // no filter set, so the screen rendered its PERIOD-empty sentence over a search nobody typed:
    // the assert caught it (periodHeadline true) and no frame was written. Typed into the design
    // system's submit field, which submits itself after a pause in typing.
    clicks: 'type=[data-search-field=submit] input::zzzz',
    assert: `(() => {
      const text = document.body.innerText;
      const empty = document.querySelector('[data-empty-state]');
      const rows = document.querySelectorAll('[data-audit-row]').length;
      const actorsTile = document.querySelector('[data-audit-summary-actors]');
      const headTile = document.querySelector('[data-audit-summary-head]');
      const windowLine = document.querySelector('[data-audit-summary-window]');
      // No footer here on purpose: the table footer belongs to the list, and an empty list
      // renders the empty state in its place. The count that has to be true in this state is
      // the tile's, and the denominator beside it.
      const options = document.querySelectorAll('#audit-actor option').length;
      return {
        ok: !!empty && rows === 0
          && text.includes(window.say('audit.empty_filtered'))
          && !text.includes(window.say('audit.empty_title'))
          && (actorsTile ? (actorsTile.textContent || '').trim() === '0' : false)
          && (headTile ? (headTile.textContent || '').trim() === window.say('audit.head_none_filtered') : false)
          && options === 5
          && !!windowLine && (windowLine.textContent || '').includes('1,204')
          && !document.body.hasAttribute('data-open-missing'),
        rows, options,
        windowLine: windowLine ? (windowLine.textContent || '').trim() : null,
        actorsTile: actorsTile ? (actorsTile.textContent || '').trim() : null,
        headTile: headTile ? (headTile.textContent || '').trim() : null,
        filteredHeadline: text.includes(window.say('audit.empty_filtered')),
        periodHeadline: text.includes(window.say('audit.empty_title')),
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  // The everyday state: no Z report has ever been printed, so the seal file does not
  // exist. The chain is clean and the SEALS cannot be checked. A card that printed a zero
  // here would be telling a pharmacist the seals are clean, which is the one thing it
  // must not say.
  A4seals: {
    page: 'audit',
    query: 'audit-seals',
    clicks: 'css=[data-audit-chain-check]',
    duplicates: { text: [], role: [] },
    assert: `(() => {
      const state = document.querySelector('[data-audit-chain-state]');
      const text = document.body.innerText;
      const kind = state ? state.getAttribute('data-audit-chain-state') : null;
      // THE TWO CLAIMS MUST NOT CONTRADICT. The chain sentence covers an edit and a deletion
      // in the middle; the seal line carries the tail, and in this state it has to say the
      // tail is unprotected. The old pair said any deletion shows, one line above the
      // sentence admitting nothing proves the last entries were not removed.
      const chainClaim = text.includes('كل تعديل في قيد، وأي حذف في وسط السلسلة، بيان');
      const overclaim = text.includes('فأي حذف أو تعديل في النص يبان');
      const tailUnprotected = text.includes(window.say('audit.chain_gap_no_seal'));
      const noLastSealClaim = !text.includes('بعد آخر ختم') || text.includes(window.say('audit.chain_gap_no_seal'));
      return {
        ok: kind === 'seals-missing'
          && text.includes(window.say('audit.chain_seals_missing'))
          && !text.includes(window.say('audit.chain_broken'))
          && chainClaim && !overclaim && tailUnprotected && noLastSealClaim
          && !document.body.hasAttribute('data-open-missing'),
        state: kind, chainClaim, overclaim, tailUnprotected,
        brokenClaim: text.includes(window.say('audit.chain_broken')),
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  // The healthy chain: a seal at the head, nothing after it, so the tail is inside the seal.
  A6intact: {
    page: 'audit',
    query: 'audit-intact',
    clicks: 'css=[data-audit-chain-check]',
    duplicates: { text: [], role: [] },
    assert: `(() => {
      const state = document.querySelector('[data-audit-chain-state]');
      const text = document.body.innerText;
      const kind = state ? state.getAttribute('data-audit-chain-state') : null;
      return {
        // The healthy ledger is sealed at 1,188 with sixteen rows written since the last
        // seal, so the card says both things: the chain holds, and those sixteen sit outside
        // every seal. The assertion reads the seal line rather than assuming which of its
        // two variants this state produces.
        ok: kind === 'intact'
          && text.includes(window.say('audit.chain_intact'))
          && text.includes('آخر ختم عند القيد 1,188')
          && text.includes('مش مختومين')
          && !document.body.hasAttribute('data-open-missing'),
        state: kind,
        gapOpen: text.includes('مش مختومين'),
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  A3broken: {
    page: 'audit',
    query: 'audit-broken',
    clicks: 'css=[data-audit-chain-check]',
    duplicates: { text: [], role: [] },
    assert: `(() => {
      const state = document.querySelector('[data-audit-chain-state]');
      const text = document.body.innerText;
      // THE VERDICT HANDS OVER WHAT IT NAMES. Every position it prints carries a control
      // that opens that entry; the card used to name 1,197 and give a reader no way to reach
      // it short of paging back with only a number to go by.
      const openers = Array.from(document.querySelectorAll('[data-audit-open-seq]')).map((b) => b.getAttribute('data-audit-open-seq'));
      return {
        ok: !!state && state.getAttribute('data-audit-chain-state') === 'broken'
          && text.includes(window.say('audit.chain_broken')) && text.includes('1,197')
          && openers.includes('1197') && openers.includes('1201')
          && !document.body.hasAttribute('data-open-missing'),
        state: state ? state.getAttribute('data-audit-chain-state') : null,
        broken: text.includes(window.say('audit.chain_broken')),
        openers,
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  // The verdict's own control, pressed: the list narrows to the entry the card named, and the
  // filter chip says which one is being shown. This is the frame that proves the fix.
  A7reach: {
    page: 'audit',
    query: 'audit-broken',
    clicks:
      'css=[data-audit-chain-check];css=[data-audit-open-seq];css=[data-audit-details-toggle]',
    duplicates: { text: [], role: [] },
    assert: `(() => {
      const text = document.body.innerText;
      const rows = document.querySelectorAll('[data-audit-row]').length;
      const seq = document.querySelector('[data-audit-sentence]');
      const chip = document.querySelector('[data-audit-seq-chip]');
      return {
        ok: rows === 1
          && !!chip && (chip.textContent || '').includes('1,197')
          && !!seq && (seq.textContent || '').includes('1,197')
          && !document.body.hasAttribute('data-open-missing'),
        rows,
        chip: chip ? (chip.textContent || '').trim() : null,
        seq: seq ? (seq.textContent || '').trim() : null,
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  // THE SHEET, SCROLLED. The pinned time column is a claim about motion, and a still at the
  // sheet's right edge cannot carry it: the drive records the x of the pinned cell and of an
  // ordinary cell before scrolling, and this assertion compares them after. It fails if the
  // sheet did not move, so a class name cannot stand in for the behaviour.
  A9scrolled: {
    page: 'audit',
    query: 'audit-scrolled',
    // THE DRIVE FIRES AT 1,600ms AND THE DEFAULT SETTLE IS 1,500. The state was judged before the
    // scroll it exists to prove had run, so it read "the drive did not run" on a page that was
    // about to run it. The state asks for its own beat instead of the harness guessing.
    settle_ms: '3500',
    duplicates: { text: [], role: [] },
    // THE CLAIM IS THE PAIRING, NOT THE FREEZE ON ITS OWN. At 390 the sheet scrolls sideways under
    // a pinned time column, and the column is pinned so that WHEN and HOW MUCH are on screen
    // together. So: the sheet really scrolled, the pinned cell did not move, the pinned cell
    // carries the money with its unit, the amount column is not printed a second time, and the
    // pinned cell is inside the viewport - a frame that cannot show the sheet is not a frame of
    // this claim.
    assert: `(() => {
      const raw = document.body.getAttribute('data-scroll-before');
      const after = document.body.getAttribute('data-scroll-after');
      const pinned = document.querySelector('[data-audit-time]');
      const pinnedAmount = document.querySelector('[data-audit-amount-pinned]');
      const columnAmount = document.querySelector('[data-audit-amount]');
      const grid = document.querySelector('[data-audit-grid]');
      const box = grid ? grid.parentElement : null;
      if (!raw || !after || !pinned || !box) {
        return { ok: false, reason: 'the drive did not run', raw, after };
      }
      const before = JSON.parse(raw);
      const moved = JSON.parse(after);
      const pinnedBox = pinned.getBoundingClientRect();
      const columnBox = columnAmount ? columnAmount.getBoundingClientRect() : null;
      // THE SLOT THE MONEY RIDES IN IS A PROPERTY OF THE ARM, NOT OF THE SCREEN. Above sm the amount
      // has its own column and the pinned cell carries the time alone; at 390 the column is gone and
      // the pinned cell carries both. The old assertion required the narrow shape at every width, so
      // it refused the desktop frame for being the desktop. What holds at every width is that the
      // money is printed ONCE, with its unit, in whichever slot the arm uses.
      const shown = (el) => {
        if (!el) return false;
        const b = el.getBoundingClientRect();
        return b.width > 0 && b.height > 0;
      };
      const columnShown = shown(columnAmount);
      const pinnedAmountShown = shown(pinnedAmount);
      const pinnedMoneyText = pinnedAmountShown ? (pinnedAmount.textContent || '').trim() : '';
      const columnMoneyText = columnShown ? (columnAmount.textContent || '').trim() : '';
      const moneyText = pinnedMoneyText || columnMoneyText;
      const money = /ج\\.م/.test(moneyText);
      const printedOnce = pinnedAmountShown !== columnShown;
      const onScreen = pinnedBox.top >= 0 && pinnedBox.bottom <= window.innerHeight;
      return {
        // A SHEET THAT FITS HAS NOTHING TO SCROLL, AND THAT IS NOT A FAILED CLAIM. Measured at
        // 1440: the seven columns fit the card, maxScroll is 0, and the old assertion refused the
        // frame for not moving. Where the sheet does overflow, the motion and the pinned column
        // are both required; where it does not, the frame says so in its own field.
        ok: (moved.max > 50
            ? Math.abs(moved.left) > 50 && Math.round(pinnedBox.left) === before.time
            : true)
          && printedOnce && money && onScreen
          && !document.body.hasAttribute('data-open-missing'),
        sheetFits: moved.max <= 50,
        scrolledBy: moved.left, maxScroll: moved.max,
        pinnedBefore: before.time, pinnedAfter: Math.round(pinnedBox.left),
        moneySlot: pinnedAmountShown ? 'pinned' : columnShown ? 'column' : 'none',
        moneyText: moneyText.slice(0, 20),
        columnAmountVisible: columnShown, pinnedOnScreen: onScreen,
      };
    })()`,
  },
  // The evidence block behind «التفاصيل»: the metadata and the source address, which no
  // earlier frame carried because every one of them was shot with the disclosure closed.
  A8details: {
    page: 'audit',
    duplicates: { text: [], role: [] },
    query: '',
    clicks: 'css=[data-audit-details-toggle]',
    // THE BLOCK IS READ, NOT JUST FOUND. This assertion used to record that the disclosure opened
    // and that the click landed - two facts about the frame, none about the panel - so the panel
    // printed a stored metadata key in the label position (discount_amount 37.50 among seven
    // Arabic labels) and an amount with no unit, and this returned ok. What it now asserts:
    //   1. no stored identifier anywhere in the block except inside a literal island;
    //   2. every label is the product's words - no snake_case in a label;
    //   3. every money line carries its unit, and the row above prints the same string, so the
    //      panel and the row cannot disagree about the amount or the currency;
    //   4. the facts the block exists for are on screen: the source address, the invoice number,
    //      the discount, the total.
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const dl = document.querySelector('[data-audit-grid] dl');
      if (!dl) {
        return { ok: false, reason: 'the details block did not open', detailsOpen: false, clickMissed: document.body.hasAttribute('data-open-missing') };
      }
      // THE POPULATION IS THE BLOCK, NOT THE DEFINITION LIST INSIDE IT. The sentence above the dl and
      // the whole recorded reason below it are siblings in the same colSpan cell, so reading the dl
      // alone left part of the block unread: a stored key printed in the sentence passed this
      // assertion on 2026-12-22 (planted, green - which is what a widening without a plant proves).
      //
      // THE SENTENCE TO CARRY FORWARD IS NOT "this check was scoped wrong". It is: THE CHECK AND THE
      // DEFECT WERE IN DIFFERENT ELEMENTS OF ONE CELL. The block is one td; the assert read the element
      // inside it that looked like the block (the definition list) and the defect lived in its siblings.
      // So the next person widening this reads the CELL - the element the reader sees as the block - and
      // not the element the previous assertion happened to start from. The same shape is waiting in every
      // other panel built as a dl beside a sentence.
      const sweepOf = ${rawIdentifierSweep.toString()};
      const block = dl.closest('td') || dl;
      const raw = sweepOf(block).hits;
      // AND THE SHEET, ON THE ONE FRAME WHERE THE EXPANSION IS OPEN. The sheet sweep lives in A1pop,
      // whose frame has the disclosure closed, so a raw key in the expansion was outside both
      // populations. Here the block is in the document, so the sheet population reaches it.
      const rawSheet = sweepOf(document.querySelector('[data-audit-grid]')).hits;
      const labels = Array.from(dl.querySelectorAll('dt')).map((el) => (el.textContent || '').trim());
      const rawLabels = labels.filter((label) => /[a-z][a-z0-9]*(?:_[a-z0-9]+)+/.test(label));
      // A CURRENCY CODE WHERE THE PRODUCT HAS A SYMBOL IS THE SAME DEFECT AS A STORED KEY IN A
      // LABEL. The panel printed «العملة EGP» beside two amounts reading «37.50 ج.م»: one
      // currency, two languages, and the reader shown the stored code. The codes below are the
      // ones format.ts carries a symbol for in the frame's locale; a value that IS one of them
      // means the symbol table was not used. A code with no symbol is allowed to print as itself
      // in a literal island - that is the product saying "this is a stored code".
      const ISO_WITH_SYMBOL = ['EGP', 'SAR', 'AED', 'KWD', 'QAR', 'OMR', 'BHD', 'JOD', 'USD', 'EUR', 'GBP'];
      const values = Array.from(dl.querySelectorAll('dd')).map((el) => (el.textContent || '').trim());
      // THE TOTAL'S LABEL SAYS WHICH TOTAL, AND THE QUOTATION IS NOT TOUCHED. The panel prints the
      // recorded total while the reason above it quotes the figure the person wrote («...على إجمالي
      // 375 ج.م»), so one bare word was doing two jobs: 375 in the sentence, 337.50 in the field.
      // The label now says «الإجمالي المسجّل» and the sentence keeps its own words - this asserts
      // both halves, because the fix was a label and never a rewrite of metadata.reason. The match
      // is a prefix rather than the exact string so the next wording change does not fail the state
      // for copy, while the bare ambiguous word still does.
      const totalLabel = labels.find((label) => label.startsWith(window.say('reports.total'))) || null;
      const bareCodes = values.filter((value) => ISO_WITH_SYMBOL.includes(value));
      const money = Array.from(dl.querySelectorAll('[data-audit-meta-value]')).map((el) => (el.textContent || '').trim());
      const moneyWithUnit = money.filter((value) => /ج\\.م/.test(value));
      // THE BLOCK IS THE EXPANSION, NOT THE DEFINITION LIST. The sentence and the whole reason are
      // siblings of the dl inside the same colSpan cell, so reading the dl alone missed the very
      // quotation this assertion exists to protect and failed a panel that was correct.
      const blockText = block.innerText || '';
      // THE ROW ABOVE, IN WHICHEVER SLOT THIS ARM USES: the amount has its own column above sm and
      // rides in the pinned time cell at 390. One of the two is visible at each width.
      const rowAmount = (vis('[data-audit-row] [data-audit-amount], [data-audit-row] [data-audit-amount-pinned]')[0] || { textContent: '' }).textContent.trim();
      return {
        ok: raw.length === 0 && rawSheet.length === 0 && rawLabels.length === 0
          && labels.includes('الخصم') && labels.includes(window.say('audit.entity_type'))
          && !!totalLabel && totalLabel !== window.say('reports.total')
          && blockText.includes('إجمالي 375')
          && blockText.includes('192.168.1.24') && blockText.includes('رقم الفاتورة')
          && money.length >= 2 && moneyWithUnit.length === money.length
          && blockText.includes('37.50') && blockText.includes('337.50')
          && rowAmount !== '' && money.includes(rowAmount)
          && bareCodes.length === 0 && values.includes('ج.م')
          && !document.body.hasAttribute('data-open-missing'),
        detailsOpen: true,
        raw, rawSheet, rawLabels, labels, money, moneyWithUnit: moneyWithUnit.length, rowAmount,
        bareCodes, currencyShown: values.includes('ج.م'), totalLabel,
        quotationIntact: blockText.includes('إجمالي 375'),
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  // A LONG DAY, SCROLLED INSIDE main. The sheet has its own scroll box, so a reader who scrolls the
  // page instead loses the header and the tiles - and nothing had photographed that view. The claim
  // is not "it looks fine": it is that the page really scrolled, the header is off screen, the rows
  // are still there, and the pinned time column is still inside the viewport.
  A10longday: {
    page: 'audit',
    query: 'audit-longday',
    scroll: '900',
    duplicates: { text: [], role: [] },
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const main = document.querySelector('main');
      const scrolled = main ? Math.round(main.scrollTop) : 0;
      const header = document.querySelector('h1');
      const headerBox = header ? header.getBoundingClientRect() : null;
      const headerOffScreen = !!headerBox && headerBox.bottom < 0;
      const rows = vis('[data-audit-row]');
      const pinned = vis('[data-audit-time]');
      const pinnedOnScreen = pinned.some((el) => { const b = el.getBoundingClientRect(); return b.top >= 0 && b.bottom <= window.innerHeight; });
      return {
        ok: scrolled > 100 && headerOffScreen && rows.length >= 4 && pinnedOnScreen
          && !document.body.hasAttribute('data-open-missing'),
        scrolled, headerOffScreen, rowsOnScreen: rows.length, pinnedOnScreen,
      };
    })()`,
  },

  // THE READ THAT FAILED. The one state the pack could not speak to, and the one the shared primitive
  // changed under: its four `//` lines were JSX children and every failed list in the product printed
  // them above the retry, and its sentence carried no live region. So this frame has to prove three
  // things at once - the failure is SAID, the retry is offered, and neither the empty sentence nor the
  // comment lines are on screen. A failed read that says «لا توجد قيود في هذه الفترة» is the worst lie
  // this screen can tell: the reader concludes the pharmacy has no history in the window.
  // THE CHECK THAT COULD NOT RUN. `audit.chain_check_failed` has been in the dictionary since the
  // chain card was built and no frame had ever rendered it: the pack carried the ledger READ failing
  // and never the VERDICT failing, which is the same shape as the failure row that hid on /setup. A
  // check that cannot run must not leave the card looking clean - the sentence says the check failed
  // and says that is not the same as a chain that holds, and the control has to come back so the
  // reader can try again rather than sit disabled on «جارٍ الفحص…» for ever.
  A12checkfail: {
    page: 'audit',
    error: '/api/v1/audit/integrity',
    clicks: 'css=[data-audit-chain-check]',
    assert: `(() => {
      const text = document.body.innerText || '';
      const said = text.includes('تعذّر فحص السلسلة');
      const notClean = !text.includes(window.say('audit.chain_intact')) && !text.includes('اتفحص');
      const button = document.querySelector('[data-audit-chain-check]');
      const label = button ? (button.textContent || '').trim() : '';
      // THE CONTROL COMES BACK. A check that failed while leaving its button disabled is a screen
      // that has given up quietly, and the sentence above it is the only sign.
      const offered = !!button && !button.disabled && label.includes(window.say('audit.chain_check'));
      const stuck = label.includes('جارٍ الفحص');
      const verdicts = document.querySelectorAll('[data-audit-chain-state]').length;
      return {
        ok: said && notClean && offered && !stuck && verdicts === 0
          && !document.body.hasAttribute('data-open-missing'),
        said, notClean, offered, stuck, verdicts, label,
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },
  // THE EXPORT THAT WAS NOT RECORDED. The screen refuses to hand out a file the ledger will not
  // record - a copy of the record in somebody's hands that the record does not mention is exactly
  // the gap the ledger exists to close - so the failure has one sentence and it has to be on
  // screen, beside the control that failed, with the list still readable underneath.
  A13exportfail: {
    page: 'audit',
    error: '/api/v1/audit/log/export',
    clicks: 'css=[data-audit-export]',
    assert: `(() => {
      const text = document.body.innerText || '';
      const said = text.includes(window.say('audit.export_failed'));
      const panel = document.querySelector('[data-audit-export-error]');
      const rows = document.querySelectorAll('[data-audit-row]').length;
      const button = document.querySelector('[data-audit-export]');
      const offered = !!button && !button.disabled;
      // NOTHING CLAIMS THE EXPORT HAPPENED. The other two sentences in this family say the export
      // was recorded; on this arm neither may appear.
      const claimsRecorded = text.includes('التصدير مسجّل') || text.includes(window.say('audit.export_not_recorded'));
      return {
        ok: said && !!panel && rows > 0 && offered && !claimsRecorded
          && !document.body.hasAttribute('data-open-missing'),
        said, panel: !!panel, rows, offered, claimsRecorded,
        clickMissed: document.body.hasAttribute('data-open-missing'),
      };
    })()`,
  },

  A11failed: {
    page: 'audit',
    error: '/api/v1/audit/log',
    assert: `(() => {
      const text = document.body.innerText || '';
      const said = text.includes(window.say('audit.error'));
      const retry = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').includes(window.say('audit.retry')));
      const emptyLie = text.includes(window.say('audit.empty_title')) || text.includes(window.say('audit.empty_filtered'));
      const rows = document.querySelectorAll('[data-audit-row]').length;
      // THE SENTENCE IS THE LIVE REGION, not the panel: role=alert on the wrapper would announce the
      // retry control's label too, which is a different fact.
      const alert = document.querySelector('[role="alert"]');
      const alertText = alert ? (alert.textContent || '').trim() : '';
      // THE PRIMITIVE'S COMMENT LINES ARE NOT COPY. They were written as slash-slash in a children
      // position, so JSX read them as literal text. A frame carrying them is a frame of the old primitive.
      const leakedComment = /FLOOR FOLLOWS THE FINGER|max-sm:h-11|C2-2|C2-4/.test(text);
      // WHERE THE PANEL SITS IS PART OF THE FIX, so it is asserted and not left to the eye. The
      // failure used to be the LAST block on the page, after the filters, the totals and the chain
      // card: at 390 the sentence began around y745 and the retry's box crossed the bottom edge
      // (y807..851 in an 844 viewport). Now it is drawn under the title, above the chain card, and
      // the retry is wholly inside the viewport at rest. A run that puts it back fails here.
      const panel = document.querySelector('[data-audit-failed]');
      const chainBtn = document.querySelector('[data-audit-chain-check]');
      const panelBox = panel ? panel.getBoundingClientRect() : null;
      const chainBox = chainBtn ? chainBtn.getBoundingClientRect() : null;
      const aboveChain = !!(panelBox && chainBox) && panelBox.top < chainBox.top;
      const retryEl = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').includes(window.say('audit.retry')));
      const retryBox = retryEl ? retryEl.getBoundingClientRect() : null;
      const retryOnScreen = !!retryBox && retryBox.top >= 0 && retryBox.bottom <= window.innerHeight;
      return {
        ok: said && retry && !emptyLie && rows === 0 && !!alert
          && alertText.includes(window.say('audit.error')) && !leakedComment
          && !!panel && aboveChain && retryOnScreen,
        said, retry, emptyLie, rows, alert: !!alert, alertText, leakedComment,
        panel: !!panel, aboveChain, retryOnScreen,
        panelTop: panelBox ? Math.round(panelBox.top) : null,
        retryBottom: retryBox ? Math.round(retryBox.bottom) : null,
      };
    })()`,
  },
};
