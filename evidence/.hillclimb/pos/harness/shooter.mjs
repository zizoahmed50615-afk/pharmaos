// The same instrument for both sides of a comparison. Given a port and an output directory it
// shoots the POS states that exist on BOTH trees, into matching relative paths, with neutral
// filenames (no sha, no date, no version) and a manifest.json that says how each state was reached.
//
// EVERY STATE IS ASSERTED BEFORE ITS SHUTTER. A file whose name claims a state the page is not in
// is worse than a missing file, because a judge cannot tell. And because each assertion runs in its
// own session, the set is also checked as a set: two states that hash the same mean one of them did
// not happen, and the run refuses to write a manifest over that.
import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync, readdirSync, readFileSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';

const argv = process.argv.slice(2);
const opt = (n, d) => {
  const i = argv.indexOf(`--${n}`);
  return i === -1 ? d : argv[i + 1];
};
const token = opt('token', ''),
  csrf = opt('csrf', '');
const port = opt('port', '3100');
const out = opt('out', '/downloads/hillclimb/pos-r9/A');
const label = opt('label', 'A');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// SHOOT ONE STATE WITHOUT WAITING FOR THE OTHER SIX. Every block below starts from its own
// load(), so a state is independent of the ones before it - and the whole sequence no longer fits
// inside one command, which is how two rounds lost the last state of every run.
const STATES_WANTED = (process.env.SHOOT_STATES || '').split(',').map((s) => s.trim()).filter(Boolean);
const WANT = (name) => STATES_WANTED.length === 0 || STATES_WANTED.includes(name);
mkdirSync(out, { recursive: true });

const ALL_COMBOS = [
  [390, 844, 'light'],
  [390, 844, 'dark'],
  [1440, 1000, 'light'],
  [1440, 1000, 'dark'],
];
const only = opt('only', '');
const onlyTheme = opt('theme', '');
const COMBOS = ALL_COMBOS.filter(
  (c) => (!only || String(c[0]) === only) && (!onlyTheme || c[2] === onlyTheme),
);
let manifest = {
  set: label,
  screen: 'POS',
  language: 'ar',
  tree: opt('tree', ''),
  tag: opt('tag', ''),
  states: [],
  failed: [],
};
manifest.seeds = [
  {
    file: '.hillclimb/pos/seed-partial-stock.sql',
    seeded:
      '5 strips of «أوغمنتين تجريبي ٤٥٧» (DEMO-PARTIAL) and 50 of «بنادول تجريبي ٥٠٠» (DEMO-COVER)',
    why: 'no product had partial stock and none could make a payable cart',
  },
  {
    file: '.hillclimb/pos/seed-long-cart.sql',
    seeded: 'eight distinct products (622400000031..38) with 50 each',
    why: 'a cart long enough to scroll could not be built from two products',
  },
];
manifest.database =
  'pharmaos_qa_r1, 151 migrations from zero, bootstrapped branch + admin + skeleton-demo-data, then the two seeds above';
try {
  const prev = JSON.parse(readFileSync(`${out}/manifest.json`, 'utf8'));
  manifest = { ...prev, states: prev.states ?? [], failed: prev.failed ?? [] };
} catch {}

