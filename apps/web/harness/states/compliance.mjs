import { visibleAssertion, OV_DUPLICATES, AUDIT_SHEET_DUPLICATES } from './_shared.mjs';

export const complianceStates = {
  CSloading: {
    page: 'compliance',
    // The banner sits above whichever tab is open. On this harness the variance tab is the one the
    // default role may see, so it is the tab under the banner - and its filter label and column heading
    // both say «الدواء», the repetition the OV states declare for the same reason.
    tab: 'variances',
    duplicates: OV_DUPLICATES,
    query: 'compliance-services-loading',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const loading = vis('[data-compliance-services="loading"]');
      const unreadable = vis('[data-compliance-services="unreadable"]');
      const absent = vis('[data-compliance-services="absent"]');
      const text = loading.length ? (loading[0].textContent || '').replace(/\s+/g, ' ').trim() : '';
      return { ok: loading.length === 1 && onScreen(loading[0]) && unreadable.length === 0 && absent.length === 0 && text.indexOf('جارٍ') !== -1, loading: loading.length, onScreen: loading.length ? onScreen(loading[0]) : false, unreadable: unreadable.length, absent: absent.length, text: text.slice(0, 80) };
    })()`,
  },
  CSunreadable: {
    page: 'compliance',
    // The banner sits above whichever tab is open. On this harness the variance tab is the one the
    // default role may see, so it is the tab under the banner - and its filter label and column heading
    // both say «الدواء», the repetition the OV states declare for the same reason.
    tab: 'variances',
    duplicates: OV_DUPLICATES,
    query: 'compliance-services-error',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const strip = vis('[data-compliance-services="unreadable"]');
      const loading = vis('[data-compliance-services="loading"]');
      const absent = vis('[data-compliance-services="absent"]');
      const retry = strip.length ? Array.from(strip[0].querySelectorAll('button')).find((b) => (b.textContent || '').trim().length > 0) : null;
      const text = strip.length ? (strip[0].textContent || '').replace(/\s+/g, ' ').trim() : '';
      return { ok: strip.length === 1 && onScreen(strip[0]) && loading.length === 0 && absent.length === 0 && !!retry && retry.getBoundingClientRect().height >= 44 && text.indexOf('تعذّر') !== -1, strip: strip.length, onScreen: strip.length ? onScreen(strip[0]) : false, retryHeight: retry ? Math.round(retry.getBoundingClientRect().height) : null, text: text.slice(0, 100) };
    })()`,
  },
  CSabsent: {
    page: 'compliance',
    // The banner sits above whichever tab is open. On this harness the variance tab is the one the
    // default role may see, so it is the tab under the banner - and its filter label and column heading
    // both say «الدواء», the repetition the OV states declare for the same reason.
    tab: 'variances',
    duplicates: OV_DUPLICATES,
    query: 'compliance-services-absent',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const strip = vis('[data-compliance-services="absent"]');
      const loading = vis('[data-compliance-services="loading"]');
      const unreadable = vis('[data-compliance-services="unreadable"]');
      const text = strip.length ? (strip[0].textContent || '').replace(/\s+/g, ' ').trim() : '';
      return { ok: strip.length === 1 && onScreen(strip[0]) && loading.length === 0 && unreadable.length === 0 && text.indexOf('غيابها') !== -1, strip: strip.length, onScreen: strip.length ? onScreen(strip[0]) : false, text: text.slice(0, 110) };
    })()`,
  },
  OVdefault: {
    page: 'compliance',
    tab: 'variances',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const summary = vis('[data-ov-summary]');
      const moneyHidden = vis('[data-ov-money-hidden]');
      return { ok: rows.length + cards.length === 3 && summary.length === 1 && moneyHidden.length === 0, rows: rows.length, cards: cards.length, summary: summary.length, moneyHidden: moneyHidden.length, text: summary.length ? summary[0].textContent.replace(/\\s+/g, ' ').trim().slice(0, 120) : '' };
    })()`,
  },
  OVempty: {
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-empty',
    scroll: 'target:empty',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const empty = vis('[data-ov-empty]');
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      return { ok: empty.length === 1 && onScreen(empty[0]) && rows.length === 0 && cards.length === 0, empty: empty.length, emptyOnScreen: empty.length ? onScreen(empty[0]) : false, rows: rows.length, cards: cards.length };
    })()`,
  },
  OVloading: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-loading',
    scroll: 'target:loading',
    // A NEGATIVE ASSERTION IS NOT A LOADING STATE. Until 2026-12-19 this asked only that there were no
    // rows, no empty message and no error - which a blank panel satisfies, and which is exactly what the
    // generic reports handler produced while this state was being declared blocked. The spinner now
    // carries its own hook, so the assertion says the page is WAITING rather than says nothing is wrong.
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const loading = vis('[data-ov-loading]');
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const empty = vis('[data-ov-empty]');
      const error = vis('[data-ov-error]');
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const shown = loading.filter(onScreen).length;
      return { ok: loading.length === 1 && shown === 1 && rows.length === 0 && cards.length === 0 && empty.length === 0 && error.length === 0, loading: loading.length, onScreen: shown, rows: rows.length, cards: cards.length, empty: empty.length, error: error.length };
    })()`,
  },
  OVerror: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-error',
    scroll: 'target:error',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const error = vis('[data-ov-error]');
      const retry = vis('button').find((b) => /إعادة المحاولة/.test(b.textContent || ''));
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      return { ok: error.length === 1 && !!retry && error.every(onScreen) && onScreen(retry), error: error.length, retry: !!retry, retryOnScreen: !!retry && onScreen(retry), text: error.length ? error[0].textContent.trim().slice(0, 80) : '' };
    })()`,
  },
  OVmany: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-many',
    scroll: 'target:pager',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const pager = vis('[data-ov-pager]');
      const text = pager.length ? pager[0].textContent.replace(/\\s+/g, ' ').trim() : '';
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      // THE ARITHMETIC IS PART OF THE ASSERTION. A frame that proves it rendered and not that its
      // numbers add up leaves every round's arithmetic to a seat, by hand, forever.
      const factEls = Array.from(document.querySelectorAll('[data-ov-facts], [data-ov-card]')).filter((el) => {
        const b = el.getBoundingClientRect();
        return b.width > 0 && b.height > 0;
      });
      const num = (el, k) => {
        const v = el.getAttribute('data-' + k) ?? el.getAttribute('data-ov-' + k);
        return v === null || v === '' ? null : Number(v);
      };
      const rowBad = factEls.filter((el) => {
        const out = num(el, 'out');
        const value = num(el, 'value');
        const cost = el.getAttribute('data-cost') ?? el.getAttribute('data-ov-cost');
        const unit = num(el, 'unit-cost');
        if (out === null || value === null || unit === null || cost === 'none') return false;
        return Math.abs(value - out * unit) > 0.005;
      });
      const sumOut = factEls.reduce((n, el) => n + (num(el, 'out') ?? 0), 0);
      const sumVal = factEls.reduce((n, el) => n + (num(el, 'value') ?? 0), 0);
      const summaryEl = document.querySelector('[data-ov-summary]');
      const coversAll = summaryEl && summaryEl.getAttribute('data-ov-covers-all') === 'true';
      const summaryOut = summaryEl ? Number(summaryEl.getAttribute('data-ov-summary-outstanding')) : null;
      const summaryVal = summaryEl ? Number(summaryEl.getAttribute('data-ov-summary-value')) : null;
      const totalsOk = !coversAll || (Math.abs(sumOut - (summaryOut ?? 0)) < 0.005 && (summaryVal === null || Math.abs(sumVal - summaryVal) < 0.005));
      const arithmetic = { rows: factEls.length, rowBad: rowBad.length, sumOut, sumVal, summaryOut, summaryVal, coversAll, totalsOk };
      return { ok: rows.length + cards.length === 25 && text.includes('26') && pager.length === 1 && pager.every(onScreen) && rowBad.length === 0 && totalsOk, arithmetic, rows: rows.length, cards: cards.length, pager: text.slice(0, 90), pagerOnScreen: pager.length ? onScreen(pager[0]) : false };
    })()`,
  },
  // PAGE TWO IS A DIFFERENT CLAIM FROM THE PAGER. OVmany proves the pager renders and names the right
  // range; it does not prove the second page LOADS, because nothing clicked it. This state clicks التالي
  // and asserts the 26th row alone with a range starting at 26 and a disabled next - so a pager that
  // renders correctly and a request that ignores `skip` are two different pictures, and this is the second.
  // THE SUMMARY IN VIEW, WHICH IS THE ONLY WAY TO READ THE QUALIFIER. The money total and the sentence
  // that says what it cannot price sit at the top of the panel; on a narrow frame of the pager they are
  // five screens above it. This state scrolls to the summary itself and requires it on screen.
  // THE WHOLE SET ON ONE PAGE. Every other money state pages 26 rows 25 at a time, so `coversAll` has
  // always been false and the summary-equals-its-cells half of the assertion has never executed - the
  // guard against a total that silently excludes part of its set had never been run. This state holds all
  // 26, including the uncosted rows, so both halves run and the qualifier's counted form is photographed.
  OVwholeSet: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-all',
    scroll: 'target:summary',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const summary = vis('[data-ov-summary]');
      const qualifier = vis('[data-ov-uncosted]');
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const factEls = Array.from(document.querySelectorAll('[data-ov-facts], [data-ov-card]')).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const num = (el, k) => { const v = el.getAttribute('data-' + k) ?? el.getAttribute('data-ov-' + k); return v === null || v === '' ? null : Number(v); };
      const rowBad = factEls.filter((el) => {
        const out = num(el, 'out'); const value = num(el, 'value');
        const cost = el.getAttribute('data-cost') ?? el.getAttribute('data-ov-cost');
        const unit = num(el, 'unit-cost');
        if (out === null || value === null || unit === null || cost === 'none') return false;
        return Math.abs(value - out * unit) > 0.005;
      });
      const sumOut = factEls.reduce((n, el) => n + (num(el, 'out') ?? 0), 0);
      const sumVal = factEls.reduce((n, el) => n + (num(el, 'value') ?? 0), 0);
      const el = summary[0];
      const coversAll = el && el.getAttribute('data-ov-covers-all') === 'true';
      const summaryOut = el ? Number(el.getAttribute('data-ov-summary-outstanding')) : null;
      const summaryVal = el ? Number(el.getAttribute('data-ov-summary-value')) : null;
      const totalsOk = !!coversAll && Math.abs(sumOut - (summaryOut ?? -1)) < 0.005 && Math.abs(sumVal - (summaryVal ?? -1)) < 0.005;
      const counted = qualifier.length ? /[0-9]/.test(qualifier[0].textContent || '') : false;
      return { ok: rows.length + cards.length === 26 && rowBad.length === 0 && totalsOk && qualifier.length === 1 && counted && qualifier.every(onScreen) && summary.every(onScreen), arithmetic: { rows: factEls.length, rowBad: rowBad.length, sumOut, sumVal, summaryOut, summaryVal, coversAll, totalsOk }, qualifier: qualifier.length ? qualifier[0].textContent.trim() : null, counted, qualifierOnScreen: qualifier.length ? onScreen(qualifier[0]) : false };
    })()`,
  },
  OVmanySummary: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-many',
    scroll: 'target:summary',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const summary = vis('[data-ov-summary]');
      const qualifier = vis('[data-ov-uncosted]');
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      return { ok: summary.length === 1 && summary.every(onScreen) && qualifier.length === 1 && qualifier.every(onScreen), summaryOnScreen: summary.length ? onScreen(summary[0]) : false, qualifier: qualifier.length ? qualifier[0].textContent.trim() : null, qualifierOnScreen: qualifier.length ? onScreen(qualifier[0]) : false };
    })()`,
  },
  OVnegativeSummary: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-negative',
    scroll: 'target:summary',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const summary = vis('[data-ov-summary]');
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      return { ok: summary.length === 1 && summary.every(onScreen), summaryOnScreen: summary.length ? onScreen(summary[0]) : false };
    })()`,
  },
  // THE PIASER, PHOTOGRAPHED. Ten rows at 4.1650 - the one price the two conventions disagree on.
  // The old frame shows 4.16 a row under a 41.70 total (41.60 of cells); the new frame shows 4.17 a
  // row under the same 41.70. The assertion is the invariant itself, so on the old arithmetic it
  // would refuse to write - which is why the old side has its own state that asserts the defect is
  // present rather than pretending it passes.
  OVrounding: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-rounding',
    scroll: 'target:summary',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const s = vis('[data-ov-summary]')[0];
      const cells = Array.from(document.querySelectorAll('[data-ov-value]')).map((el) => Number(el.getAttribute('data-ov-value')));
      const sum = cells.reduce((n, v) => n + v, 0);
      const total = s ? Number(s.getAttribute('data-ov-summary-value')) : null;
      return { ok: cells.length === 10 && cells.every((v) => v === 4.17) && Math.abs(total - 41.70) < 0.005 && Math.abs(total - sum) < 0.005, cells: cells.slice(0, 2), sum: Number(sum.toFixed(2)), total };
    })()`,
  },
  OVroundingOld: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-rounding',
    scroll: 'target:summary',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const s = vis('[data-ov-summary]')[0];
      const cells = Array.from(document.querySelectorAll('[data-ov-value]')).map((el) => Number(el.getAttribute('data-ov-value')));
      const sum = cells.reduce((n, v) => n + v, 0);
      const total = s ? Number(s.getAttribute('data-ov-summary-value')) : null;
      return { ok: cells.length === 10 && cells.every((v) => v === 4.16) && Math.abs(total - 41.70) < 0.005 && Math.abs(total - sum - 0.10) < 0.005, cells: cells.slice(0, 2), sum: Number(sum.toFixed(2)), total };
    })()`,
  },
  OVmany2: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-many',
    scroll: 'target:pager',
    clicks: 'text=التالي',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const pager = vis('[data-ov-pager]');
      const text = pager.length ? pager[0].textContent.replace(/\\s+/g, ' ').trim() : '';
      const next = vis('button').find((b) => (b.textContent || '').trim() === 'التالي');
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const drawnRows = [...rows, ...cards];
      // THE QUALIFICATION TRAVELS WITH THE TOTAL OR THE FRAME IS NOT EVIDENCE OF IT. Page two holds no
      // uncosted row, so a page-scoped caveat is absent here while the set-wide total above it prices
      // only the rows that carry a cost - which is exactly the defect this state exists to catch. The
      // count must be a real number over the set, not the generic sentence and not nothing.
      const caveat = vis('[data-ov-uncosted]');
      const caveatText = caveat.length ? (caveat[0].textContent || '').replace(/\\s+/g, ' ').trim() : '';
      const counted = /[0-9]/.test(caveatText) && caveatText.indexOf('وحدة بلا تكلفة غير محتسبة') !== -1;
      return { ok: rows.length + cards.length === 1 && /26/.test(text) && !!next && next.disabled === true && pager.length === 1 && pager.every(onScreen) && drawnRows.every(onScreen) && counted && caveat.every(onScreen), rows: rows.length, cards: cards.length, pager: text.slice(0, 90), nextDisabled: next ? next.disabled : null, pagerOnScreen: pager.length ? onScreen(pager[0]) : false, rowOnScreen: drawnRows.length ? onScreen(drawnRows[0]) : false, caveat: caveatText, counted };
    })()`,
  },
  // A NEGATIVE FIGURE INSIDE RIGHT-TO-LEFT TEXT IS THE ONE THING THE OTHER STATES CANNOT SHOW. The row
  // comes from a fixture the PRODUCT CANNOT PRODUCE (return_service.py refuses returning more units than
  // the line recorded as unbatched), and it exists to prove the isolation rather than argue it: the minus
  // is the FIRST character as written, no visible figure ends with one, and the cell computes direction ltr.
  OVnegative: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-negative',
    scroll: 'last',
    // The note travels inside the PNG's own text chunks, so the frame cannot be read as a product state
    // once it leaves this conversation.
    note: 'FIXTURE ROW THE PRODUCT CANNOT PRODUCE: returned > shortfall is refused by return_service.py:598-604 with a 409 under a row lock. This frame proves the negative figure is isolated in LTR, not that a pharmacy can reach it.',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const cells = vis('span[dir="ltr"]').map((c) => ({ el: c, t: c.textContent.trim() }));
      const minusFirst = cells.filter((c) => /^-\\d/.test(c.t));
      const trailing = cells.filter((c) => /\\d-$/.test(c.t));
      const dir = minusFirst.length ? getComputedStyle(minusFirst[0].el).direction : null;
      const onScreen = minusFirst.filter((c) => { const b = c.el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; });
      return { ok: rows.length + cards.length === 5 && minusFirst.length > 0 && onScreen.length > 0 && trailing.length === 0 && dir === 'ltr', rows: rows.length, cards: cards.length, minusFirst: minusFirst.map((c) => c.t).slice(0, 3), onScreen: onScreen.length, trailing: trailing.map((c) => c.t).slice(0, 3), dir };
    })()`,
  },
  // THE PHARMACIST'S READ AT 390. The top of this page at that width is the header, the tabs and the filter
  // card - no figures at all - so a narrow frame of the default state proves the screen exists and shows
  // nothing a person could act on. This state scrolls the first card into view and requires two of them on
  // screen, which is the frame where medicine, sale and shortfall are actually readable on a phone.
  OVcards: {
    page: 'compliance',
    tab: 'variances',
    scroll: 'rows',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const cards = vis('[data-ov-card]');
      const onScreen = cards.filter((c) => { const b = c.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; });
      const summary = vis('[data-ov-summary]');
      return { ok: cards.length === 3 && onScreen.length >= 2 && summary.length === 1, cards: cards.length, onScreen: onScreen.length, summary: summary.length };
    })()`,
  },
  // THE PERMISSION BOUNDARY AT ITS HARDEST: 25 rows, a pager, and no money anywhere. The 3-row state
  // proved the columns are absent; this one proves the screen still reads at a page boundary without
  // them and that the summary prints no figure it cannot back.
  // THE TOP OF A NO-MONEY LIST, WHICH NO STATE EVER FRAMED. Every money-gated state scrolled to the
  // pager, so the caption that explains the missing column was in frame only because it used to sit
  // under the list. A reader meets the boundary where the figures begin, so this state frames the
  // summary and asserts the explanation is on screen there, above the first card, with the money column
  // absent. An assertion that the sentence merely exists survives moving it anywhere.
  OVnomoneyTop: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-nomoney-many',
    scroll: 'target:summary',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const hidden = vis('[data-ov-money-hidden]');
      const summary = vis('[data-ov-summary]');
      const cards = vis('[data-ov-card]');
      const headers = Array.from(document.querySelectorAll('th')).map((th) => (th.textContent || '').trim());
      const moneyColumn = headers.some((h) => h.indexOf('قيمة المتبقي') !== -1);
      const firstCardTop = cards.length ? Math.round(cards[0].getBoundingClientRect().top) : null;
      const captionTop = hidden.length ? Math.round(hidden[0].getBoundingClientRect().top) : null;
      return { ok: hidden.length === 1 && onScreen(hidden[0]) && summary.length === 1 && onScreen(summary[0]) && cards.length === 25 && !moneyColumn && captionTop !== null && firstCardTop !== null && captionTop < firstCardTop, hidden: hidden.length, hiddenOnScreen: hidden.length ? onScreen(hidden[0]) : false, summaryOnScreen: summary.length ? onScreen(summary[0]) : false, cards: cards.length, moneyColumn, captionTop, firstCardTop };
    })()`,
  },
  // THE FIRST SCREEN AT 390, WHICH USED TO BE FILTERS AND NOTHING ELSE. The summary sat at y 979 of an
  // 844 viewport, so the narrow screen read as a form. The filter card is now a line that opens on
  // demand. A 390-ONLY STATE: above sm the form is open by design and the toggle is not drawn.
  OVnarrowFirstScreen: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-nomoney-many',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const summary = vis('[data-ov-summary]');
      const toggle = vis('[data-ov-filters-toggle]');
      const form = vis('#ov-filters form');
      const cards = vis('[data-ov-card]');
      return { ok: summary.length === 1 && onScreen(summary[0]) && toggle.length === 1 && onScreen(toggle[0]) && form.length === 0 && cards.length === 25, summary: summary.length, summaryOnScreen: summary.length ? onScreen(summary[0]) : false, summaryTop: summary.length ? Math.round(summary[0].getBoundingClientRect().top) : null, toggleOnScreen: toggle.length ? onScreen(toggle[0]) : false, formOpen: form.length, cards: cards.length };
    })()`,
  },
  OVnomoneyMany: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-nomoney-many',
    scroll: 'target:pager',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const pager = vis('[data-ov-pager]');
      const hidden = vis('[data-ov-money-hidden]');
      const summary = vis('[data-ov-summary]');
      const headers = Array.from(document.querySelectorAll('th')).map((th) => (th.textContent || '').trim());
      const moneyColumn = headers.some((h) => h.indexOf('قيمة المتبقي') !== -1);
      const moneyInSummary = summary.length ? (summary[0].textContent || '').indexOf('ج.م') !== -1 : false;
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      return { ok: rows.length + cards.length === 25 && pager.length === 1 && pager.every(onScreen) && hidden.length === 1 && !moneyColumn && !moneyInSummary, rows: rows.length, cards: cards.length, pagerOnScreen: pager.length ? onScreen(pager[0]) : false, hidden: hidden.length, moneyColumn, moneyInSummary, headers: headers.join('|') };
    })()`,
  },
  OVnomoney: {
    duplicates: OV_DUPLICATES,
    page: 'compliance',
    tab: 'variances',
    query: 'oversell-nomoney',
    scroll: 'target:card',
    assert: `(() => {
      const vis = (sel) => Array.from(document.querySelectorAll(sel)).filter((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const hidden = vis('[data-ov-money-hidden]');
      const rows = vis('tbody tr');
      const cards = vis('[data-ov-card]');
      const headers = Array.from(document.querySelectorAll('th')).map((th) => (th.textContent || '').trim());
      const moneyColumn = headers.some((h) => /قيمة المتبقي/.test(h));
      const onScreen = (el) => { const b = el.getBoundingClientRect(); return b.bottom > 0 && b.top < window.innerHeight; };
      const drawn = [...rows, ...cards];
      return { ok: hidden.length === 1 && drawn.length > 0 && drawn.some(onScreen) && !moneyColumn, hidden: hidden.length, rows: rows.length, cards: cards.length, onScreen: drawn.filter(onScreen).length, moneyColumn, headers: headers.join('|') };
    })()`,
  },

  // ============================ /roles ============================
  // The one screen in the product with no frame of any kind until tonight. Eight states, each with the
  // assertion that makes the frame evidence: the resting manager view, the same screen for a person who
  // may read roles and not edit them, an empty list, a failed read, a role nobody holds with its delete
  // confirmation open, a create the server refuses, the create form's own disabled state, and a read
  // that never answers. The shell duplicates «الرئيسية» on every screen (a breadcrumb and the open tab),
  // which is the shell lane's, not this screen's.

};
