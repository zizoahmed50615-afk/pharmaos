/**
 * /about - the screen that answers a support call.
 *
 * WHY THIS FILE EXISTS. Until tonight /about had no states at all, which means every frame anyone held
 * of it was the resting one: a credits page. A screen with one state cannot be scored, and the one
 * state it did have answered nothing a support call asks - no version, no build, no licence state, no
 * device code. Each state below is an answer the API can genuinely give, and each one asserts the facts
 * a person would read out on the phone.
 *
 * THE ASSERTIONS COUNT FACTS, NOT CONTROLS. A frame that shows a card with the right heading and an
 * empty body is the defect these states exist to catch, so every one of them reads the value it claims
 * is there: the version string, the build id, the device code, the date, the count.
 *
 * THE DEVICE CODE IS ALSO A POSITION CLAIM. At 390 the reader gets one screenful, and a support fact
 * below the fold is a fact the reader has to hunt for on a phone call. `deviceTop` is measured against
 * the viewport, so the frame and the number describe the same load.
 */

const FACT = (needle) => `document.body.innerText.includes(${JSON.stringify(needle)})`;

// A SENTENCE THE PRODUCT OWNS IS READ FROM THE PRODUCT, NOT PINNED HERE. `SAY('key')` builds the same
// check as FACT, but the needle comes from the dictionary at run time through `window.say`, which
// entry.tsx resolves from the same dictionaries the screens render from and returns a loud sentinel
// for a key that does not exist. The element is still named and still checked - what changed is that
// improving a sentence no longer reds this state.
const SAY = (key) => `document.body.innerText.includes(window.say(${JSON.stringify(key)}))`;

