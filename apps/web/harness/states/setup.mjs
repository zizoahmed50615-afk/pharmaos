/**
 * The setup wizard's states, one per composition it can be in.
 *
 * The wizard picks its step from the readiness report's single outstanding action, and the harness
 * fixture is one report - so until the `?query=` variants existed, four of the five steps and every
 * failure state had no frame at all. Each state here names the variant that puts the report in that
 * composition, and asserts the fact that makes the state worth photographing: the thing a pharmacist
 * needs at that step, not the presence of a card.
 *
 * The failure states are here because they found real defects: `send_failed` asked a question about a
 * sheet that never arrived, and a failed import vanished on reload.
 */
export const setupStates = {
  S0databaseFailed: {
    page: 'setup',
    query: 'database-failed',
    // THE STATE THAT FOUND THE RAW KEY, 20 DECEMBER 2026. This check renders only when the database
    // itself fails, so every frame of this screen was a picture of its good state and the action
    // paragraph printed «setup.action.repair_database» in Latin inside an Arabic sentence.
    // Asserted structurally: the row is there, it carries words rather than an i18n key, and no key
    // shape appears anywhere in the frame. The copy itself is the product's to change.
    assert: `(() => {
      const row = document.querySelector('[data-setup-action="repair_database"]');
      const words = row ? (row.textContent || '').trim() : '';
      const rawKey = /setup\\.[a-z_]+\\.[a-z_]+/.test(document.body.innerText);
      return { ok: !!row && words.length > 0 && !words.includes('setup.') && !rawKey, row: !!row, words, rawKey };
    })()`,
  },

  S1license: {
    page: 'setup',
    query: 'license',
    assert: `(() => {
      const text = document.body.innerText;
      const code = text.match(/HW-[0-9A-F]{4}-[0-9A-F]{4}/);
      const copy = document.querySelector('button[aria-label="نسخ كود الجهاز"]');
      const upload = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').includes('رفع ملف الترخيص'));
      const sends = text.includes('أرسله للمورّد');
      return { ok: !!code && !!copy && upload && sends, code: code ? code[0] : null, copy: !!copy, upload, sends };
    })()`,
  },

  S2till: {
    page: 'setup',
    query: 'till',
    // The counter form only renders when the till fixture answers "no till". It used to answer with a
    // till while readiness said create_till, so this step drew "already registered" and had no frame.
    assert: `(() => {
      const text = document.body.innerText;
      const field = document.querySelector('#till-label');
      const save = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === 'حفظ الاسم');
      const already = text.includes('مسجل بالفعل');
      return { ok: !!field && save && !already, field: !!field, save, alreadyRegistered: already };
    })()`,
  },

  S3printer: {
    page: 'setup',
    query: 'printer',
    // The only route to typing an address was a ghost button reading «لم أجد الطابعة» - the search's
    // result drawn as the thing to press. The control is named by its verb now.
    assert: `(() => {
      const labels = Array.from(document.querySelectorAll('button')).map((b) => (b.textContent || '').trim());
      const manual = labels.some((l) => l === 'أدخل عنوان الطابعة يدويًا');
      const old = labels.some((l) => l === 'لم أجد الطابعة');
      const test = labels.some((l) => l === 'اطبع ورقة تجربة');
      return { ok: manual && !old && test, manual, oldLabel: old, testSheet: test };
    })()`,
  },

  S4catalog: {
    page: 'setup',
    query: 'catalog',
    // The step names the workbook's shape in one line, taken from docs/cutover-export-format.md.
    assert: `(() => {
      const text = document.body.innerText;
      const columns = ['Items', 'TradeName', 'Qty', 'CostPrice', 'BatchNo', 'Expiry'].filter((c) => text.includes(c));
      const alias = text.includes('لا تفرق حالة الحروف');
      return { ok: columns.length === 6 && alias, columns: columns.length, aliasRule: alias };
    })()`,
  },

  S5tax: {
    page: 'setup',
    query: 'tax',
    // The warning that survives "done": two halves named, and the owner's half has a route.
    assert: `(() => {
      const text = document.body.innerText;
      const vendorHalf = text.includes('تصلك من المورّد وتُثبَّت لك');
      const ownerHalf = text.includes('بيانات البائع');
      const link = document.querySelector('a[href="/settings#eta-seller"]');
      const warningRow = text.includes('ربط الفاتورة الإلكترونية');
      return { ok: vendorHalf && ownerHalf && !!link && warningRow, vendorHalf, ownerHalf, link: !!link, warningRow };
    })()`,
  },

  S6printerFailed: {
    page: 'setup',
    query: 'printer-failed',
    // A failed send still records sent_at; the page used to ask "did the paper come out clearly?"
    // about a sheet that never reached the printer.
    assert: `(() => {
      const text = document.body.innerText;
      const failed = text.includes('لم تستجب');
      const asks = text.includes('هل ظهرت الورقة بعربية واضحة');
      const yes = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === 'نعم، العربية واضحة');
      return { ok: failed && !asks && !yes, failedSentence: failed, asksAboutASheetThatNeverArrived: asks, yesButton: yes };
    })()`,
  },

  S7catalogFailed: {
    page: 'setup',
    query: 'catalog-failed',
    // A failed import used to vanish on reload: the restore only picked up interrupted/queued/running
    // jobs, so the step showed a clean "choose the file" state over a failure the device still had.
    // The sentence is the API's code in words now, not «لم يكتمل الاستيراد», so the assertion is
    // the cause and the code beside it - an assertion on the old sentence would have passed on a
    // screen that had stopped naming anything.
    // STRUCTURE, NOT COPY. An earlier version of this assertion pinned the sentence the product owns,
    // so the state went red when the sentence improved - the exact shape `check:state-copy-literals`
    // exists to catch. What the state is really about is that the failure paragraph exists, that it is
    // not the generic fallback, that the API's code reached the screen, and that the retry is there.
    assert: `(() => {
      const text = document.body.innerText;
      const generic = text.includes(window.say('setup.status.pending'));
      const code = text.includes('E-CAT-012');
      // THE LOCATION, not a pronoun: the row and the trade name the import recorded.
      const where = text.includes('412') && text.includes('أموكسيسيلين');
      const paragraphs = Array.from(document.querySelectorAll('p'));
      const failure = paragraphs.filter((p) => /E-CAT-/.test(p.textContent || '')).length;
      const retry = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === window.say('common.retry'));
      return { ok: !generic && code && where && failure > 0 && retry, generic, code, where, failure, retry };
    })()`,
  },

  S9backupKeyBlocking: {
    page: 'setup',
    query: 'backup-key',
    // A BLOCKING CONDITION NOBODY HAD LOOKED AT. `backup_key` stops a fresh install and no frame
    // reached it, so the only control that resolves it - a link to /settings - had never been
    // measured. It was a bare `text-sm underline`, which is a target the height of its text.
    assert: `(() => {
      const text = document.body.innerText;
      const hint = text.includes('نسخة') || text.includes('مفتاح');
      const link = Array.from(document.querySelectorAll('a[href="/settings"]')).find((a) => { const b = a.getBoundingClientRect(); return b.width > 0 && b.height > 0; });
      const box = link ? link.getBoundingClientRect() : null;
      const floor = !!box && box.height >= 44;
      return { ok: hint && !!link && floor, hint, link: !!link, height: box ? Math.round(box.height) : null, floor };
    })()`,
  },

  S8catalogFailedUnknownCode: {
    page: 'setup',
    query: 'catalog-failed-unknown',
    // THE BRANCH THE t() FIX WAS MADE FOR. A code the dictionary has never seen must read as the
    // step's own sentence, never as `errors.E-CAT-999` in Latin on an Arabic screen - and the code
    // itself still has to reach the reader, because that is what support asks for.
    // The dictionary has no sentence for E-CAT-999, so the assertion cannot name one: it asserts that
    // SOME failure sentence is there, that no literal key leaked, and that the code still reached the
    // screen. A pin on the generic sentence would be a pin on copy that may improve tomorrow.
    assert: `(() => {
      const text = document.body.innerText;
      const literalKey = text.includes('errors.');
      const code = text.includes('E-CAT-999');
      const failure = Array.from(document.querySelectorAll('p')).some((p) => {
        const t = (p.textContent || '').trim();
        return t.length > 20 && !/E-CAT-/.test(t) && /[\u0600-\u06FF]/.test(t);
      });
      return { ok: failure && !literalKey && code, failure, literalKey, code };
    })()`,
  },
};
