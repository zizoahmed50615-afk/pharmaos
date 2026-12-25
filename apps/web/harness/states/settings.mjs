export const settingsStates = {
  // THE ACCENT SETS, on the card that carries them. The page is the card alone (`card` in
  // harness/entry.tsx) so a capture shows the swatches rather than the page they sit below the fold in.
  // Three facts, because each one is a different way this could be wrong: ten sets and not nine or
  // eleven, exactly one pressed, and NO free colour input - the wheel was rejected on 25 Dec, so an
  // input[type=color] appearing here would be the decision quietly reversed.
  C1accent: {
    page: 'card',
    assert: `(() => {
      const swatches = document.querySelectorAll('[data-accent-choice]').length;
      const inputs = document.querySelectorAll('input[type=color]').length;
      const pressed = document.querySelectorAll('[data-accent-choice][aria-pressed="true"]').length;
      return { ok: swatches === 10 && inputs === 0 && pressed === 1, swatches, inputs, pressed };
    })()`,
  },

  S1set: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
    page: 'settings',
    query: 'settings-cleared',
    assert: `(() => {
      const val = (label) => {
        const el = document.querySelector('input[aria-label="' + label + '"]');
        return el ? el.value : null;
      };
      const phone = val('الهاتف');
      const code = val('كود الفرع');
      const name = val('اسم الصيدلية');
      return { ok: phone === '' && code === '' && name === 'صيدلية النور', phone, code, name };
    })()`,
  },

  // S3 populated: the ordinary pharmacy, every field carrying what the row carries.
  S3set: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
    page: 'settings',
    assert: `(() => {
      const val = (label) => {
        const el = document.querySelector('input[aria-label="' + label + '"]');
        return el ? el.value : null;
      };
      const phone = val('الهاتف');
      const street = val('الشارع');
      const discount = val('الحد الأقصى للخصم (%)');
      return { ok: phone === '01001234567' && street === 'شارع الجيش' && discount === '10', phone, street, discount };
    })()`,
  },

  // S5 blocked: the licence flag is up. The card has never been rendered at either width.
  S5tamper: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
    page: 'settings',
    query: 'tamper',
    assert: `(() => {
      const text = document.body.innerText;
      const clear = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'مسح العلامة');
      const waiting = text.includes('لا يمكن المسح الآن');
      return { ok: text.includes('الجهاز موقوف') && clear && !waiting, clear, waiting };
    })()`,
  },

  // S5b the same flag with the clock still behind the high-water mark: the condition the
  // clearance waits for is a state of the device, not a field a person can fill.
  S5tamperWait: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
    page: 'settings',
    query: 'tamper-waiting',
    assert: `(() => {
      const text = document.body.innerText;
      const clear = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'مسح العلامة');
      const waiting = text.includes('لا يمكن المسح الآن');
      // The instant must be a TIME, not the API's ISO field: the raw string is the defect this
      // state was declared to catch, so the assertion is that it is gone.
      const namesTheInstant = !text.includes('T09:00:00') && text.includes('2026');
      return { ok: clear && waiting && namesTheInstant, clear, waiting, namesTheInstant };
    })()`,
  },

  // S10: an unexpected failure that says what KIND of failure it was, with the incident id, instead
  // of an incident id alone. A pharmacy whose first install fails can read this and tell someone.
  S8tamperCause: {
    page: 'settings',
    query: 'tamper-cause',
    assert: `(() => {
      const text = document.body.innerText;
      const namesCause = text.includes('سجل الترخيص تالف') && text.includes('42') && text.includes('hmac mismatch');
      const offersAccept = text.includes('قبول السجل التالف');
      const asksForNumber = !!document.querySelector('#tamper-accept-confirm');
      const noClearOnly = text.includes('المسح وحده لا يعالج هذا');
      return { ok: namesCause && offersAccept && asksForNumber && noClearOnly, namesCause, offersAccept, asksForNumber, noClearOnly };
    })()`,
  },

  // S9: the store is corrupt. The line is that this is NOT a pharmacy's to accept away: the screen
  // says support, and draws no acceptance control at all.
  S9tamperCorrupt: {
    page: 'settings',
    query: 'tamper-corrupt',
    assert: `(() => {
      const text = document.body.innerText;
      const saysSupport = text.includes('تواصل مع الدعم');
      const saysNotAcceptable = text.includes('لا تُعرض هنا أي خطوة قبول');
      const noControl = !document.querySelector('#tamper-accept-confirm');
      return { ok: saysSupport && saysNotAcceptable && noControl, saysSupport, saysNotAcceptable, noControl };
    })()`,
  },

  // S7 overlay: the clearance dialog, open, with both fields empty and the submit unable to
  // act. Focus must already be in the dialog.
  S7tamperModal: {
    duplicates: {
      text: [
        {
          pattern: 'HW-4F19-A2C7',
          reason:
            'the confirmation prints the record it is about to write, device code included, and the code is also on the screen behind it - that repetition IS the preview',
        },
        {
          pattern: 'كود الجهاز',
          reason: 'the label of the code in that same preview, for the same reason',
        },
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
    page: 'settings',
    query: 'tamper',
    clicks: 'text=مسح العلامة',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      if (!dialog) return { ok: false, dialog: false };
      const inputs = dialog.querySelectorAll('input');
      const submit = Array.from(dialog.querySelectorAll('button')).find((b) => b.textContent.trim() === 'امسح العلامة');
      const focused = document.activeElement ? document.activeElement.tagName + ':' + (document.activeElement.getAttribute('aria-label') || '') : '';
      return {
        ok: inputs.length === 2 && !!submit && submit.disabled === true && dialog.contains(document.activeElement),
        inputs: inputs.length,
        submitDisabled: submit ? submit.disabled : null,
        focused,
      };
    })()`,
  },

  // S8 error: the settings read failed. The page must not offer the form at all - a manager
  // saving a BLANK form over a real row is the loss this screen already guards against.
  S8setError: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
    page: 'settings',
    query: 'settings-error',
    assert: `(() => {
      const form = document.querySelector('input[aria-label="اسم الصيدلية"]');
      const retry = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'إعادة المحاولة');
      return { ok: !form && retry, form: !!form, retry };
    })()`,
  },

  // S9 pending: the read has not come back. Only the spinner is on screen.
  S9set: {
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
    page: 'settings',
    query: 'settings-loading',
    assert: `(() => {
      const status = document.querySelector('[role="status"]');
      const form = document.querySelector('input[aria-label="اسم الصيدلية"]');
      return { ok: !!status && !form, status: !!status, form: !!form };
    })()`,
  },

  // S3 read-only: a branch manager sees the screen and cannot edit it. settings.edit is
  // super_admin only, so this is the state a real pharmacy's manager meets.
  S3setReadOnly: {
    page: 'settings',
    role: 'branch_manager',
    // The change-password fields stay ENABLED by design (F-08: your own password, whoever you
    // are), so this checks the settings form's own first field, not every input on the page.
    assert: `(() => {
      const text = document.body.innerText;
      const save = Array.from(document.querySelectorAll('button')).some((b) => b.textContent.trim() === 'حفظ');
      const readonly = text.includes('للعرض فقط');
      const name = document.querySelector('input[aria-label="اسم الصيدلية"]');
      const formDisabled = !!name && name.disabled;
      return { ok: readonly && !save && formDisabled, readonly, save, formDisabled };
    })()`,
    duplicates: {
      text: [
        {
          pattern: 'الرئيسية',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen - recorded for the shell lane',
        },
      ],
    },
  },

  // S1 resting: nothing in the cart.
};
