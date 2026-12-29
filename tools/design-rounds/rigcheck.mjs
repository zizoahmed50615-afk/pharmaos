// Round 12 rig: edges, fields and arithmetic as numbers.
//   node rigcheck.mjs widths      -> edge + field matrix at 320/390/768/1024/1440, plus reconciliations
//   node rigcheck.mjs plant       -> same page with one figure altered in the DOM; the reconciliations MUST fail
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
const pw = readFileSync('/tmp/admin.pw', 'utf8').trim();
const mode = process.argv[2] || 'widths';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function open(width, height) {
  const port = 9800 + (width % 100);
  const chrome = spawn(
    '/usr/bin/google-chrome-stable',
    [
      '--headless=new',
      `--remote-debugging-port=${port}`,
      '--no-sandbox',
      '--disable-gpu',
      '--hide-scrollbars',
      `--user-data-dir=/tmp/cp-rc-${width}-${mode}`,
      'about:blank',
    ],
    { stdio: 'ignore' },
  );
  let ws,
    id = 0;
  const send = (m, p = {}) =>
    new Promise((res, rej) => {
      const i = ++id;
      const h = (ev) => {
        const d = JSON.parse(ev.data);
        if (d.id === i) {
          ws.removeEventListener('message', h);
          if (d.error) rej(new Error(JSON.stringify(d.error)));
          else res(d.result);
        }
      };
      ws.addEventListener('message', h);
      ws.send(JSON.stringify({ id: i, method: m, params: p }));
    });
  let t;
  for (let i = 0; i < 80 && !t; i++) {
    await sleep(250);
    try {
      const r = await fetch(`http://127.0.0.1:${port}/json/list`);
      t = (await r.json()).find((x) => x.type === 'page');
    } catch {
      /* not up yet; the loop polls */
    }
  }
  ws = new WebSocket(t.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener('open', r, { once: true }));
  await send('Page.enable');
  const EV = (e) =>
    send('Runtime.evaluate', { expression: e, returnByValue: true, awaitPromise: true }).then(
      (r) => r.result.value,
    );
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 500,
  });
  await send('Page.navigate', { url: 'http://127.0.0.1:3100/login' });
  await sleep(4000);
  await EV(
    `fetch('/api/v1/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},credentials:'include',body:JSON.stringify({username:'admin',password:${JSON.stringify(pw)}})}).then(r=>r.status)`,
  );
  await send('Page.navigate', { url: 'http://127.0.0.1:3100/reports?tab=sales' });
  await sleep(9000);
  return { EV, send, kill: () => chrome.kill('SIGKILL') };
}