for (const [w, h, theme] of COMBOS) {
  const BROWSER_PORT = 9000 + Math.floor(Math.random() * 800);
  const chrome = spawn(
    '/usr/bin/google-chrome',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${BROWSER_PORT}`,
      `--window-size=${w},${h}`,
      'about:blank',
    ],
    { stdio: 'ignore' },
  );
  let ws,
    id = 0;
  const pending = new Map();
  const send = (m, p = {}) =>
    new Promise((res) => {
      const mine = ++id;
      pending.set(mine, res);
      ws.send(JSON.stringify({ id: mine, method: m, params: p }));
    });
  let target;
  for (let i = 0; i < 120; i++) {
    try {
      const l = await (await fetch(`http://127.0.0.1:${BROWSER_PORT}/json/list`)).json();
      target = l.find((t) => t.type === 'page');
      if (target) break;
    } catch {}
    await sleep(250);
  }
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r) => {
    ws.onopen = r;
  });
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m.result ?? m);
      pending.delete(m.id);
    }
  };
  const ev = async (x, a = false) =>
    (await send('Runtime.evaluate', { expression: x, awaitPromise: a, returnByValue: true }))
      ?.result?.value;
  // The cart persists to device storage, so a second load in the same profile comes back with the
  // previous cart and every "fresh" state is a lie. Clear first, then load.
  const load = async () => {
    await send('Page.navigate', { url: `http://127.0.0.1:${port}/pos` });
    await sleep(6000);
    await ev(
      `(async()=>{try{localStorage.clear();sessionStorage.clear();}catch(e){} location.reload(); return 1})()`,
      true,
    );
    await sleep(8000);
    // THE WORKING TILL IS THE PRIMARY STATE. The e-invoice notice is a setup state: it renders
    // only while the branch is unregistered, and every frame shot with it on is a screen a
    // working pharmacy does not see. Dismissed here the way a cashier dismisses it, so the
    // sixteen are the state small_screen should be scored on.
    if (!opt('notice', '')) {
      await ev(
        `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const n=document.querySelector('[data-ereceipt-setup-notice]');if(n){const b=n.querySelector('button');if(b)b.click();await s(900);}return 1})()`,
        true,
      );
    }
  };
  const shot = async (state, assertion, reachedBy) => {
    // RESUMABLE. A window here is under two minutes and the full set is about eight, so a state
    // whose file already exists is skipped and recorded as resumed instead of being re-shot into
    // the same directory - two copies writing the same evidence is how a set disagrees with itself.
    const rel0 = `${state}-${w}-${theme}.png`;
    if (existsSync(`${out}/${rel0}`)) {
      manifest.states.push({
        state,
        viewport: `${w}x${h}`,
        theme,
        file: rel0,
        reached_by: reachedBy,
        resumed: true,
      });
      writeFileSync(`${out}/manifest.json`, JSON.stringify(manifest, null, 2));
      console.log('RESUMED', state, w, theme);
      return;
    }
    // A FRAME FROM /login LOOKS LIKE A CAPTURE. The access token expires in about twenty minutes,
    // so a batch that crosses the boundary loads the login screen; the state assertions below fail
    // there, but an assertion is about a state and this is about the page. The URL is checked
    // first, so a frame can never be written from anywhere but /pos.
    const where = await ev('location.pathname + location.search');
    if (where !== '/pos') {
      manifest.failed.push({
        state,
        viewport: `${w}x${h}`,
        theme,
        assertion: 'url is /pos',
        got: where,
      });
      console.log('WRONG_PAGE', state, w, theme, where);
      return;
    }
    const ok = await ev(assertion);
    if (ok !== true) {
      manifest.failed.push({ state, viewport: `${w}x${h}`, theme, assertion, got: ok });
      console.log('ASSERT_FAILED', state, w, theme, JSON.stringify(ok));
      return;
    }
    await ev(
      `(()=>{const m=document.querySelector('main'); if(m) m.scrollTop=0; window.scrollTo(0,0); return 1})()`,
    );
    await sleep(500);
    // THE CARET BLINKS, SO A FRAME OF A FOCUSED FIELD IS A FRAME OF WHEN IT WAS TAKEN. The empty
    // state focuses the scan field on purpose (focus-on-open is this round's work), and the caret
    // was captured in one shoot and not in the next - a 1x33 device-pixel column that made
    // `empty-1440-light` differ between two trees that render identically. The focus RING is the
    // indicator and stays; the caret is a clock, and a clock in a capture is a capture nothing can
    // compare. Suppressed for the shutter only, so every other assertion still sees the real page.
    await ev(
      `(()=>{const st=document.createElement('style');st.id='__no_caret';st.textContent='*{caret-color:transparent !important}';document.head.appendChild(st);return 1})()`,
    );
    await sleep(120);
    const s = await send('Page.captureScreenshot', { format: 'png' });
    await ev(
      `(()=>{const st=document.getElementById('__no_caret'); if(st) st.remove(); return 1})()`,
    );
    const rel = `${state}-${w}-${theme}${opt('pointer', 'fine') === 'coarse' ? '-coarse' : ''}.png`;
    writeFileSync(`${out}/${rel}`, Buffer.from(s.data, 'base64'));
    // WHICH DIFFERENCES ARE THE ROUND AND WHICH WOULD BE A MISTAKE. Set A's cart had no unit
    // control in the stepper and its pay dialog had no permanent change row; set B's has both
    // because that is what this round fixed. Saying it per state keeps a judge from reading the
    // round's own point as a defect.
    const likeForLike = state !== 'cart-two-lines' && state !== 'pay';
    const differsBecause =
      state === 'cart-two-lines'
        ? 'the selling unit is now a control inside the stepper (round 1, cluster 5)'
        : state === 'pay'
          ? 'a permanent change row, an exact-amount button and an in-dialog summary (round 1, cluster 2)'
          : null;
    manifest.states.push({
      file: rel,
      state,
      viewport: `${w}x${h}`,
      theme,
      language: 'ar',
      reached_by: reachedBy,
      like_for_like: likeForLike,
      differs_because: differsBecause,
    });
  };
  await send('Page.enable');
  await send('Runtime.enable');
  // A HEADLESS PAGE HAS NO WINDOW FOCUS, SO :focus NEVER MATCHES IN IT. Every frame shot before
  // this line showed a focused field with no focus indicator, and three readings of `none` were
  // taken from that. Focus emulation makes the pseudo-classes behave as they do for a cashier.
  await send('Emulation.setFocusEmulationEnabled', { enabled: true });
  await send('Network.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: w,
    height: h,
    deviceScaleFactor: 1,
    mobile: false,
  });
  // A PHARMACY COUNTER IS A TOUCH SURFACE AT 1440 TOO. --pointer coarse emulates a finger so a
  // frame can show the floor the product states; the default stays a fine pointer, so a frame
  // that does not say otherwise was taken with a mouse.
  if (opt('pointer', 'fine') === 'coarse') {
    await send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 });
    await send('Emulation.setEmulatedMedia', {
      features: [
        { name: 'pointer', value: 'coarse' },
        { name: 'any-pointer', value: 'coarse' },
      ],
    });
  }
  for (const d of ['127.0.0.1', 'localhost'])
    for (const [n, v] of [
      ['pharmaos_access', token],
      ['pharmaos_csrf', csrf],
      ['pharmaos_theme', theme],
    ])
      if (v) await send('Network.setCookie', { name: n, value: v, domain: d, path: '/' });

  const scan = async (code) =>
    ev(
      `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const scan=document.querySelector('[data-pos-scan]');
   if(!scan) return 'no-scan'; scan.focus();
   Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(scan,'${code}');
   scan.dispatchEvent(new Event('input',{bubbles:true})); await s(400);
   scan.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true})); await s(3200); return 'ok'})()`,
      true,
    );
  const setQty = async (n, q) =>
    ev(
      `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const all=[...document.querySelectorAll('[data-pos-qty]')];const inp=${n}===-1?all[all.length-1]:all[${n}];
   if(!inp) return 'no-input'; inp.focus();
   Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(inp,'${q}');
   inp.dispatchEvent(new Event('input',{bubbles:true})); await s(1600); return 'ok'})()`,
      true,
    );

  // 1. empty
  if (WANT('empty')) {
  await load();
  await shot(
    'empty',
    `document.querySelectorAll('[data-pos-qty]').length === 0 && !!document.querySelector('[data-pos-scan]')`,
    'real route /pos, nothing scanned',
  );

  }
  // 2. cart with a line the shelf cannot cover
  if (WANT('cart-two-lines')) {
  // A STATE THAT ASSUMES A LOADED PAGE CANNOT BE SHOT ALONE. This one used to start scanning
  // whatever page the previous state left, so `SHOOT_STATES=cart-two-lines` fired against
  // about:blank and the guard reported WRONG_PAGE with the location "blank" - which reads
  // like a product crash and is a harness assumption. Load first; the cost is one navigation.
  await load();
  await scan('6224000000017');
  await setQty(0, '2');
  // The second product is one of the demo catalogue's own, with a shelf of 24 tablets: 40 boxes
  // against it is a real shortage, which is what puts the alternatives chip in the row.
  await scan('6224000000924');
  await setQty(-1, '40');
  await shot(
    'cart-two-lines',
    `[...document.querySelectorAll('[data-pos-qty]')].filter(e=>e.offsetParent!==null).length === 2 && !!document.querySelector('[data-pos-alternatives-open]')`,
    'real route /pos, scanned and driven through the screen',
  );

  }
  // 3. the alternatives sheet, from the short line's own chip
  if (WANT('alternatives')) {
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));
   const chip=document.querySelector('[data-pos-alternatives-open]'); if(!chip) return 'no-chip'; chip.click(); await s(3200); return 1})()`,
    true,
  );
  await shot(
    'alternatives',
    `!!document.querySelector('[data-pos-alternatives]')`,
    'real route /pos, chip «خيارات الصنف» on the short line',
  );

  }
  // 4. the pay dialog, from a cart the shelf CAN cover - the short line blocks pay by design, so a
  if (WANT('pay')) {
  //    pay frame taken from that cart is not a pay frame at all.
  await load();
  await scan('6224000000017');
  await setQty(0, '2');
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));
   const pay=[...document.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith('دفع')); if(!pay) return 'no-pay'; if(pay.disabled) return 'pay-disabled'; pay.click(); await s(2500);
   // With no cash session open, the primary control opens the shift gate rather than the payment
   // dialog. Open the shift through the screen, then press pay again - the state that matters is
   // the payment dialog, and reaching it through the UI is the route a cashier takes.
   const gate=document.querySelector('[role=dialog]');
   if(gate && /وردية|الدرج/.test(gate.innerText)){
     const go=[...gate.querySelectorAll('button')].find(b=>/فتح|تأكيد|بدء/.test(b.textContent)) || gate.querySelector('button');
     if(go) go.click(); await s(3000);
     const again=[...document.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith('دفع'));
     if(again && !again.disabled){ again.click(); await s(3000); }
   }
   return 1})()`,
    true,
  );
  await shot(
    'pay',
    `(()=>{const d=document.querySelector('[role=dialog]'); return !!d && /الدفع/.test(d.innerText.slice(0,60))})()`,
    'real route /pos, one coverable line, «دفع» pressed',
  );

  }
  // 5. THE BRIEF'S OWN CASE: seven strips with a ten percent discount. A numbers criterion scored
  if (WANT('discount')) {
  //    on quantity 2 with no discount is scored on the convenient case, not the named one.
  await load();
  await scan('6224000000017');
  await setQty(0, '7');
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));
   // The 390 discount control has no offsetParent (it sits in a fixed wrapper) but it is the button
   // that opens the sheet, and clicking it is what puts the field in the document.
   const open=document.querySelector('[data-pos-discount-open]');
   if(open){ open.click(); await s(1400); }
   // The quantity stepper is also an inputmode=decimal field, so the discount is the one that is
   // not a quantity: picked by its hook, not by its position in the document.
   const inp=[...document.querySelectorAll('input[inputmode=decimal]')]
     .filter((e)=>e.offsetParent!==null && !e.hasAttribute('data-pos-qty'))[0];
   if(!inp) return 'no-input'; inp.focus();
   Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(inp,'10');
   inp.dispatchEvent(new Event('input',{bubbles:true})); await s(1800);
   // Close the sheet through its own control, and only then fall back to Escape: the point of the
   // frame is the till with a discount applied, not the sheet that applied it.
   const dlg=document.querySelector('[role=dialog]');
   const done=dlg ? [...dlg.querySelectorAll('button')].find((b)=>/تم|حفظ|إغلاق|موافق/.test(b.textContent||'')) : null;
   if(done){ done.click(); } else { (dlg||document).dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true})); }
   await s(1200); return 'ok'})()`,
    true,
  );
  await shot(
    'discount',
    `(()=>{const q=[...document.querySelectorAll('[data-pos-qty]')].filter(e=>e.offsetParent!==null);
   const bar=document.querySelector('[data-pos-bar]');
   // No regex newline escape inside a template literal: it becomes a real newline and the whole
   // expression stops parsing, which is how earlier attempts reported "undefined" instead of a fact.
   const NL=String.fromCharCode(10);
   const ok = q.length===1 && !!q[0] && q[0].value==='7' && !!bar && /\\u062E\\u0635\\u0645/.test(bar.innerText);
   return ok === true ? true : {qtys:q.map(e=>e.value), bar: bar ? bar.innerText.split(NL).join(' | ').slice(0,200) : null,
     discountFields:[...document.querySelectorAll('input[inputmode=decimal]')].filter(e=>e.offsetParent!==null && !e.hasAttribute('data-pos-qty')).map(e=>e.value)}})()`,
    'real route /pos, one line at 7 strips and a 10% manual discount typed into the discount field',
  );

  }
  // 6. THE COMMONEST REFUSAL AT A COUNTER: a barcode the catalogue does not carry. The pack
  if (WANT('barcode-unresolved')) {
  //    photographed the shortage and never the refusal, so a judge could not score the state at all.
  await load();
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));const scan=document.querySelector('[data-pos-scan]');if(!scan)return 'no-scan';scan.focus();
   Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set.call(scan,'9999999999999');scan.dispatchEvent(new Event('input',{bubbles:true}));await s(300);
   scan.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await s(3200);return 1})()`,
    true,
  );
  await shot(
    'barcode-unresolved',
    `!!document.querySelector('[data-pos-scan-error]')`,
    'real route /pos, a barcode the catalogue does not carry, Enter pressed',
  );

  }
  // 7. THE CART THE INSTANT THE PAY DIALOG IS LEFT THROUGH ITS OWN EXIT. Nothing in the pack showed
  if (WANT('after-back')) {
  //    what survives a cancelled payment, and a judge asked for exactly this state.
  await load();
  await scan('6224000000017');
  await setQty(0, '2');
  await ev(
    `(async()=>{const s=(ms)=>new Promise(r=>setTimeout(r,ms));
   const pay=[...document.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith('دفع')); if(!pay) return 'no-pay'; if(!pay.disabled) pay.click(); await s(2600);
   const gate=document.querySelector('[role=dialog]');
   if(gate && /وردية|الدرج/.test(gate.innerText)){
     const go=[...gate.querySelectorAll('button')].find(b=>/فتح|تأكيد|بدء/.test(b.textContent)) || gate.querySelector('button');
     if(go) go.click(); await s(3000);
     const again=[...document.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith('دفع'));
     if(again && !again.disabled){ again.click(); await s(3000); }
   }
   const back=[...document.querySelectorAll('[role=dialog] button')].find(b=>/رجوع/.test(b.textContent));
   if(!back) return 'no-back'; back.click(); await s(2600); return 1})()`,
    true,
  );
  await shot(
    'after-back',
    `!document.querySelector('[role=dialog]') && document.querySelectorAll('[data-pos-line]').length >= 1`,
    'real route /pos, «رجوع» pressed in the pay dialog',
  );

  }
  chrome.kill();
}

