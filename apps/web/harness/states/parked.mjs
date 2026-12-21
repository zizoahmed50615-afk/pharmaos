import { visibleAssertion } from './_shared.mjs';

// THE STATES A HELD SALE ACTUALLY REACHES. One resting state (S11, two open carts) was all this panel
// had, so nothing could be measured on an empty list, on a cart THIS till is holding, on a cart ANOTHER
// till is holding, on a row with no description/customer/total, or on a list long enough to scroll -
// and the last three are where a held sale is lost. Each declares ?parked=, so the fixture variant and
// the assertion that reads it cannot drift apart: a run cannot shoot the default list while its log
// claims the held-cart state.
//
// The assertions ask the DIALOG for its own text, and a driven state also refuses to pass when
// `data-open-missing` says its clicks matched nothing - a driver that clicked a hidden node would
// otherwise photograph the previous screen and call it the state it asked for.

export const parkedStates = {
  Perror: {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    // THE SELECTOR IS `error` ON THIS REGISTRY, NOT `fail`. The states came from a registry where the
    // failure path was declared as `fail`; here `fail` is not a declared selector, so the run answered
    // 200 from the fixture and the assertion photographed a working list while the log claimed a
    // failed one. `error` is the name render.mjs carries to ?fail=.
    error: '/api/v1/pos/parked',
    reachedBy: 'Open More, then Parked Sales, with the parked list answering 500.',
    assertionText:
      'The dialog says the list could not be read and offers a retry, and does NOT say there are no parked sales.',
    // A DRIVEN STATE MUST PROVE ITS CLICKS LANDED. `data-open-missing` is set on the body when a
    // click= or type= step matched nothing; a state that ignores it photographs the previous screen
    // and calls it the state it asked for.
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('المبيعات المعلّقة في هذا الفرع'),
      );
      const text = dialog?.innerText ?? '';
      const retry = Boolean(
        dialog && findRendered('button', (el) => el.innerText.trim() === 'إعادة المحاولة', dialog),
      );
      return {
        openMissing: om,
        ok: !om && Boolean(dialog && !text.includes('لا مبيعات معلّقة') && retry),
        dialog: Boolean(dialog),
        saysEmpty: text.includes('لا مبيعات معلّقة'),
        retry,
        text: text.slice(0, 120),
      };
    }),
  },
  Pempty: {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    parked: 'empty',
    error: '',
    reachedBy: 'Open More, then Parked Sales, with no parked sale in the branch.',
    assertionText: 'The dialog says there are no parked sales, and draws no row.',
    // A DRIVEN STATE MUST PROVE ITS CLICKS LANDED. `data-open-missing` is set on the body when a
    // click= or type= step matched nothing; a state that ignores it photographs the previous screen
    // and calls it the state it asked for.
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('المبيعات المعلّقة في هذا الفرع'),
      );
      const empty = Boolean(dialog?.innerText.includes('لا مبيعات معلّقة'));
      const rows = dialog ? dialog.querySelectorAll('tbody tr, [data-parked-cards] li').length : 0;
      return {
        ok: !om && Boolean(dialog && empty && rows === 0),
        dialog: Boolean(dialog),
        empty,
        rows,
      };
    }),
  },
  Phold: {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    parked: 'hold',
    error: '',
    reachedBy:
      'Open More, then Parked Sales, while this till holds one cart and another till holds another.',
    assertionText:
      'The dialog draws the open cart and the cart THIS till is holding, and says which of them is resumed.',
    // A DRIVEN STATE MUST PROVE ITS CLICKS LANDED. `data-open-missing` is set on the body when a
    // click= or type= step matched nothing; a state that ignores it photographs the previous screen
    // and calls it the state it asked for.
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('المبيعات المعلّقة في هذا الفرع'),
      );
      const text = dialog?.innerText ?? '';
      return {
        openMissing: om,
        ok: !om && Boolean(dialog && text.includes('سلة أم أحمد') && text.includes('طلب تليفون')),
        dialog: Boolean(dialog),
        mine: text.includes('سلة أم أحمد'),
        other: text.includes('فاتورة شركة النور'),
        cancelled: text.includes('سلة ملغاة'),
        statusBadge: text.includes('مستأنفة'),
      };
    }),
  },
  PholdCashier: {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    parked: 'hold',
    role: 'cashier',
    error: '',
    reachedBy:
      'Open More, then Parked Sales, as a CASHIER, while this till holds one cart and another till holds another.',
    assertionText:
      'The dialog names all three carts that exist, including the one another till is holding, and marks that one as held elsewhere.',
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('المبيعات المعلّقة في هذا الفرع'),
      );
      const text = dialog?.innerText ?? '';
      return {
        openMissing: om,
        ok:
          !om &&
          Boolean(dialog && text.includes('سلة أم أحمد') && text.includes('فاتورة شركة النور')),
        dialog: Boolean(dialog),
        mine: text.includes('سلة أم أحمد'),
        other: text.includes('فاتورة شركة النور'),
        heldBadge: text.includes('على كاشير آخر'),
      };
    }),
  },
  Pedge: {
    // THE SAME MEDICINE IN TWO CARTS IS TWO CARTS. The cart on the counter holds paracetamol and a
    // held cart holds paracetamol too, which is the most ordinary thing in a pharmacy: two customers,
    // two carts, one drug. The scan groups page-wide, so it reads that as one fact printed twice.
    // Declared here rather than changed in the fixture, because a fixture edited until a guard stops
    // complaining is a guard that has been turned off.
    duplicates: {
      text: [
        {
          pattern: 'باراسيتامول',
          reason:
            'two customers each have paracetamol in their cart - the one being rung and the one set aside; the same medicine in two sales is not one fact printed twice',
        },
      ],
    },
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    parked: 'edge',
    error: '',
    reachedBy:
      'Open More, then Parked Sales, with a cart that has no description, no customer and no total.',
    assertionText:
      'The dialog draws a row with no description as «بدون وصف», one with six lines as three names plus «و3 غيرها», and one with exactly four lines as three names plus «و1».',
    // A DRIVEN STATE MUST PROVE ITS CLICKS LANDED. `data-open-missing` is set on the body when a
    // click= or type= step matched nothing; a state that ignores it photographs the previous screen
    // and calls it the state it asked for.
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('المبيعات المعلّقة في هذا الفرع'),
      );
      const text = dialog?.innerText ?? '';
      return {
        openMissing: om,
        ok:
          !om &&
          Boolean(
            dialog &&
              text.includes('بدون وصف') &&
              text.includes('بدون عميل') &&
              text.includes('و3 غيرها') &&
              text.includes('و1 غيرها'),
          ),
        dialog: Boolean(dialog),
        noLabel: text.includes('بدون وصف'),
        noCustomer: text.includes('بدون عميل'),
        tail3: text.includes('و3 غيرها'),
        tail1: text.includes('و1 غيرها'),
      };
    }),
  },
  Pmany: {
    // THE SAME MEDICINE IN TWO CARTS IS TWO CARTS. The cart on the counter holds paracetamol and a
    // held cart holds paracetamol too, which is the most ordinary thing in a pharmacy: two customers,
    // two carts, one drug. The scan groups page-wide, so it reads that as one fact printed twice.
    // Declared here rather than changed in the fixture, because a fixture edited until a guard stops
    // complaining is a guard that has been turned off.
    duplicates: {
      text: [
        {
          pattern: 'باراسيتامول',
          reason:
            'two customers each have paracetamol in their cart - the one being rung and the one set aside; the same medicine in two sales is not one fact printed twice',
        },
      ],
    },
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked',
    parked: 'many',
    error: '',
    reachedBy: 'Open More, then Parked Sales, with twelve carts waiting in the branch.',
    assertionText:
      'The dialog draws twelve rows and its own scroller rather than the page growing.',
    // A DRIVEN STATE MUST PROVE ITS CLICKS LANDED. `data-open-missing` is set on the body when a
    // click= or type= step matched nothing; a state that ignores it photographs the previous screen
    // and calls it the state it asked for.
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('المبيعات المعلّقة في هذا الفرع'),
      );
      const rows = dialog
        ? Array.from(dialog.querySelectorAll('tbody tr, [data-parked-cards] li')).filter((el) => {
            const b = el.getBoundingClientRect();
            return b.width > 0 && b.height > 0;
          }).length
        : 0;
      const scroller = dialog
        ? Array.from(dialog.querySelectorAll('*')).find((el) => {
            const c = getComputedStyle(el);
            return (
              (c.overflowY === 'auto' || c.overflowY === 'scroll') &&
              el.scrollHeight > el.clientHeight + 1
            );
          })
        : undefined;
      return {
        openMissing: om,
        ok: !om && Boolean(dialog && rows === 12),
        dialog: Boolean(dialog),
        rows,
        scroller: Boolean(scroller),
        scrollerClass: scroller ? scroller.className.toString().slice(0, 60) : '',
      };
    }),
  },
  // THE CONFIRMATION FOR A CART WITH NO RECORDED TOTAL. The money slot used to fall back to «بدون عميل»,
  // so the dialog told the cashier the cart had no customer in the place where the amount goes - a
  // sentence about the wrong fact, in the one dialog where they decide to destroy a customer's order.
  PdelNototal: {
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'parked-delete-confirm',
    parked: 'nototal',
    error: '',
    reachedBy: 'Open More, then Parked Sales, then press Delete on a cart parked without a total.',
    assertionText:
      'The confirmation names the cart and its item, says deletion is permanent, and says nothing about the customer in the place where the amount goes.',
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered(
        '[role="dialog"]',
        (el) => el.querySelector('h2')?.innerText === 'حذف البيع المعلّق',
      );
      const message = dialog?.innerText ?? '';
      const named = message.includes('انتظار العميل') && message.includes('باراسيتامول');
      const permanent = message.includes('لا يمكن استرجاعه');
      const noWrongFact = !message.includes('بدون عميل');
      return {
        openMissing: om,
        ok: !om && Boolean(dialog && named && permanent && noWrongFact),
        named,
        permanent,
        noWrongFact,
        message: message.slice(0, 160),
      };
    }),
  },
  Ppark: {
    // The control that OPENED the dialog and the control that confirms it carry the same words. The
    // opener is behind the overlay and not clickable while the dialog is open, and the dialog's own
    // title says what is being held, so a reader cannot act on the wrong one.
    duplicates: {
      text: [
        {
          pattern: 'تعليق البيع',
          reason:
            'the button that opened the dialog and the button that confirms it say the same thing; the opener sits behind the dialog and cannot be pressed while it is open',
        },
      ],
    },
    page: 'pos',
    route: '/pos',
    cart: 'payable',
    open: 'park',
    error: '',
    reachedBy: 'Press the park control with a payable cart on the counter.',
    assertionText:
      'The park dialog names the cart it is about to hold: its item count and its total.',
    // A DRIVEN STATE MUST PROVE ITS CLICKS LANDED. `data-open-missing` is set on the body when a
    // click= or type= step matched nothing; a state that ignores it photographs the previous screen
    // and calls it the state it asked for.
    assert: visibleAssertion((findRendered) => {
      const om = document.body.getAttribute('data-open-missing');
      const dialog = findRendered('[role="dialog"]', (el) =>
        el.querySelector('h2')?.innerText.includes('تعليق السلة الحالية'),
      );
      const text = dialog?.innerText ?? '';
      return {
        openMissing: om,
        ok:
          !om && Boolean(dialog && text.includes('إجمالي السلة') && text.includes('أصناف البيعة')),
        dialog: Boolean(dialog),
        total: text.includes('إجمالي السلة'),
        count: text.includes('أصناف البيعة'),
        hint: text.includes('التعليق لا يحجز مخزوناً'),
      };
    }),
  },
};
