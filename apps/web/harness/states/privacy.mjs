/**
 * /privacy - the two screens (plan 4.1), and the one thing the frames have to prove.
 *
 * THE STATE THAT MATTERS IS THE PREVIEW BEFORE THE BUTTON. 4.3's value is that a person is told what
 * survives the erasure BEFORE they press it, so the frame has to show three sentences at once: the
 * fields that will be cleared, the records that stay with their end date, and the marker the allergy
 * warning survives as (4.2). A frame of this screen with an empty clinical record would prove
 * nothing about the decision it exists for, which is why the fixture person carries one.
 *
 * THE ACCESS SCREEN IS ITS OWN STATE, because the two are different promises: one hands a person a
 * copy of what is held, the other ends their identity. A single frame cannot be both.
 *
 * THE ASSERTIONS COUNT FACTS, NOT CONTROLS: the marker text, a date five years out, the invoice
 * count, the notice version, the live consent. A card with the right heading and an empty body is
 * the defect these states exist to catch.
 */

const FACT = (needle) => `document.body.innerText.includes(${JSON.stringify(needle)})`;

// THE HARNESS ADDRESSES A RECORD WITH `id=` AND A SCREEN WITH `tab=`, both as plain params on the
// capture page's own URL - the same two the customer profile is mounted with.
const PERSON = 'cus-harness-0007';

export const privacyStates = {
  // THE ERASURE SCREEN, PREVIEW FIRST.
  PR1preview: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    // privacy.view is held by pharmacist, branch_manager and super_admin and by nobody else: the
    // default harness role does not have it, and the first frame was the permission refusal.
    role: 'pharmacist',
    id: PERSON,
    tab: 'erasure',
    assert: `(() => {
      const text = document.body.innerText;
      const scrub = ${FACT('سيُمسح')};
      const name = ${FACT('الاسم')};
      const keep = ${FACT('سيبقى')};
      const rows = ${FACT('7')};
      const until = ${FACT('2031')};
      const marker = ${FACT('حساسية مسجَّلة — هوية مسحوبة')};
      // The button exists, and it exists only because the preview said the erasure is possible.
      const button = Array.from(document.querySelectorAll('button')).some((b) =>
        (b.textContent || '').includes('امسح الهوية'),
      );
      // The marker is a warning, not one row in a wall: it has to be inside the preview card, above
      // the button.
      const markerEl = Array.from(document.querySelectorAll('p')).find((p) =>
        (p.textContent || '').includes('حساسية مسجَّلة'),
      );
      const markerTop = markerEl ? Math.round(markerEl.getBoundingClientRect().top) : null;
      const buttonEl = Array.from(document.querySelectorAll('button')).find((b) =>
        (b.textContent || '').includes('امسح الهوية'),
      );
      const buttonTop = buttonEl ? Math.round(buttonEl.getBoundingClientRect().top) : null;
      const beforeButton = markerTop !== null && buttonTop !== null && markerTop < buttonTop;
      return { ok: scrub && name && keep && rows && until && marker && button && beforeButton,
               scrub, name, keep, rows, until, marker, button, markerTop, buttonTop, beforeButton };
    })()`,
  },

  // THE FRAME THAT PROVES THE PRESS DID WHAT THE SCREEN SAID. Without it the preview is an
  // assertion: three sentences about what will survive, and nothing showing that the erasure then
  // left exactly that. The identity has to be gone from the page - her name and her phone both -
  // while the record classes keep their end dates and the allergy marker keeps its words with
  // nobody attached to them.
  PR3erased: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    role: 'pharmacist',
    id: 'cus-harness-erased',
    tab: 'erasure',
    // NAMELESS BY DESIGN, AND THE GATE IS TOLD SO. The composition gate refuses a run in which no tab
    // carried a record name, because that is an abstention rather than a pass. This state is the one
    // legitimate exception: the person it renders has been erased, so there is no name for the tab to
    // carry and a name in this frame would mean the erasure did not happen.
    nameless:
      'the person this state renders has had their identity erased, so no record name exists for a tab to carry - a named tab here would be the defect',
    assert: `(() => {
      const text = document.body.innerText;
      const erased = ${FACT('هوية هذا الشخص مسحوبة منذ')};
      const nameGone = !text.includes('هدى شعبان');
      const phoneGone = !text.includes('01001234567');
      const unnamed = ${FACT('شخص محذوف الهوية')};
      const keep = ${FACT('سيبقى')};
      const rows = ${FACT('7 سجلات')};
      const until = ${FACT('2031')};
      const marker = ${FACT('حساسية مسجَّلة — هوية مسحوبة')};
      const logged = ${FACT('سجل المحو')};
      const noButton = !Array.from(document.querySelectorAll('button')).some((b) =>
        (b.textContent || '').includes('امسح الهوية'),
      );
      const scrubList = ${FACT('سيُمسح')};
      return { ok: erased && nameGone && phoneGone && unnamed && keep && rows && until && marker &&
                   logged && noButton && !scrubList,
               erased, nameGone, phoneGone, unnamed, keep, rows, until, marker, logged, noButton,
               scrubList };
    })()`,
  },

  // THE ACCESS SCREEN: what we hold, the notice it was consented under, and the export as a link.
  PR2access: {
    page: 'privacy',
    router: '1',
    route: '/privacy',
    // privacy.view is held by pharmacist, branch_manager and super_admin and by nobody else: the
    // default harness role does not have it, and the first frame was the permission refusal.
    role: 'pharmacist',
    id: PERSON,
    assert: `(() => {
      const text = document.body.innerText;
      const exportLink = Array.from(document.querySelectorAll('a')).find((a) =>
        (a.textContent || '').includes('تنزيل CSV'),
      );
      const href = exportLink ? exportLink.getAttribute('href') : null;
      const isDocument = href !== null && href.includes('/access-export');
      const consent = ${FACT('المعالجة')};
      const live = ${FACT('سارية')};
      const notice = ${FACT('الإصدار 1')};
      const period = ${FACT('1826')};
      return { ok: isDocument && consent && live && notice && period,
               href, isDocument, consent, live, notice, period };
    })()`,
  },
};