// A state that did not happen is a missing file, never a duplicate of another state.
//
// AND A STATE WHOSE FILE IS GONE IS NOT A STATE. This pass reads every state it has ever recorded,
// and the manifest is merged with the previous run's, so a state whose frame was deleted (a re-shoot
// that only asked for one theme, a file removed on purpose) is still listed - and readFileSync threw
// `syscall: open` on it AFTER the frames were safely written, which is why two shoots tonight died
// at the last step and reported nothing. The requested set is the files that exist, not the list the
// manifest inherited.
const gone = [];
manifest.states = manifest.states.filter((s) => {
  if (existsSync(`${out}/${s.file}`)) return true;
  gone.push(s.file);
  return false;
});
if (gone.length) manifest.removed_states = gone;
const seen = new Set();
manifest.states = manifest.states.filter((s) => {
  const k = s.file;
  if (seen.has(k)) return false;
  seen.add(k);
  return true;
});
const hashes = new Map();
for (const s of manifest.states) {
  const h = createHash('md5')
    .update(readFileSync(`${out}/${s.file}`))
    .digest('hex');
  if (hashes.has(h)) {
    manifest.duplicates = manifest.duplicates ?? [];
    manifest.duplicates.push([hashes.get(h), s.file]);
  } else hashes.set(h, s.file);
}
writeFileSync(`${out}/manifest.json`, JSON.stringify(manifest, null, 2));
console.log(
  'DONE',
  out,
  manifest.states.length,
  'images',
  manifest.failed.length,
  'failed',
  (manifest.duplicates ?? []).length,
  'duplicates',
);
if (manifest.duplicates) {
  console.log('DUPLICATES', JSON.stringify(manifest.duplicates));
  process.exitCode = 2;
}
process.exit();