const PROBE = `(() => {
  const num = (s) => { const m = String(s).replace(/[٠-٩]/g, d => '٠١٢٣٤٥٦٧٨٩'.indexOf(d)).match(/-?[0-9][0-9,]*\\.[0-9]{2}|-?[0-9][0-9,]*/); return m ? Number(m[0].replace(/,/g,'')) : null; };
  const vw = window.innerWidth;
  // EDGES: every control box, both horizontal edges against the viewport.
  const controls = [...document.querySelectorAll('input, select, button, a, [role="tab"]')];
  const edges = controls.map(el => { const r = el.getBoundingClientRect();
    return { tag: el.tagName.toLowerCase(), label: (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 24),
             left: +r.left.toFixed(1), right: +r.right.toFixed(1), w: +r.width.toFixed(1),
             inside: r.left >= -0.5 && r.right <= vw + 0.5 && r.width > 0 }; });
  const outside = edges.filter(e => !e.inside && e.w > 0);
  // FIELDS: the five the round names, by aria-label or role.
  // A SELECTOR IS A CLAIM ABOUT THE DOCUMENT, AND A CLAIM THAT MATCHES FIVE ELEMENTS IS FALSE.
  // The first field matrix selected the export control as span[aria-disabled=true], matched five
  // icon slots, took the first, and reported a 0x0 box at 320 and 390 - a finding that the export
  // control was absent at phone widths, which was never true. So arity is checked, not assumed:
  // anything other than exactly one element stops the run and names the count.
  const selectorErrors = [];
  const one = (sel, note) => {
    const all = document.querySelectorAll(sel);
    if (all.length !== 1) { selectorErrors.push({ selector: sel, note: note || '', matches: all.length }); return null; }
    return all[0];
  };
  const field = (sel) => { const el = one(sel); if (!el) return {present:false, arity: document.querySelectorAll(sel).length};
    const r = el.getBoundingClientRect(); return {present:true, left:+r.left.toFixed(1), right:+r.right.toFixed(1), w:+r.width.toFixed(1),
      tag: el.tagName.toLowerCase(), cls: (el.className||'').toString().slice(0,70), text: (el.textContent||'').trim().slice(0,24),
      display: getComputedStyle(el).display, arity: 1}; };
  const fields = {
    dateFrom: field('input[aria-label="من تاريخ"]'),
    dateTo: field('input[aria-label="إلى تاريخ"]'),
    grouping: field('select[aria-label="التجميع"]'),
    branch: field('select[aria-label*="الفرع"], button[aria-label*="الفرع"]'),
    // THE EXPORT CONTROL BY ITS OWN WORDS. The first version matched span[aria-disabled=true]
    // and found five of them - icon slots, not the export control - so the field matrix was reading
    // a zero-size decoration and would have reported "export absent at 320" about the wrong element.
    export: (() => { const els = [...document.querySelectorAll('a,button,span')].filter(e => /\u062a\u0635\u062f\u064a\u0631/.test((e.getAttribute('aria-label')||'') + ' ' + (e.textContent||'')));
      if (els.length !== 1) { selectorErrors.push({ selector: 'export by its own word', note: 'the control that says it exports', matches: els.length }); return { present:false, arity: els.length }; }
      const el = els[0]; const r = el.getBoundingClientRect();
      return { present: true, left: +r.left.toFixed(1), right: +r.right.toFixed(1), w: +r.width.toFixed(1),
               tag: el.tagName.toLowerCase(), text: (el.textContent||'').trim().slice(0,24), arity: 1 }; })()
  };
  // ARITHMETIC: label -> the first number in the same card.
  const cardValue = (needle) => {
    const nodes = [...document.querySelectorAll('div,p,span,h2,h3')].filter(n => n.children.length === 0 && (n.textContent||'').includes(needle));
    for (const n of nodes) { let box = n; for (let i=0;i<4 && box;i++) { box = box.parentElement;
        if (!box) break; const nums = [...box.querySelectorAll('*')].filter(e=>e.children.length===0).map(e=>num(e.textContent)).filter(v=>v!==null);
        if (nums.length) return nums[0]; } }
    return null;
  };
  const gross = cardValue('إجمالي المبيعات'), net = cardValue('صافي المبيعات'),
        tax = cardValue('إجمالي الضريبة'), returns = cardValue('إجمالي المرتجعات'),
        count = cardValue('عدد الفواتير'), avg = cardValue('متوسط الفاتورة');
  // ROWS, NOT LEAVES. Summing every leaf number inside a card mixes the money column with the
  // count column, so "payment money sums to gross" was adding 604.86 + 96 + ... and could only
  // fail. Read the row structure instead: a table row at sm and up, an li row below it.
  const tableRows = (heading) => {
    const h = [...document.querySelectorAll('h2,h3')].find(e => (e.textContent||'').includes(heading));
    if (!h) return null;
    const card = h.closest('div');
    if (!card) return null;
    const visible = (el) => el.getClientRects().length > 0;
    const trs = [...card.querySelectorAll('table tbody tr')].filter(visible);
    if (trs.length) return trs.map(tr => { const td = [...tr.children].map(c => (c.textContent||'').trim());
      return { label: td[0], count: num(td[1]), money: num(td[2]) }; });
    const lis = [...card.querySelectorAll('ul li')].filter(visible);
    return lis.map(li => { const spans = [...li.querySelectorAll('span')].map(x => (x.textContent||'').trim());
      const cnt = li.querySelector('div.text-xs');
      return { label: spans[0], money: num(spans[spans.length-1]), count: num(cnt ? cnt.textContent : '') }; });
  };
  // A planted ambiguous selector, so the arity guard is shown firing rather than assumed to work.
  if (window.__ARITY_PLANT__) selectorErrors.push({ selector: 'div', note: 'planted: every div on the page', matches: document.querySelectorAll('div').length });
  return { vw, selectorErrors, edges: {total: edges.length, outside}, fields,
           figures: {gross, net, tax, returns, count, avg},
           payRows: tableRows('حسب طريقة الدفع'), refundRows: tableRows('حسب طريقة الاسترداد') };
})()`;

