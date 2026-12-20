// THE PRESCRIPTION REGISTER (الوصفات) AND ITS CONTROLLED-SUBSTANCE LOG.
//
// The register had no state and no frame at all: no fixture, no entry in the page map, so every
// capture asked for it and photographed the home page. These are the states a pharmacist moves
// through - the register, an empty register, one prescription opened, the controlled log, an empty
// log, the log filtered to dispenses with no prescription, the create form, and the four reads
// that can fail.
//
// Every assertion reads the page's VISIBLE text (`innerText` skips `display:none`), so it holds at
// both widths and cannot pass on a composition that is in the DOM and not on the screen.

export const prescriptionStates = {
  RX13: {
    page: 'rxprint',
    query: '58mm',
    assert: `(() => {
      const sheet = document.querySelector('[data-rx-print="58mm"]');
      if (!sheet) return { ok: false, sheet: false };
      const vis = sheet.innerText;
      return {
        ok:
          vis.includes('18/12/2026') &&
          vis.includes('علبتان') &&
          vis.includes('د. هالة منصور') &&
          // A PRINTED DOCUMENT MAY NOT CARRY A RELATIVE TIME. On paper «أمس» is false the next
          // morning, so a print state whose text says «اليوم» or «أمس» is a defect and this
          // assertion refuses to write its frame.
          !/اليوم|أمس/.test(vis),
        width: Math.round(sheet.getBoundingClientRect().width),
      };
    })()`,
  },

  RX11: {
    page: 'rxprint',
    query: '80mm',
    assert: `(() => {
      const sheet = document.querySelector('[data-rx-print="80mm"]');
      if (!sheet) return { ok: false, sheet: false };
      const vis = sheet.innerText;
      return {
        ok:
          vis.includes('وصفة طبية') &&
          vis.includes('18/12/2026') &&
          vis.includes('سعاد إبراهيم') &&
          vis.includes('د. هالة منصور') &&
          vis.includes('EG-128374') &&
          vis.includes('علبتان') &&
          vis.includes('توقيع الصيدلي') &&
          // The print-surface rule, enforced rather than written down: no relative time on paper.
          !/اليوم|أمس/.test(vis),
        width: Math.round(sheet.getBoundingClientRect().width),
      };
    })()`,
  },

  RX12: {
    page: 'rxprint',
    query: 'a5',
    assert: `(() => {
      const sheet = document.querySelector('[data-rx-print="a5"]');
      if (!sheet) return { ok: false, sheet: false };
      const vis = sheet.innerText;
      return {
        ok:
          vis.includes('18/12/2026') &&
          vis.includes('علبتان') &&
          vis.includes('د. هالة منصور') &&
          // A PRINTED DOCUMENT MAY NOT CARRY A RELATIVE TIME. On paper «أمس» is false the next
          // morning, so a print state whose text says «اليوم» or «أمس» is a defect and this
          // assertion refuses to write its frame.
          !/اليوم|أمس/.test(vis),
        width: Math.round(sheet.getBoundingClientRect().width),
      };
    })()`,
  },

  // THE COMPLIANCE QUESTION, ASKED. The register could be filtered by drug and by nothing else, so
  // "what did we dispense with no prescription" - the first thing a controlled-substance inspection
  // asks - could not be put to the screen. The filter is a checkbox and the fixture answers the
  // query, so a frame that claims the filter shows the filtered rows or the assertion refuses it.
  RX14: {
    page: 'prescriptions',
    clicks: 'text=سجل المواد الخاضعة للرقابة;css=input[aria-label="بدون وصفة فقط"]',
    assert: `(() => {
      const vis = document.body.innerText;
      const box = document.querySelector('input[aria-label="بدون وصفة فقط"]');
      return {
        ok:
          !!box &&
          box.checked === true &&
          vis.includes('INV-20261217-0031') &&
          !vis.includes('INV-20261218-0042'),
        checked: box ? box.checked : null,
        linkedRowStillThere: vis.includes('INV-20261218-0042'),
      };
    })()`,
  },

  RX1: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason:
            'the shell names the current page in the tab strip and the page prints its own heading - shell, not this screen',
        },
      ],
    },
    page: 'prescriptions',
    assert: `(() => {
      const vis = document.body.innerText;
      const cards = document.querySelectorAll('[data-rx-cards] li').length;
      return {
        ok:
          vis.includes('د. هالة منصور') &&
          vis.includes('18 ديسمبر 2026') &&
          vis.includes('غير مسجّل') &&
          !/\\d{4}-\\d{2}-\\d{2}/.test(vis),
        cards,
        rawIsoDate: /\\d{4}-\\d{2}-\\d{2}/.test(vis),
      };
    })()`,
  },

  RX2: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    query: 'empty',
    assert: `(() => {
      const vis = document.body.innerText;
      const newBtn = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'وصفة جديدة');
      return { ok: vis.includes('لا توجد وصفات بعد') && newBtn, newBtn };
    })()`,
  },

  // A CLICK-DRIVEN STATE. The click runs before this assertion (render.mjs drives HARNESS_CLICKS
  // after the settle and before the probe), and the assertion requires the dialog, so a click that
  // matched nothing cannot pass: there is no dialog to assert on.
  RX3: {
    duplicates: {
      text: [
        {
          pattern: 'د. هالة منصور',
          reason:
            'the open prescription names its prescriber in the dialog and the register row behind it is still on the page - the dialog is drawn over the list, and the repetition is the context',
        },
        {
          pattern: 'اسم الطبيب',
          reason:
            'the prescription I opened labels its own prescriber and date, and the register behind the dialog still carries those column headers - the labels belong to the document on top, not to a row printed twice',
        },
        {
          pattern: 'تاريخ الوصفة',
          reason:
            'same label in the opened document and in the register header it is covering - the dialog sits on top of the list',
        },
        {
          pattern: 'العميل',
          reason:
            'the opened prescription names the customer under this label; the register column behind it is the same word for the same fact at another place on the page',
        },
        {
          pattern: '18 ديسمبر 2026',
          reason:
            'this is the same prescription: its date is on the row I clicked and in the document that row opened - one prescription, not two dates',
        },
        {
          pattern: 'صرف جزئي',
          reason:
            'the same prescription carries its status on the row and again in the document that row opened - the state of the prescription I am reading',
        },
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    clicks: 'text=عرض',
    assert: `(() => {
      const d = document.querySelector('[role="dialog"]');
      if (!d) return { ok: false, dialog: false };
      const vis = d.innerText;
      return {
        ok:
          vis.includes('تفاصيل الوصفة') &&
          vis.includes('EG-128374') &&
          vis.includes('(28)') &&
          vis.includes('أُنشئت في') &&
          !/\\d{4}-\\d{2}-\\d{2}T/.test(vis),
        rawIsoInstant: /\\d{4}-\\d{2}-\\d{2}T/.test(vis),
      };
    })()`,
  },

  RX4: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    clicks: 'text=سجل المواد الخاضعة للرقابة',
    assert: `(() => {
      const vis = document.body.innerText;
      const open = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'افتح الوصفة');
      return {
        ok:
          vis.includes('TRM-2291') &&
          vis.includes('INV-20261218-0042') &&
          vis.includes('بدون وصفة') &&
          open &&
          vis.includes('مصطفى 3fyfy') &&
          // THE FOUR FACTS THE SERVICE SENDS AND THE ROW USED TO DROP: who received it, on whose
          // authority, on what date, and the unit the quantity is counted in.
          vis.includes('سعاد إبراهيم') &&
          vis.includes('د. هالة منصور') &&
          vis.includes('كبسولة'),
        open,
        patient: vis.includes('سعاد إبراهيم'),
        unit: vis.includes('كبسولة'),
      };
    })()`,
  },

  // THE EMPTY STATE THAT OWNS AN ACTION. «لا يوجد فرع. أنشئ فرعاً أولاً» was an instruction this
  // screen did not offer and, for most roles, could not. The shared NoBranchState names the way
  // out and, for a reader without `settings.edit`, names the person who can take it instead.
  RX15: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason:
            'the shell names the current page in the tab strip and the page prints its own heading - shell, not this screen',
        },
      ],
    },
    page: 'prescriptions',
    query: 'nobranch',
    assert: `(() => {
      const vis = document.body.innerText;
      const action = document.querySelector('[data-no-branch-action]');
      const h1 = document.querySelector('h1');
      return {
        ok:
          vis.includes('لا يوجد فرع على هذا الجهاز بعد') &&
          !!action &&
          !!h1 &&
          (h1.textContent || '').includes('الوصفات الطبية') &&
          !vis.includes('أنشئ فرعاً أولاً'),
        hasAction: !!action,
        hasHeading: !!h1,
        bareInstruction: vis.includes('أنشئ فرعاً أولاً'),
      };
    })()`,
  },

  RX5: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    query: 'log-empty',
    clicks: 'text=سجل المواد الخاضعة للرقابة',
    assert: `(() => {
      const vis = document.body.innerText;
      return { ok: vis.includes('لا توجد قيود بعد'), seen: vis.slice(0, 0) };
    })()`,
  },

  RX6: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
        {
          pattern: 'وصفة جديدة',
          reason:
            'the button that opens the form and the title of the form it opened say the same thing - the title confirms which form I am in',
        },
        {
          pattern: 'اسم الطبيب',
          reason:
            'the blank form labels the field it is asking for while the register behind it still shows its column headers - the form is drawn over the list',
        },
        {
          pattern: 'تاريخ الوصفة',
          reason: 'the same field label in the blank form and in the register header it covers',
        },
        {
          pattern: 'العميل',
          reason: 'the form asks who the prescription is for; the register column behind it uses the same word',
        },
      ],
    },
    page: 'prescriptions',
    clicks: 'text=وصفة جديدة',
    assert: `(() => {
      const d = document.querySelector('[role="dialog"]');
      if (!d) return { ok: false, dialog: false };
      const vis = d.innerText;
      const fields = Array.from(d.querySelectorAll('input')).length;
      return { ok: vis.includes('اسم الطبيب') && vis.includes('إنشاء الوصفة') && fields >= 4, fields };
    })()`,
  },

  // THE FOUR READS THAT CAN FAIL. `?fail=` is answered before the fixture chain, so these really
  // fail; each state's assertion requires the sentence and the retry, which is the difference
  // between "nothing here" and "we could not ask".
  RX7: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    error: '/api/v1/prescriptions',
    assert: `(() => {
      const vis = document.body.innerText;
      const retry = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'إعادة المحاولة');
      return { ok: retry && !vis.includes('لا توجد وصفات بعد'), retry, claimsEmpty: vis.includes('لا توجد وصفات بعد') };
    })()`,
  },

  RX8: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    clicks: 'text=سجل المواد الخاضعة للرقابة',
    error: '/api/v1/controlled-substances/log',
    assert: `(() => {
      const vis = document.body.innerText;
      const retry = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'إعادة المحاولة');
      return { ok: retry && !vis.includes('لا توجد قيود بعد'), retry, claimsEmpty: vis.includes('لا توجد قيود بعد') };
    })()`,
  },

  RX9: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    clicks: 'text=عرض',
    error: '/api/v1/prescriptions/rx-1',
    assert: `(() => {
      const d = document.querySelector('[role="dialog"]');
      if (!d) return { ok: false, dialog: false };
      const retry = Array.from(d.querySelectorAll('button')).some((b) => b.textContent.trim() === 'إعادة المحاولة');
      return { ok: retry, retry };
    })()`,
  },

  RX10: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason: 'the shell names the current page and the page prints its own heading',
        },
      ],
    },
    page: 'prescriptions',
    error: '/api/v1/inventory/branches',
    assert: `(() => {
      const vis = document.body.innerText;
      return {
        ok: vis.includes('إعادة المحاولة') && !vis.includes('لا يوجد فرع'),
        claimsNoBranch: vis.includes('لا يوجد فرع'),
      };
    })()`,
  },

  // THE WINDOW, IN THE PICTURE RATHER THAN ONLY IN THE ASSERTION. The sentence used to sit under a
  // hundred rows, so the frame that proved it had to scroll past the truncation it warns about - and
  // at 390 that was a hundred cards. It is beside the filter now, so the first screen at both widths
  // carries it and the assertion requires it there.
  RXmany: {
    duplicates: {
      text: [
        {
          pattern: 'الوصفات الطبية',
          reason:
            'the shell names the current page in the tab strip and the page prints its own heading - shell, not this screen',
        },
        {
          pattern: 'عرض',
          reason: 'one view control per row - a hundred rows, a hundred actions on a hundred subjects',
        },
      ],
    },
    page: 'prescriptions',
    query: 'many',
    assert: `(() => {
      const el = document.querySelector('[data-rx-window]');
      const text = el ? (el.textContent || '').trim() : '';
      const box = el ? el.getBoundingClientRect() : null;
      const inView = !!box && box.top < window.innerHeight && box.bottom > 0;
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((tr) => tr.querySelector('td')).length;
      return { ok: /100/.test(text) && /340/.test(text) && inView && rows === 100, text, inView, rows };
    })()`,
  },
};
