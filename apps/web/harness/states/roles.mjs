import { visibleAssertion, OV_DUPLICATES, AUDIT_SHEET_DUPLICATES } from './_shared.mjs';

export const rolesStates = {
  R1populated: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    assert: `(() => {
      const boxes = Array.from(document.querySelectorAll('input[type="checkbox"]'));
      const disabled = boxes.filter((b) => b.disabled).length;
      const save = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === 'حفظ الصلاحيات');
      const granted = Array.from(document.querySelectorAll('p')).filter((p) => (p.textContent || '').trim() === 'الصلاحيات الممنوحة').length;
      const chips = Array.from(document.querySelectorAll('li code')).length;
      return {
        ok: boxes.length === 8 && disabled === 0 && !!save && save.disabled === true && granted === 1 && chips === 3,
        boxes: boxes.length,
        disabled,
        saveDisabled: save ? save.disabled : null,
        grantedHeadings: granted,
        grantedChips: chips,
      };
    })()`,
  },

  // THE SAME SCREEN FOR A PERSON WHO MAY NOT EDIT ROLES. It used to draw the same wall of checkboxes
  // disabled - a permission wall a viewer could not use and could not change. Now it is a reading
  // view: no boxes at all, both roles as grants, and no create form.
  R2viewer: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    role: 'viewer',
    assert: `(() => {
      const boxes = document.querySelectorAll('input[type="checkbox"]').length;
      const granted = Array.from(document.querySelectorAll('p')).filter((p) => (p.textContent || '').trim() === 'الصلاحيات الممنوحة').length;
      const create = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === 'إنشاء الدور');
      const fields = document.querySelectorAll('input[dir="ltr"]').length;
      return { ok: boxes === 0 && granted === 2 && create === false && fields === 0, boxes, grantedHeadings: granted, createButton: create, codeFields: fields };
    })()`,
  },

  R3empty: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    plant: '/api/v1/roles',
    assert: `(() => {
      const text = document.body.textContent || '';
      const boxes = document.querySelectorAll('input[type="checkbox"]').length;
      const create = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === 'إنشاء الدور');
      return { ok: text.includes('لا توجد أدوار بعد') && boxes === 0 && create === true, boxes, createButton: create };
    })()`,
  },

  R4error: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    error: '/api/v1/roles',
    assert: `(() => {
      const retry = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === 'إعادة المحاولة');
      const boxes = document.querySelectorAll('input[type="checkbox"]').length;
      const text = document.body.textContent || '';
      const title = Array.from(document.querySelectorAll('h1')).some((h) => (h.textContent || '').includes('الأدوار والصلاحيات'));
      const diagnosis = text.includes('تأكد أن برنامج الصيدلية يعمل');
      return { ok: !!retry && boxes === 0 && title && !diagnosis && !text.includes('لا توجد أدوار بعد'), retry: !!retry, boxes, title, diagnosis };
    })()`,
  },

  // A ROLE NOBODY HOLDS, WITH ITS REMOVAL CONFIRMATION OPEN. The delete control only exists when the
  // role has no holders, so this state needs a fixture variant and a click - the dialog had never been
  // photographed.
  R5confirm: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    query: 'deletable',
    clicks: 'text=حذف الدور',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      const text = dialog ? dialog.textContent || '' : '';
      const named = text.includes('كاتب مخزن');
      const buttons = dialog ? Array.from(dialog.querySelectorAll('button')).map((b) => (b.textContent || '').trim()) : [];
      return { ok: !!dialog && named && buttons.length >= 2, dialog: !!dialog, named, buttons: buttons.join('|') };
    })()`,
  },

  // THE CREATE THAT THE SERVER REFUSES. Two fields filled, the button pressed, and the answer is a
  // 409 - the form's error branch, which no capture could reach before this run could type.
  R6createfail: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    query: 'create-fails',
    scroll: 'to:[role="alert"]',
    clicks: 'type=input[dir="ltr"]::stock_helper;type=input[aria-label="اسم الدور"]::مساعد مخزن;text=إنشاء الدور',
    assert: `(() => {
      const alert = document.querySelector('[role="alert"]');
      const text = alert ? (alert.textContent || '').trim() : '';
      return { ok: !!alert && text.length > 0, alert: !!alert, text };
    })()`,
  },

  // THE FORM BEFORE ANYTHING IS TYPED. Create must be disabled: an empty code is a request the API
  // will refuse, and a button that invites it is a button that teaches the wrong thing.
  R7emptyform: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    scroll: 'to:input[aria-label="اسم الدور"]',
    assert: `(() => {
      const create = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === 'إنشاء الدور');
      const alert = document.querySelector('[role="alert"]');
      const hint = (document.body.textContent || '').includes('branch_manager');
      return { ok: !!create && create.disabled === true && !alert && hint, createDisabled: create ? create.disabled : null, alert: !!alert, codeListShown: hint };
    })()`,
  },

  // A READ THAT NEVER ANSWERS. Not an error - a silence, which is what a pharmacist meets on a bad
  // link. The screen has to say it is still working rather than draw an empty list.
  R8loading: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    hang: '/api/v1/roles',
    assert: `(() => {
      const status = document.querySelector('[role="status"]');
      const text = document.body.textContent || '';
      const boxes = document.querySelectorAll('input[type="checkbox"]').length;
      return { ok: !!status && boxes === 0, status: !!status, boxes, loadingText: text.includes('جارٍ التحميل') };
    })()`,
  },

  // THE SCREEN AT ITS REAL SIZE. The fixture carries eight permission codes; the product ships 54, so a
  // frame of the eight is a frame of a sample. This is the density question - 54 rows at 44px, three
  // columns at 1440 and one at 390 - and it is the state a pharmacist's role list actually has.
  R9dense: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          unit: 'page',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
        {
          pattern: 'الأدوار والصلاحيات',
          unit: 'page',
          reason: 'the page title and the label of the settings.roles permission are the same words: the permission is named after the thing it governs. Two different facts that share a vocabulary - the title says which screen you are on, the row says which grant you are ticking. Recorded rather than renamed because the label is the API vocabulary read on the users screen too',
        },
      ],
    },
    page: 'roles',
    query: 'all-permissions',
    assert: `(() => {
      const boxes = Array.from(document.querySelectorAll('input[type="checkbox"]'));
      const groups = document.querySelectorAll('[data-perm-group] h3').length;
      return { ok: boxes.length >= 40 && groups >= 6, boxes: boxes.length, groups };
    })()`,
  },

  // THE ONE QUESTION THE SCREEN EXISTS TO ANSWER. At 54 codes the screen was a manual scan of about
  // 3,200 pixels on a phone; three letters in the field narrow it to the group that holds the answer.
  // The assertion reads the codes that are actually drawn, not the field's value: a filter that ran and
  // changed nothing would pass a check on the box and fail this one.
  R10search: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          unit: 'page',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
        {
          pattern: 'الأدوار والصلاحيات',
          unit: 'page',
          reason: 'the page title and the label of the settings.roles permission are the same words: the permission is named after the thing it governs. Declared on the ruling',
        },
      ],
    },
    page: 'roles',
    query: 'all-permissions',
    clicks: 'type=main input[type="search"]::inventory.',
    assert: `(() => {
      const rows = Array.from(document.querySelectorAll('[data-perm-group] label'));
      const codes = rows.map((l) => { const c = l.querySelector('code'); return c ? (c.textContent || '').trim() : ''; }).filter(Boolean);
      const legends = Array.from(document.querySelectorAll('[data-perm-group] h3')).map((l) => (l.textContent || '').trim());
      const status = Array.from(document.querySelectorAll('[role="status"]')).map((x) => (x.textContent || '').trim());
      return {
        ok: codes.length > 0 && codes.every((c) => c.startsWith('inventory.')) && legends.length === 1 && status.some((x) => x.includes('\u0645\u0646 57')),
        codes: codes.join(','),
        legends: legends.join('|'),
        status: status.join('|'),
      };
    })()`,
  },

  // THE STATE WHERE THE COMMIT IS IN REACH. Ticking one box near the top of a 54-code card used to change
  // nothing visible and offer nothing to press: at 1440 the card had no closing border in the frame and at
  // 390 the save row sat about three and a half phone screens down. The assertion requires the bar to be
  // ON SCREEN - a non-zero box below the fold passes a check that only asks whether it exists.
  R11dirty: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          unit: 'page',
          reason: 'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    clicks: 'css=[data-perm-group="sales"] label',
    assert: `(() => {
      const bar = document.querySelector('[data-save-bar="sticky"]');
      const save = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === 'حفظ الصلاحيات');
      const status = Array.from(document.querySelectorAll('[role="status"]')).map((x) => (x.textContent || '').trim());
      const b = bar ? bar.getBoundingClientRect() : null;
      const onScreen = Boolean(b && b.top >= 0 && b.bottom <= window.innerHeight && b.width > 0);
      return {
        ok: Boolean(bar) && onScreen && !!save && save.disabled === false && status.some((x) => x.includes('تغييرات غير محفوظة')),
        bar: Boolean(bar),
        onScreen,
        saveDisabled: save ? save.disabled : null,
        status: status.join('|'),
      };
    })()`,
  },
  // ============================ /shortages (النواقص) ============================
  // The screen a pharmacist opens when a customer has asked for something the branch did not have.
  // Each state below asserts the thing its frame is supposed to show, so a variant that stopped
  // applying fails the run instead of writing a second photograph of the resting screen.
  //
  // A note on what these assertions deliberately do NOT assert: whether the customer's name and phone
  // are on screen. That is the finding this sweep is about, and an assertion that required it would
  // make the baseline unshootable - the instrument would refuse to photograph the defect. The frame
  // shows it; the fact table records it.
};
