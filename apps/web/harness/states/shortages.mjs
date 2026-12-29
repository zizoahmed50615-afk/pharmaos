export const shortagesStates = {
  ShBranchError: {
    page: 'shortages',
    plant: 'branches-error',
    // THE PAGE'S NAME SURVIVES A FAILED READ. `plant: 'branches-error'` makes the branch read fail on any
    // screen (harness/entry.tsx), so this row exists to hold one property: the page's own heading is in the
    // viewport while the read has failed. The copy is read from the dictionary, never pinned - a state that
    // asserts the error sentence breaks the day the sentence improves.
    assert: `(() => {
      const title = window.say('shortages.title');
      const h1 = Array.from(document.querySelectorAll('h1')).find((n) => (n.textContent || '').includes(title)) || null;
      const b = h1 ? h1.getBoundingClientRect() : null;
      const titled = !!b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0;
      const alert = !!document.querySelector('[role="alert"]');
      const retry = Array.from(document.querySelectorAll('button')).length > 0;
      return { ok: titled && alert && retry, titled, alert, retry, top: b ? Math.round(b.top) : null };
    })()`,
  },

  SHrows: {
    page: 'shortages',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td'));
      const text = document.body.innerText;
      const unlinked = (text.match(/لم يُربط بصنف في الكتالوج/g) || []).length;
      const substitutes = Array.from(document.querySelectorAll('button')).filter((b) => (b.textContent || '').trim() === 'البدائل').length;
      const link = Array.from(document.querySelectorAll('button')).filter((b) => (b.textContent || '').trim() === 'ربط بصنف').length;
      // The note that explains an unlinked row is desktop-only on purpose (at 390 the button itself is
      // the explanation and the column has no room for both), so the assertion reads the width it is at
      // instead of demanding the same composition twice.
      // THE LINK IS A FACT THE ROW HAS TO CARRY. One fixture row came from a customer's words and is
      // now linked, so it must say which catalogue item it became - on the phone as well as the
      // desktop, because that is the width the row is read at behind a counter.
      const linkedFromRequest = (text.match(/مرتبط بصنف في الكتالوج/g) || []).length;
      // THE SELECTION TARGET, HIT-TESTED. The box is 13 px by design; what a thumb has to hit is the
      // label around it. Measured at the centre of that label, at this width, against the element
      // actually painted there - a rect test would pass on a label something else covers.
      const box = document.querySelector('tbody input[type="checkbox"]');
      const target = box ? box.closest('label') : null;
      let targetOk = false;
      let targetSize = 0;
      if (target) {
        const b = target.getBoundingClientRect();
        targetSize = Math.round(Math.min(b.width, b.height));
        const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
        targetOk = targetSize >= 44 && !!hit && (hit === target || target.contains(hit));
      }
      const w = window.innerWidth;
      const noteOk = w >= 640 ? unlinked === 1 : unlinked === 0;
      // THE TABLE MUST FIT THE PHONE. Measured on 2026-12-20 at 390: the market table sat at x=-13,
      // 13 px outside the viewport, and the act column - the one control the screen exists for - was
      // cut. The number is the assertion now, at every width, so the defect cannot come back silently.
      const main = document.querySelector('main');
      const over = main ? main.scrollWidth - main.clientWidth : 99;
      const tbl = document.querySelector('table');
      const r = tbl ? tbl.getBoundingClientRect() : null;
      const inside = !!r && r.left >= -0.5 && r.right <= innerWidth + 0.5;
      return { ok: rows.length === 5 && noteOk && substitutes === 4 && link === 1 && linkedFromRequest === 1 && targetOk && over <= 0 && inside, rows: rows.length, unlinked, substitutes, link, linkedFromRequest, targetSize, targetOk, w, over, inside };
    })()`,
  },
  SHmarket: {
    page: 'shortages',
    query: 'market',
    clicks: 'text=نواقص السوق',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td'));
      const text = document.body.innerText;
      const askHeader = Array.from(document.querySelectorAll('th')).some((th) => (th.textContent || '').trim() === 'طلب العملاء');
      // THE CASE THAT MATTERS: the catalogue's name is not the customer's words. The row has to carry
      // the catalogue name it became, because the two are only the same string by accident.
      const became = (text.match(/مرتبط من الاسم المطلوب:/g) || []).length;
      // THE TABLE MUST FIT THE PHONE. Measured on 2026-12-20 at 390: the market table sat at x=-13,
      // 13 px outside the viewport, and the act column - the one control the screen exists for - was
      // cut. The number is the assertion now, at every width, so the defect cannot come back silently.
      const main = document.querySelector('main');
      const over = main ? main.scrollWidth - main.clientWidth : 99;
      const tbl = document.querySelector('table');
      const r = tbl ? tbl.getBoundingClientRect() : null;
      const inside = !!r && r.left >= -0.5 && r.right <= innerWidth + 0.5;
      return { ok: rows.length === 4 && askHeader && became === 1 && over <= 0 && inside, rows: rows.length, askHeader, became, over, inside };
    })()`,
  },
  // 100 rows drawn, 240 in the answer: the screen has to say which window it is showing, or a pharmacist
  // reading the bottom of the page believes the list is finished.
  SHmany: {
    page: 'shortages',
    query: 'many',
    // The window sentence sits under the last row, so the frame that proves it has to be at the bottom
    // of the list. Scrolling is the state's own, not a number typed for one width.
    scroll: 'last',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td'));
      const win = document.querySelector('[data-sh-window]');
      const b = win ? win.getBoundingClientRect() : null;
      const onScreen = !!b && b.top >= 0 && b.bottom <= window.innerHeight;
      const text = win ? (win.textContent || '').trim() : '';
      return {
        ok: rows.length === 100 && onScreen && /100/.test(text) && /240/.test(text),
        rows: rows.length,
        onScreen,
        text: text.slice(0, 80),
      };
    })()`,
  },
  // A CUSTOMER'S WORDS ARE NOT THE CATALOGUE'S NAME. The link dialog is asked to attach «حقنة تيتانوس» to
  // «تيتانوس توكسويد», the API refuses the first attempt with the score, and the screen has to show the
  // refusal and the override rather than linking quietly.
  SHlink: {
    page: 'shortages',
    open: 'link',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      if (!dialog) return { ok: false, dialog: false };
      const override = Array.from(dialog.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === 'ربط على أي حال');
      // The sentence is the API's or the dictionary's, whichever the shell renders - what the state
      // asserts is that the refusal is ON SCREEN with its control, not which words it chose.
      const box = Array.from(dialog.querySelectorAll('div')).find((d) => d.className.includes('border-warning'));
      const sentence = box ? (box.textContent || '').trim() : '';
      return { ok: override && sentence.length > 10, override, sentence: sentence.slice(0, 60) };
    })()`,
  },
  // ============================ الحسابات ============================
  // The three screens the accounts lane owns, declared so that a pack can be shot from them at
  // all: the pack refuses a frame whose visible text repeats without a declared reason, and it
  // refused the first attempt on two collisions that are not defects. Both are named below in
  // the reader's words. Each assertion counts what is VISIBLE, because the tables stack below
  // sm and a count of DOM nodes would be satisfied by a card that had lost its facts.

  SHempty: {
    page: 'shortages',
    query: 'empty',
    assert: `(() => {
      const text = document.body.innerText;
      const title = text.includes('لا توجد نواقص مسجّلة بعد');
      const action = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === 'إضافة صنف');
      return { ok: title && action, title, action };
    })()`,
  },
  // The filtered empty state is a different sentence and offers no action, so it is a different
  // state: it is reached by operating the status filter, which is why the driver runs under open=filter.
  SHfiltered: {
    page: 'shortages',
    query: 'filtered',
    open: 'filter',
    assert: `(() => {
      const text = document.body.innerText;
      const filtered = text.includes('لا نواقص مطابقة');
      const unfiltered = text.includes('لا توجد نواقص مسجّلة بعد');
      const select = Array.from(document.querySelectorAll('select')).find((s) => Array.from(s.options).some((o) => o.value === 'ordered'));
      return { ok: filtered && !unfiltered && !!select && select.value === 'ordered', filtered, unfiltered, status: select ? select.value : null };
    })()`,
  },
  SHerror: {
    page: 'shortages',
    query: 'error',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td'));
      const danger = document.querySelector('p.text-danger');
      return { ok: rows.length === 0 && !!danger, rows: rows.length, message: danger ? (danger.textContent || '').trim().slice(0, 60) : null };
    })()`,
  },
  SHloading: {
    page: 'shortages',
    query: 'loading',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td'));
      const spinner = document.querySelector('[role="status"]');
      return { ok: rows.length === 0 && !!spinner, rows: rows.length, spinner: !!spinner };
    })()`,
  },
  SHnobranch: {
    page: 'shortages',
    query: 'nobranch',
    assert: `(() => {
      const text = document.body.innerText;
      return { ok: text.includes('لا يوجد فرع'), text: text.includes('لا يوجد فرع') };
    })()`,
  },
  // The add form: a pharmacist records what a customer asked for. The free-text path is the one that
  // produces an unlinkable row, so the field that accepts it has to be in the picture.
  SHadd: {
    page: 'shortages',
    clicks: 'text=إضافة صنف',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      if (!dialog) return { ok: false, dialog: false };
      const search = dialog.querySelector('input[aria-label="' + window.say('shortages.item_search') + '"]');
      const qty = dialog.querySelector('input[aria-label="' + window.say('shortages.col_qty') + '"]');
      const submit = Array.from(dialog.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === 'إضافة صنف');
      return { ok: !!search && !!qty && !!submit, search: !!search, qty: !!qty, submitDisabled: submit ? submit.disabled : null };
    })()`,
  },
  // The substitutes dialog: the only place the screen offers an alternative, and the warning that the
  // choice stays a pharmacist's has to be in it.
  SHsubs: {
    page: 'shortages',
    clicks: 'text=البدائل',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      if (!dialog) return { ok: false, dialog: false };
      const text = dialog.innerText;
      const rows = Array.from(dialog.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td'));
      return { ok: rows.length === 2 && text.includes('نفس المادة الفعّالة'), rows: rows.length };
    })()`,
  },
  // The bulk bar only exists while a row is ticked; the picker dialog is what the bar's «تسجيل الطلب»
  // opens. One frame has to show the bar carrying its count AND the picker, because the count is the
  // only place the screen says how many rows the action will touch.
  SHpicker: {
    page: 'shortages',
    clicks: 'css=tbody input[type="checkbox"];text=تسجيل الطلب (اختر موردًا)',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      const bar = document.body.innerText.includes('المحدد: 1');
      const select = dialog ? dialog.querySelector('select') : null;
      return { ok: !!dialog && bar && !!select, dialog: !!dialog, bar, select: !!select };
    })()`,
  },
  // A cashier records a customer request from the till but must never browse the collected phone
  // numbers: the API blanks the name and phone for a caller without inventory.edit, and the screen has
  // to be captured in that shape rather than in the manager's.
  SHcashier: {
    page: 'shortages',
    query: 'market',
    role: 'cashier',
    clicks: 'text=نواقص السوق',
    assert: `(() => {
      const text = document.body.innerText;
      const leaked = text.includes('منى عبد الرحمن') || text.includes('01001234567');
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td'));
      return { ok: rows.length === 4 && !leaked, rows: rows.length, leaked };
    })()`,
  },

  // THE DEAD END, CLOSED. A customer asks for a medicine the catalogue has never heard of: the search
  // finds nothing, and the dialog has to offer the one act that makes the row countable - put the name
  // they said into the catalogue and link it - instead of «لا نتائج» and a close button.
  SHlinkEmpty: {
    page: 'shortages',
    open: 'link-empty',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      if (!dialog) return { ok: false, dialog: false };
      const action = Array.from(dialog.querySelectorAll('button')).find((b) =>
        (b.textContent || '').includes('إلى الدليل واربطه'),
      );
      if (!action) return { ok: false, action: false };
      const b = action.getBoundingClientRect();
      // hit-tested, not rect-tested: the centre has to be the button itself and inside the viewport
      const cx = b.left + b.width / 2;
      const cy = b.top + b.height / 2;
      const hit = document.elementFromPoint(cx, cy);
      const centreHits = !!hit && (hit === action || action.contains(hit));
      const inViewport = b.top >= 0 && b.left >= 0 && b.bottom <= innerHeight && b.right <= innerWidth;
      return {
        ok: b.height >= 44 && centreHits && inViewport,
        label: (action.textContent || '').trim().slice(0, 80),
        height: Math.round(b.height),
        centreHits,
        inViewport,
      };
    })()`,
  },

  // A CONTROL THAT IS DISABLED BECAUSE OF THE LIST YOU ARE ON MUST SAY SO. On the market list a ticked
  // row shows «تسجيل الطلب (اختر موردًا)» and «إنشاء أمر شراء» disabled - ordering is a pharmacy-list act -
  // and nothing used to explain it. This state ticks a market row and asserts the sentence is on screen.
  SHbulkMarket: {
    page: 'shortages',
    query: 'market',
    clicks: 'text=نواقص السوق;css=tbody input[type="checkbox"]',
    assert: `(() => {
      const text = document.body.innerText;
      const bar = text.includes('المحدد: 1');
      const reason = text.includes('لنواقص الصيدلية فقط');
      const disabled = Array.from(document.querySelectorAll('button')).filter(
        (b) => b.disabled && (b.textContent || '').includes('تسجيل الطلب'),
      ).length;
      return { ok: bar && reason && disabled === 1, bar, reason, disabled };
    })()`,
  },

  // A NAME WITH NO NUMBER, PHOTOGRAPHED. The refusal sentence, the aria-required transition and the
  // aria-invalid state are code nobody can see in a resting frame: every SHadd frame is the form
  // freshly opened, where the phone is not yet required because no name is typed. This state types the
  // name and leaves the number empty.
  SHaddPhone: {
    page: 'shortages',
    clicks: 'text=إضافة صنف;type=input[aria-label="اسم العميل"]::منى عبد الرحمن',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      if (!dialog) return { ok: false, dialog: false };
      const text = dialog.innerText;
      const sentence = text.includes('اكتب رقم الهاتف');
      const hint = text.includes('إن كان الطلب من عميل');
      const name = dialog.querySelector('input[aria-label="' + window.say('shortages.customer_name') + '"]');
      const phone = dialog.querySelector('input[aria-label="' + window.say('shortages.customer_phone') + '"]');
      const submit = Array.from(dialog.querySelectorAll('button')).find(
        (b) => (b.textContent || '').trim() === 'إضافة صنف',
      );
      return {
        ok: sentence && !hint && !!name && name.value.length > 0 && !!phone && phone.value === '' &&
          phone.getAttribute('aria-required') === 'true' &&
          phone.getAttribute('aria-invalid') === 'true' && !!submit && submit.disabled,
        sentence,
        hintSuppressed: !hint,
        nameTyped: !!name && name.value.length > 0,
        required: phone ? phone.getAttribute('aria-required') : null,
        invalid: phone ? phone.getAttribute('aria-invalid') : null,
        submitDisabled: submit ? submit.disabled : null,
      };
    })()`,
  },

  // THE ADD FORM'S WRITE FAILING. A pharmacist presses «إضافة صنف» and the API refuses; the refusal has
  // to appear in the form, where the person is, rather than only in a toast that is gone in three seconds.
  SHaddFail: {
    page: 'shortages',
    query: 'create-fails',
    clicks:
      `text=إضافة صنف;type=input[aria-label="الصنف (ابحث في الكتالوج أو اكتب اسمًا حرًا)"]::أوجمنتين;css=div.absolute.z-10 button:first-child;type=input[aria-label="اسم العميل"]::منى عبد الرحمن;type=input[aria-label="هاتف العميل"]::01001234567;css=[data-sh-add-submit]`,
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      if (!dialog) return { ok: false, dialog: false };
      const alert = dialog.querySelector('[role="alert"]');
      const sentence = alert ? (alert.textContent || '').trim() : '';
      // VISIBLE, NOT MERELY PRESENT. The first version of this state passed while the item-search
      // dropdown covered the sentence, so the frame showed a list of medicines and no refusal.
      let uncovered = false;
      if (alert) {
        const b = alert.getBoundingClientRect();
        const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
        uncovered = !!hit && (hit === alert || alert.contains(hit)) && b.top >= 0 && b.bottom <= innerHeight;
      }
      return { ok: sentence.length > 10 && uncovered, sentence: sentence.slice(0, 80), uncovered };
    })()`,
  },
  // THE BULK WRITE FAILING. «تسجيل الطلب» reaches the API through the supplier picker; when it refuses,
  // the bar has to keep the sentence - a medicine that was not ordered must not look ordered.
  SHbulkFail: {
    page: 'shortages',
    query: 'bulk-fails',
    clicks:
      'css=tbody input[type="checkbox"];text=تسجيل الطلب (اختر موردًا);select=select[aria-label="المورد"]::s1;css=[role="dialog"] button:last-child',
    assert: `(() => {
      const text = document.body.innerText;
      const bar = text.includes('المحدد: 1');
      const alert = document.querySelector('[role="alert"]');
      const sentence = alert ? (alert.textContent || '').trim() : '';
      return { ok: bar && sentence.length > 10, bar, sentence: sentence.slice(0, 80) };
    })()`,
  },
};