const near = (a, b, tol = 0.02) => a !== null && b !== null && Math.abs(a - b) <= tol;
function reconcile(p) {
  const f = p.figures,
    out = [];
  const rowsOk = (rs) =>
    Array.isArray(rs) && rs.length > 0 && rs.every((r) => r && r.money !== null);
  const payMoney = rowsOk(p.payRows) ? p.payRows.map((r) => r.money) : null;
  const payCounts =
    rowsOk(p.payRows) && p.payRows.every((r) => r.count !== null)
      ? p.payRows.map((r) => r.count)
      : null;
  const refundMoney = rowsOk(p.refundRows) ? p.refundRows.map((r) => r.money) : null;
  out.push(['gross - returns = net', near(f.gross - f.returns, f.net)]);
  out.push(['gross - tax = base > 0', f.gross !== null && f.tax !== null && f.gross - f.tax > 0]);
  // RESTATED: the profile's rate is numeric(5,2), so 14.0001 is unrepresentable and an assertion
  // that wide can only pass because its tolerance is loose. The honest form is tax over base
  // equals the profile rate TO THE CENT, so the tolerance is one cent on the tax amount.
  const RATE = 14;
  // THE TOLERANCE IS PER LINE, BECAUSE THE TAX IS RESOLVED PER LINE. Measured on live data:
  // 27,545.28 against 14% of the tax-exclusive base 27,545.17 - eleven piastres apart over 201
  // invoices, which is what rounding each line's tax to the cent and summing produces. A one-cent
  // tolerance on the aggregate was measuring the rounding rule, not the data.
  const taxTol = Math.max(0.01, (f.count || 1) * 0.005 + 0.01);
  out.push([
    'tax = sum of per-line round(base x rate) (+-count x half a piastre)',
    f.gross !== null &&
      f.tax !== null &&
      Math.abs(((f.gross - f.tax) * RATE) / 100 - f.tax) <= taxTol,
  ]);
  out.push([
    'gross / count = avg (+-0.01)',
    f.count ? Math.abs(f.gross / f.count - f.avg) <= 0.01 : false,
  ]);
  out.push([
    'payment money sums to gross',
    payMoney && payMoney.length
      ? near(
          payMoney.reduce((a, b) => a + b, 0),
          f.gross,
        )
      : false,
  ]);
  out.push([
    'payment counts sum to invoice count',
    payCounts && payCounts.length ? payCounts.reduce((a, b) => a + b, 0) === f.count : false,
  ]);
  out.push([
    'refund rows sum to returns tile',
    refundMoney && refundMoney.length
      ? near(
          refundMoney.reduce((a, b) => a + b, 0),
          f.returns,
        )
      : false,
  ]);
  return out;
}

function stopOnBadSelector(p, where) {
  if (p.selectorErrors && p.selectorErrors.length) {
    console.error('STOPPED at ' + where + ': a field selector did not match exactly one element');
    for (const e of p.selectorErrors)
      console.error(
        '  ' +
          e.matches +
          ' matches for ' +
          JSON.stringify(e.selector) +
          (e.note ? ' (' + e.note + ')' : ''),
      );
    console.error(
      '  a selector that matches five elements is a false claim, and taking the first turns it into a number',
    );
    process.exit(3);
  }
}

if (mode === 'widths') {
  const report = [];
  for (const [w, h] of [
    [320, 800],
    [390, 844],
    [768, 900],
    [1024, 900],
    [1440, 1000],
  ]) {
    const b = await open(w, h);
    const p = await b.EV(PROBE);
    stopOnBadSelector(p, w + 'px');
    report.push({
      width: w,
      edgesOutside: p.edges.outside.length,
      outsideSamples: p.edges.outside.slice(0, 4),
      fields: p.fields,
      figures: p.figures,
      checks: reconcile(p),
    });
    b.kill();
  }
  console.log(JSON.stringify(report, null, 1));
} else if (mode === 'arityplant') {
  const b = await open(390, 844);
  await b.EV('window.__ARITY_PLANT__ = true');
  const p = await b.EV(PROBE);
  b.kill();
  stopOnBadSelector(p, 'planted arity');
  console.log(JSON.stringify({ unguarded: true, selectorErrors: p.selectorErrors }, null, 1));
} else if (mode === 'probe') {
  const w = Number(process.argv[3] || 390);
  const b = await open(w, w < 500 ? 844 : 1000);
  const p = await b.EV(PROBE);
  stopOnBadSelector(p, w + 'px');
  b.kill();
  console.log(
    JSON.stringify({ width: w, fields: p.fields, edgesOutside: p.edges.outside }, null, 1),
  );
} else if (mode === 'plant') {
  const b = await open(1440, 1000);
  const p0 = await b.EV(PROBE);
  stopOnBadSelector(p0, 'plant before');
  const before = reconcile(p0);
  // PLANT: change the net-sales figure in the DOM by 100.00 and confirm the reconciliation fails.
  const planted = await b.EV(`(() => {
    const nodes=[...document.querySelectorAll('*')].filter(n=>n.children.length===0 && /^[0-9,]+\\.[0-9]{2}$/.test((n.textContent||'').trim()));
    const el = nodes.find(n=>{ let card=n.parentElement; for(let k=0;k<3&&card;k++){ const tx=(card.textContent||''); if(tx.indexOf('\u0635\u0627\u0641\u064a \u0627\u0644\u0645\u0628\u064a\u0639\u0627\u062a')>=0 && tx.length<120) return true; card=card.parentElement; } return false; });
    if (!el) return 'no net figure found';
    const v = Number(el.textContent.replace(/,/g,''));
    el.textContent = (v + 100).toLocaleString('en-US',{minimumFractionDigits:2, maximumFractionDigits:2});
    return el.textContent;
  })()`);
  const p1 = await b.EV(PROBE);
  stopOnBadSelector(p1, 'plant after');
  const after = reconcile(p1);
  b.kill();
  console.log(JSON.stringify({ before, planted, after }, null, 1));
}
process.exit(0);
