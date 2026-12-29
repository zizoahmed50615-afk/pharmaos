// Drives the POS to a completed sale through the real screen, for the states that only exist after
// money changes hands (pos.printer_missing today, the receipt states later).
//
// Pass as REAL_JS with the shoot. NOTE: REAL_JS is split on "||" by the harness, so this file uses
// no "||" anywhere - an expression containing one is silently cut into fragments and the shoot
// reports "js: undefined" with no error, which reads like a page fault and is a harness fault.
(async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const setV = (el, v) => {
    Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set.call(el, v);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const scan = document.querySelector('[data-pos-scan]');
  setV(scan, 'بنادول');
  await sleep(600);
  scan.dispatchEvent(new KeyboardEvent('keydown', { key: 'F3', bubbles: true }));
  await sleep(1500);
  const result = document.querySelector('[data-pos-result], [role=option]');
  if (result) result.dispatchEvent(new MouseEvent('click', { bubbles: true }));
  await sleep(1300);
  const pay = [...document.querySelectorAll('button')].find((b) =>
    b.textContent.trim().startsWith('دفع'),
  );
  if (pay) pay.click();
  await sleep(1500);
  const dialog = document.querySelector('[role=dialog]');
  const tendered = dialog ? dialog.querySelector('input') : null;
  if (tendered) setV(tendered, '500');
  await sleep(500);
  const done = [...document.querySelectorAll('button')].find((b) =>
    b.textContent.trim().includes('إتمام'),
  );
  if (done && !done.disabled) done.click();
  await sleep(3000);
  return 'sale-completed';
})();