export const aboutStates = {
  // A LICENSED DEVICE, WHICH IS WHAT ALMOST EVERY TILL IS. Version, build id, the running state, the
  // date, the count and the device code - the six facts a support call starts with, on one screen, for
  // a cashier who holds no settings permission.
  AB1licensed: {
    page: 'about',
    assert: `(() => {
      const text = document.body.innerText;
      const version = ${FACT('1.1.0')};
      const build = /[0-9a-f]{12}/.test(text);
      const state = ${FACT('نشط')};
      const until = ${FACT('14/08/2027')};
      const days = ${FACT('238')};
      const device = ${FACT('HW-4F19-A2C7')};
      const code = Array.from(document.querySelectorAll('span')).find((s) => (s.textContent || '').trim() === 'HW-4F19-A2C7');
      const deviceTop = code ? Math.round(code.getBoundingClientRect().top) : null;
      const inFirstScreen = deviceTop !== null && deviceTop < window.innerHeight;
      return { ok: version && build && state && until && days && device && inFirstScreen,
               version, build, state, until, days, device, deviceTop, viewport: window.innerHeight };
    })()`,
  },

  // AN EXPIRED LICENCE, WHICH IS THE STATE THE LADDER KEEPS USABLE. The first version of this file had an
  // `unlicensed` state here and the capture refused it: an unlicensed device never reaches /about, because
  // the shell's licence gate re-gates on any status outside active/grace/read_only and renders its own
  // full-screen recovery card. Read-only is the reachable one - the till still opens, the pharmacist still
  // needs the device code to ask for a renewal, and the card must not print «صالح حتى» beside an expiry.
  AB2readOnly: {
    page: 'about',
    query: 'about-readonly',
    assert: `(() => {
      const text = document.body.innerText;
      // THE WORDING IS READ FROM THE DICTIONARY, NOT COPIED FROM IT. A pin that holds a
      // copy of a sentence the product owns is a second author for that sentence: it goes red
      // whenever the copy improves, which is the opposite of what this state is testing.
      const state = ${SAY('settings.software_license.st_read_only_unspecified')};
      const expired = ${SAY('settings.software_license.expired_at')};
      const date = ${FACT('15/12/2026')};
      const validUntil = ${SAY('settings.software_license.valid_until')};
      const device = ${FACT('HW-4F19-A2C7')};
      return { ok: state && expired && date && !validUntil && device, state, expired, date, validUntil, device };
    })()`,
  },

  // A LICENCE INSIDE ITS LAST TWO WEEKS. The count is the fact that decides whether the owner renews
  // today or next month, so it has to be a number on the screen and not a date the reader subtracts.
  AB3expiring: {
    page: 'about',
    query: 'about-expiring',
    assert: `(() => {
      const text = document.body.innerText;
      const state = ${FACT('نشط')};
      const until = ${FACT('31/12/2026')};
      const days = ${FACT('12')};
      const warning = ${FACT('تواصل مع المطور للتجديد')};
      return { ok: state && until && days && warning, state, until, days, warning };
    })()`,
  },

  // IN GRACE: the licence has run out and the device still works. The two facts that must not
  // contradict each other are the state and the date - «صالح حتى» beside «فترة سماح» is the same lie the
  // settings card had to fix, and this screen would repeat it by copying the wording without the rule.
  AB4grace: {
    page: 'about',
    query: 'about-grace',
    assert: `(() => {
      const text = document.body.innerText;
      const state = ${SAY('settings.software_license.st_grace')};
      const expired = ${SAY('settings.software_license.expired_at')};
      const validUntil = ${SAY('settings.software_license.valid_until')};
      const days = ${FACT('باقي')};
      const warning = ${FACT('فترة السماح')};
      return { ok: state && expired && !validUntil && days && warning, state, expired, validUntil, days, warning };
    })()`,
  },

  // A LICENCE RUNNING ON A MACHINE IT WAS NOT ISSUED FOR. The API has always sent this and no screen
  // said it. It is an alert, and it names the day the device stops.
  AB5mismatch: {
    page: 'about',
    query: 'about-mismatch',
    assert: `(() => {
      const alert = document.querySelector('[role="alert"]');
      const text = alert ? alert.textContent || '' : '';
      const namesIt = text.includes(window.say('about.license_mismatch'));
      const namesDay = text.includes('05/01/2027');
      const device = document.body.innerText.includes('HW-4F19-A2C7');
      // THE DATE THE DEVICE WILL NEVER REACH IS NOT PRINTED. The card said «صالح حتى 31/03/2027» and
      // «باقي 102 يوم» under an alert that says it stops on 05/01/2027 - two answers to the card's only
      // question, and the second one wrong.
      const noLicenceDate = !text.includes(window.say('settings.software_license.valid_until')) && !text.includes('31/03/2027') && !text.includes('102');
      return { ok: namesIt && namesDay && device && noLicenceDate, namesIt, namesDay, device, noLicenceDate, text: text.replace(/\\s+/g, ' ').trim().slice(0, 120) };
    })()`,
  },

  // THE READ FAILS. The one outcome that must not look like an unlicensed device: an error branch that
  // renders as a blank card reads as "you have no licence", which is a support call about the wrong
  // thing. The assertion asks for the sentence that names what failed AND the retry that can fix it.
  AB6readFailed: {
    page: 'about',
    error: '/api/v1/license/status',
    assert: `(() => {
      const text = document.body.innerText;
      const named = document.body.innerText.includes(window.say('about.license_read_failed'));
      const retry = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === window.say('variances.retry'));
      const noFakeState = !text.includes(window.say('settings.software_license.st_unlicensed'));
      const version = text.includes('1.1.0');
      // THE CODE PRINTS THROUGH THE FAILED READ, which is the whole point of the split: the status read
      // failed, and the identifier a support call opens with is still on the screen. It comes from its
      // own allowlisted read (GET /api/v1/license/device), not from the read that just failed.
      const device = ${FACT('HW-4F19-A2C7')};
      const codeRow = Array.from(document.querySelectorAll('span')).find((s) => (s.textContent || '').trim() === 'HW-4F19-A2C7');
      const deviceTop = codeRow ? Math.round(codeRow.getBoundingClientRect().top) : null;
      const inFirstScreen = deviceTop !== null && deviceTop < window.innerHeight;
      // AND THE FAILURE IS STILL NAMED: the sentence and the retry are asserted WITH the code, never
      // instead of it, so a code printed here cannot turn a failed read into a successful one.
      return { ok: named && retry && noFakeState && version && device && inFirstScreen,
               named, retry, noFakeState, version, device, deviceTop, viewport: window.innerHeight };
    })()`,
  },

  // THE FOOT OF THE PAGE, WHICH NO FRAME HAD EVER REACHED. The credits are a licence condition - CC BY 4.0
  // asks for the attribution to travel with the data - and the GitHub and NLM URIs are what a support call
  // reads out or a person types in. `main` runs 891 of 1385 at 1440 and 780 of 1842 at 390, so 494px and
  // 1,062px of the page had no frame in any state, width or theme. `scroll: 'bottom'` is the harness's own
  // form for exactly this: it scrolls `main`, which is the container this shell actually scrolls, and it
  // polls until the content is tall enough - a bare offset reached nothing and a selector needs a hook the
  // shared Card does not forward.
  AB7credits: {
    page: 'about',
    scroll: 'bottom',
    assert: `(() => {
      const text = document.body.innerText;
      const catalog = text.includes('eg-drugs');
      const rxnorm = text.includes('RxNorm');
      const notice = text.includes('National Library of Medicine');
      const uri = text.includes('github.com/mahmoudfalous/eg-drugs') && text.includes('nlm.nih.gov');
      const licence = text.includes(window.say('about.credits_catalog_licence'));
      const scroller = document.querySelector('main');
      const y = Math.round((scroller && scroller.scrollTop) || window.scrollY || 0);
      const atFoot = y > 200;
      return { ok: catalog && rxnorm && notice && uri && licence && atFoot, catalog, rxnorm, notice, uri, licence, atFoot, y };
    })()`,
  },

  // A DEVICE WHOSE IDENTITY COULD NOT BE COLLECTED. Reachable, not hypothetical: `hwid` is nullable on the
  // status endpoint and the API sends `hwid_unavailable` with it. The licence facts still render - the
  // licence is fine, the machine just cannot say who it is - and the row says so instead of vanishing,
  // which is the same distinction the failed read draws from the other side.
  AB8noHwid: {
    page: 'about',
    query: 'about-no-hwid',
    assert: `(() => {
      const text = document.body.innerText;
      const row = ${SAY('settings.software_license.hwid')};
      const unavailable = ${FACT('مش متاح')};
      const state = ${FACT('نشط')};
      // THE DATE IS THE VARIANT'S OWN. This state answers from about-no-hwid, whose body is
      // LICENCE_BASE (valid until 31/03/2027) - not the setup fixture's 14/08/2027 - so the assertion
      // was reading a date the state does not send, and the state could not go green however right the
      // screen was.
      const until = ${FACT('31/03/2027')};
      const noCode = !/[A-Z]{2}-[0-9A-F]{4}-[0-9A-F]{4}/.test(text);
      return { ok: row && unavailable && state && until && noCode, row, unavailable, state, until, noCode };
    })()`,
  },
};
