/**
 * The roles screen's states: person first, in four parts.
 *
 * A manager's question is never "what does branch_manager grant". It is "what can Sara do, and can
 * she also do this one thing". The nine states are the parts: the resting screen, a viewer, an empty
 * pharmacy, a failed read, the tick on with the form, a grant the server refuses, one person at 57
 * codes, a read that never answers, and the fourth section that defines a role and creates one.
 *
 * THE FRAMES FOUND WHAT THE ASSERTIONS COULD NOT. «حذف من المخزون» wrapped to a row that sat above
 * the «sales» heading and read as a sales permission - the DOM was correct and the layout was not.
 * That is why each group is now its own bordered block, and why the grouping assertion reads blocks
 * rather than trusting order.
 */

// THE LEGENDS HAVE TO BE IN THE VIEWPORT, NOT MERELY IN THE DOM.
//
// The roles screen was failed at 8/10 for fifteen raw namespace keys standing in legend positions,
// and the thing that let it survive two passes is that ZERO of the eighteen legends fell inside the
// viewport in any of the ten arms: the defect was measured from the DOM, never once looked at. So
// these states scroll to a run of groups and assert about what a person can see:
//   - at least one legend is inside the viewport (a pack that photographs none fails here);
//   - every visible legend's text contains Arabic;
//   - no visible legend is a bare namespace (`catalog`, `controlled_substances`, ...);
//   - every visible legend's own box sits inside the scroll container's visible rect, not just
//     inside the window - a legend painted under the sticky header is in the DOM, in the viewport
//     by rect and invisible to a reader.
// The visible prefixes and texts are recorded, so coverage is a number in the sidecar rather than a
// claim in a report.
const LEGEND_ASSERT = `(() => {
  // THE POPULATION IS "FULLY INSIDE THE SCROLL CONTAINER'S VISIBLE RECT", not "in the window by
  // rect". A legend painted under the sticky header, or straddling the bottom edge of main, passes
  // a window test and is not something a reader can read - which is the whole defect these states
  // exist for. So the visible set is defined by the container, and the ones that were in the window
  // but clipped by it are counted separately rather than silently dropped.
  const main = document.querySelector('main');
  const box = main ? main.getBoundingClientRect() : null;
  const inside = (el) => {
    const b = el.getBoundingClientRect();
    if (!b.width || !b.height) return false;
    if (!box) return b.top >= 0 && b.bottom <= window.innerHeight;
    return b.top >= box.top - 1 && b.bottom <= box.bottom + 1;
  };
  const groups = Array.from(document.querySelectorAll('[data-perm-group]'));
  const legends = groups
    .map((group) => ({ prefix: group.getAttribute('data-perm-group'), el: group.querySelector('legend') }))
    .filter((entry) => entry.el);
  const seen = legends.filter((entry) => inside(entry.el));
  const inWindowNotInContainer = legends.filter((entry) => {
    if (inside(entry.el)) return false;
    const b = entry.el.getBoundingClientRect();
    return b.width > 0 && b.height > 0 && b.bottom > 0 && b.top < window.innerHeight;
  });
  const texts = seen.map((entry) => (entry.el.textContent || '').trim());
  const arabic = texts.filter((text) => /[\u0600-\u06FF]/.test(text));
  const bare = texts.filter((text) => /^[a-z][a-z0-9_]*$/.test(text));
  return {
    ok: legends.length > 0 && seen.length > 0 && arabic.length === texts.length && bare.length === 0
      && !document.body.hasAttribute('data-open-missing'),
    legends: legends.length, legendsInView: seen.length,
    prefixesInView: seen.map((entry) => entry.prefix), texts, bare,
    clippedByContainer: inWindowNotInContainer.map((entry) => entry.prefix),
    clickMissed: document.body.hasAttribute('data-open-missing'),
  };
})()`;

// ONE STATE PER RUN OF GROUPS. The matrix is eighteen groups tall, so no single viewport holds them
// all: each state anchors on a group that was a raw key before 950deb9c, and between them every one
// of the fifteen is in frame at both widths and both themes. Anchors are the page's own elements, so
// the scroll lands where the group is rather than at an offset that happens to work at one width.
const legendState = (anchorPrefix, why) => ({
  page: 'roles',
  query: 'all-permissions',
  scroll: `to:[data-perm-group="${anchorPrefix}"]`,
  duplicates: {
    text: [
      {
        get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
        unit: 'page',
        reason:
          'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
      },
      {
        pattern: 'الأدوار والصلاحيات',
        unit: 'page',
        reason:
          'the page heading and one permission whose own name is the same words. In the all-permissions state the person holds every code, and that code is named «الأدوار والصلاحيات» - the same sentence in the heading and in a chip far below it, in a different role',
      },
    ],
  },
  note: why,
  assert: LEGEND_ASSERT,
});

export const rolesStates = {
  // TWO PEOPLE ON ONE ROLE. A role drawn once per holder would show the role twice; a second
  // assignment overwriting the first would show a count of one. Both are what a naive list does, and
  // this state asserts the card is keyed on the role: one card, a count of two, and the delete
  // control disabled with that count in its reason.
  R13duplicate: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    query: 'two-holders',
    assert: `(() => {
      const cards = document.querySelectorAll('[data-role="cashier"]').length;
      const card = document.querySelector('[data-role="cashier"]');
      const text = card ? card.innerText : '';
      const del = card ? Array.from(card.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === window.say('roles.deleteRole')) : null;
      return {
        // A HELD ROLE HAS NO DELETE CONTROL AT ALL - the reason takes its place, with the count in
        // it. The assertion is that the control is absent and the count is present, which is what
        // "this role is held by two people" looks like on this screen.
        ok: cards === 1 && text.includes('2') && !del,
        cards,
        counted: text.includes('2'),
        deletePresent: Boolean(del),
        deleteDisabled: del ? del.disabled : null,
      };
    })()`,
  },

  // A SEARCH THAT MATCHED NOBODY, WHICH IS NOT AN EMPTY PHARMACY. The screen said «مفيش مستخدمين في
  // الصيدلية دي» for both, and an owner reads that as his staff having lost their permissions. This
  // state types a name nobody has and requires the box that names the term and offers the way back.
  R12filtered: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    clicks: 'type=input[type="search"]::زياد',
    assert: `(() => {
      const box = document.querySelector('[data-empty-filtered]');
      const text = box ? box.innerText : '';
      const clear = box
        ? Array.from(box.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === window.say('roles.clearSearch'))
        : false;
      const people = document.querySelectorAll('[data-person]').length;
      const missing = document.body.getAttribute('data-open-missing');
      return {
        ok: Boolean(box) && text.includes('زياد') && clear && people === 0 && !missing,
        box: Boolean(box),
        named: text.includes('زياد'),
        clear,
        people,
        driveMissing: missing,
      };
    })()`,
  },

  // THE SCREEN REBUILT PERSON-FIRST, so its states are the parts. The old block shot a role list: a
  // wall of checkboxes per role, a create form, a delete confirmation. None of that exists now - the
  // owner's model is pick a person, see what they can do, then add an exception behind a tick - and a
  // state that asserts a control the screen no longer draws is a state that fails for the right
  // reason, which is how this block got rewritten rather than edited.

  // THE RESTING STATE, WHICH IS THE ONE A MANAGER ACTUALLY SEES. Three parts, three people, one
  // picked, four permissions with their sources, the tick off, and the form nowhere on the page.
  R1manager: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    assert: `(() => {
      const heads = Array.from(document.querySelectorAll('h2')).map((h) => (h.textContent || '').trim());
      const people = document.querySelectorAll('[data-person]').length;
      const rows = Array.from(document.querySelectorAll('[data-permission]')).map((e) => e.getAttribute('data-source'));
      const tick = document.querySelector('#roles-extras-toggle');
      const grant = Array.from(document.querySelectorAll('button')).some((b) => (b.textContent || '').trim() === window.say('roles.extraGrant'));
      const text = document.body.textContent || '';
      // THE ASSIGNMENT IS READ HERE AND CHANGED ON THE PERSON, SO THE STATE ASSERTS THE READ AND
      // THE WAY ACROSS - not a select this screen no longer owns.
      const roleShown = Boolean(document.querySelector('[data-current-role]'));
      const wayAcross = Array.from(document.querySelectorAll('a')).some((a) => (a.getAttribute('href') || '') === '/users');
      return {
        ok:
          heads.includes('١. اختيار المستخدم') &&
          heads.includes('٢. صلاحيته الفعلية') &&
          heads.includes('٣. إضافة صلاحيات') &&
          people === 3 &&
          rows.length === 4 &&
          rows.includes('grant') &&
          rows.includes('role') &&
          Boolean(tick) &&
          tick.checked === false &&
          !grant &&
          document.querySelectorAll('[data-redundant="true"]').length === 1 &&
          text.includes('تسوية جرد أول الشهر') &&
          roleShown &&
          wayAcross,
        heads: heads.join('|'),
        people,
        rows: rows.join(','),
        tick: tick ? tick.checked : null,
        grantButton: grant,
        redundantLabel: document.querySelectorAll('[data-redundant="true"]').length === 1,
        reasonShown: text.includes('تسوية جرد أول الشهر'),
        roleShown,
        wayAcross,
      };
    })()`,
  },

  // A PERSON WHO MAY READ AND NOT EDIT. Part 2 still answers - that is the question the screen exists
  // for - and neither the tick nor the role control is drawn.
  R2viewer: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    role: 'viewer',
    assert: `(() => {
      const tick = document.querySelector('#roles-extras-toggle');
      const roleSelect = document.querySelector('#person-role');
      const rows = document.querySelectorAll('[data-permission]').length;
      return { ok: !tick && !roleSelect && rows > 0, tick: Boolean(tick), roleSelect: Boolean(roleSelect), rows };
    })()`,
  },

  // THE PHARMACY WITH NOBODY IN IT YET. The empty state names the next action instead of the absence:
  // "add the first person on the users screen" rather than a blank card.
  R3empty: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    // AN EMPTY PHARMACY, ANSWERED BY THE ROLES LANE'S OWN VARIANT. `plant: '/api/v1/users'` was the
    // selector until the shared URL builder changed what `plant` carries: it now writes the value into
    // `&fail=` as well, and entry.tsx wants the path there and the kind in `&plant=`, so the state
    // answered 500 and this frame was a photograph of the error screen. The failure branch already has
    // its own state (R4error), and an empty list is not a failure: it is the answer.
    query: 'no-people',
    assert: `(() => {
      const text = document.body.textContent || '';
      const people = document.querySelectorAll('[data-person]').length;
      return { ok: text.includes(window.say('roles.empty')) && people === 0, people, empty: text.includes(window.say('roles.empty')) };
    })()`,
  },

  // A FAILED READ. It says the read failed and offers the retry, keeps its title, and does not
  // diagnose the device - the sentence that used to tell a pharmacist to check whether the pharmacy
  // program was running because one API call returned 500.
  R4error: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    error: '/api/v1/users',
    assert: `(() => {
      const retry = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === 'إعادة المحاولة');
      const title = Array.from(document.querySelectorAll('h1')).some((h) => (h.textContent || '').includes('الأدوار والصلاحيات'));
      const text = document.body.textContent || '';
      const diagnosis = text.includes('تأكد أن برنامج الصيدلية يعمل');
      const people = document.querySelectorAll('[data-person]').length;
      // DRAWN IS NOT ANNOUNCED. This state passed while the sentence was painted and the only live
      // region on it was an empty hidden one, so the assertion now reads the announcement itself: an
      // alert that carries the failure words and the way out, which is the path the grant refusal on
      // the same screen already used.
      const alerts = Array.from(document.querySelectorAll('[role="alert"]')).filter((el) => {
        const style = getComputedStyle(el);
        const shown = style.display !== 'none' && style.visibility !== 'hidden';
        return shown && (el.textContent || '').trim().length > 0;
      });
      const announced = alerts.some(
        (el) => (el.textContent || '').includes(window.say('common.load_failed')) && (el.textContent || '').includes('كلّم الدعم'),
      );
      return {
        ok: Boolean(retry) && title && !diagnosis && people === 0 && announced,
        retry: Boolean(retry),
        title,
        diagnosis,
        people,
        announced,
        alerts: alerts.length,
      };
    })()`,
  },

  // THE TICK ON, WHICH IS THE ONLY WAY THE FORM EXISTS. The state proves the gate opens a form that
  // was not there: code, reason, expiry, and a grant button that is disabled until the first two carry
  // something, because an empty code or a missing reason is a request the API refuses.
  R5extras: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    clicks: 'css=label[for="roles-extras-toggle"]',
    scroll: 'to:#extra-reason',
    assert: `(() => {
      const code = document.querySelector('#extra-code');
      const reason = document.querySelector('#extra-reason');
      const expiry = document.querySelector('#extra-expiry');
      const grant = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === window.say('roles.extraGrant'));
      const extras = document.querySelectorAll('[data-extra]').length;
      return {
        ok: Boolean(code) && Boolean(reason) && Boolean(expiry) && Boolean(grant) && grant.disabled === true && extras === 3,
        code: Boolean(code),
        reason: Boolean(reason),
        expiry: Boolean(expiry),
        grantDisabled: grant ? grant.disabled : null,
        extras,
      };
    })()`,
  },

  // THE GRANT THE SERVER REFUSES, reached by filling the form the way a person fills it: tick, choose,
  // type, press. The frame is the form's error branch, which no capture could reach before the
  // harness could drive a select.
  //
  // THE CODE IS `inventory.count`, AND IT HAS TO BE ONE THE PERSON DOES NOT HOLD - AND ONE THE FIXTURE
  // LISTS. The form offers only
  // what they lack - granting something they already have is the request the screen exists to prevent
  // - so the first version of this state selected `sales.discount`, which Sara holds as an extra. The
  // selection did not take, the select read back empty, and the harness refused the frame instead of
  // shooting the resting form under the state's name. The read-back is the reason that was visible.
  R6grantfail: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    query: 'grant-fails',
    clicks:
      'css=label[for="roles-extras-toggle"];select=#extra-code::inventory.add;type=#extra-reason::نسيت أكتب السبب;text=أضف الصلاحية',
    scroll: 'to:[role="alert"]',
    assert: `(() => {
      const alert = document.querySelector('[role="alert"]');
      const text = alert ? (alert.textContent || '').trim() : '';
      return { ok: Boolean(alert) && text.length > 0, alert: Boolean(alert), text };
    })()`,
  },

  // THE PERSON AT FULL DENSITY. The product ships 57 codes; a frame of four rows is a frame of a
  // sample reported as the population. This is the density question now that the list is a person's.
  R7dense: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
        {
          pattern: 'الأدوار والصلاحيات',
          unit: 'page',
          reason:
            'the page heading and one permission whose own name is the same words. In the all-permissions state the person holds every code, and that code is named «الأدوار والصلاحيات» - the same sentence in the heading and in a chip 5700px below it, in a different role',
        },
      ],
    },
    page: 'roles',
    query: 'all-permissions',
    // THE COUNT IS A RELATION, NOT A NUMBER. This asserted «57 صلاحية سارية» - a literal read off the
    // shared permission matrix on the day it was written - so when the matrix grew the state failed
    // while the screen was right: it prints «61 صلاحية سارية» beside 61 rows, which is the union
    // counting itself. The assertion now holds the relation the sentence exists for (the count is the
    // number of codes on screen) and cannot rot when a permission is added.
    assert: `(() => {
      const rows = document.querySelectorAll('[data-permission]').length;
      const grants = document.querySelectorAll('[data-permission][data-source="grant"]').length;
      const text = document.body.innerText || '';
      const said = (text.match(/(\\d+)\\s*صلاحية سارية/) || [])[1] || null;
      return {
        ok: rows >= 50 && grants >= 2 && said !== null && Number(said) === rows,
        rows, grants, said,
        unionCount: said !== null && Number(said) === rows,
      };
    })()`,
  },

  // THE FOURTH SECTION: what a role means, and the form that makes one. It sits below the person's
  // permissions because parts 1 to 3 are the person and this is the vocabulary they are described in.
  // The frame is the argument for the section existing: a role could be assigned and never made.
  R9roles: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    // THE SECTION'S OWN HEADING, NOT THE FORM INSIDE IT. This state is named for the section that makes
    // roles, and it anchored on #new-role-name, so the frame opened in the middle of the block with the
    // heading «٤. الأدوار وصلاحياتها» cropped above it. A blind judge compared this frame against one
    // whose heading was in view and called the boundary a difference between the two screens; it was
    // the crop. A frame that cannot show the thing it is named for is not evidence about it.
    scroll: 'to:#roles-title',
    assert: `(() => {
      const roles = document.querySelectorAll('[data-role]').length;
      const chips = document.querySelectorAll('[data-role] span[dir="ltr"]').length;
      const create = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === window.say('roles.createRole'));
      const warning = document.querySelector('[data-empty-role-warning]');
      const boxes = document.querySelectorAll('[data-new-role] input[type="checkbox"]').length;
      const groups = document.querySelectorAll('[data-perm-group]').length;
      // A GROUP HEADING THAT IS ONLY PAINTED IS A STRAY WORD. The boxes are inside a bordered block and
      // the block's name is text a sighted manager reads; without a binding a screen reader hears four
      // checkboxes and four group names with nothing joining them. So the state requires each group's
      // accessible name to COME FROM its own heading - a fieldset's legend, or role=group labelled by
      // the heading - and a group that loses that binding fails here instead of passing on paint.
      const bound = Array.from(document.querySelectorAll('[data-perm-group]')).map((el) => {
        const heading = el.querySelector('legend, h3');
        const headingText = heading ? (heading.textContent || '').trim() : '';
        const labelledby = el.getAttribute('aria-labelledby');
        const referenced = labelledby ? document.getElementById(labelledby) : null;
        const name = el.matches('fieldset')
          ? ((el.querySelector('legend') || { textContent: '' }).textContent || '').trim()
          : referenced
            ? (referenced.textContent || '').trim()
            : (el.getAttribute('aria-label') || '').trim();
        return { tag: el.tagName.toLowerCase(), headingText, name, ok: headingText.length > 0 && name === headingText };
      });
      const groupsBound = bound.length > 0 && bound.every((b) => b.ok);
      return {
        ok:
          roles >= 2 &&
          chips > 0 &&
          Boolean(create) &&
          create.disabled === true &&
          Boolean(warning) &&
          boxes > 0 &&
          groups >= 2 &&
          groupsBound,
        roles,
        chips,
        create: Boolean(create),
        createDisabled: create ? create.disabled : null,
        warning: Boolean(warning),
        boxes,
        groups,
        groupsBound,
        groupTags: bound.map((b) => b.tag).join(','),
        groupNames: bound.map((b) => b.name).join('|'),
      };
    })()`,
  },

  // A READ THAT NEVER ANSWERS. Not an error - a silence. The screen says it is still working rather
  // than drawing an empty pharmacy, which is the difference between "loading" and "you have no staff".
  R8loading: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    hang: '/api/v1/users',
    assert: `(() => {
      const status = document.querySelector('[role="status"]');
      const people = document.querySelectorAll('[data-person]').length;
      const text = document.body.textContent || '';
      return { ok: Boolean(status) && people === 0, status: Boolean(status), people, loadingText: text.includes('جارٍ التحميل') };
    })()`,
  },

  // EDITING A ROLE'S PERMISSIONS. The editor opens on the role's current grants, grouped the same way
  // the create form groups them, so the two forms teach one vocabulary.
  R10edit: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    scroll: 'to:[data-role-edit]',
    clicks: 'text=تعديل الصلاحيات',
    assert: `(() => {
      const editor = document.querySelector('[data-role-edit]');
      const boxes = editor ? editor.querySelectorAll('input[type="checkbox"]') : [];
      const checked = editor ? editor.querySelectorAll('input[type="checkbox"]:checked').length : 0;
      const save = Array.from(document.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === window.say('roles.savePerms'));
      const groups = editor ? editor.querySelectorAll('[data-perm-group]').length : 0;
      // Same requirement as R9roles, on the editor's own groups: the block's accessible name has to
      // come from its heading, or the four names are stray words beside four checkboxes.
      const bound = editor
        ? Array.from(editor.querySelectorAll('[data-perm-group]')).map((el) => {
            const heading = el.querySelector('legend, h3');
            const headingText = heading ? (heading.textContent || '').trim() : '';
            const labelledby = el.getAttribute('aria-labelledby');
            const referenced = labelledby ? document.getElementById(labelledby) : null;
            const name = el.matches('fieldset')
              ? ((el.querySelector('legend') || { textContent: '' }).textContent || '').trim()
              : referenced
                ? (referenced.textContent || '').trim()
                : (el.getAttribute('aria-label') || '').trim();
            return { tag: el.tagName.toLowerCase(), headingText, name, ok: headingText.length > 0 && name === headingText };
          })
        : [];
      const groupsBound = bound.length > 0 && bound.every((b) => b.ok);
      return {
        ok:
          Boolean(editor) &&
          boxes.length > 0 &&
          checked > 0 &&
          Boolean(save) &&
          save.disabled === false &&
          groups >= 2 &&
          groupsBound,
        editor: Boolean(editor),
        boxes: boxes.length,
        checked,
        save: Boolean(save),
        groups,
        groupsBound,
        groupTags: bound.map((b) => b.tag).join(','),
        groupNames: bound.map((b) => b.name).join('|'),
      };
    })()`,
  },

  // DELETING A ROLE, WITH ITS CONFIRMATION OPEN. The role has to be one nobody holds - the button is
  // disabled otherwise, and a disabled button is the state that says why.
  R11delete: {
    duplicates: {
      text: [
        {
          get pattern() {
          // READ IN THE PAGE: `window` does not exist when Node imports a state module, and a
          // `window.say(...)` here took the harness render down once already (22 Dec).
          return globalThis.window?.say?.('nav.dashboard') ?? 'nav.dashboard';
        },
          unit: 'page',
          reason:
            'the shell names the current page twice: a breadcrumb in the top bar and the open tab in the strip. Shell, not this screen',
        },
      ],
    },
    page: 'roles',
    query: 'deletable',
    clicks: 'text=حذف الدور',
    assert: `(() => {
      const dialog = document.querySelector('[role="dialog"]');
      const text = dialog ? (dialog.textContent || '') : '';
      const named = text.includes('كاتب مخزن');
      const buttons = dialog ? Array.from(dialog.querySelectorAll('button')).map((b) => (b.textContent || '').trim()) : [];
      return { ok: Boolean(dialog) && named && buttons.length >= 2, dialog: Boolean(dialog), named, buttons: buttons.join('|') };
    })()`,
  },
  // THE LEGENDS, IN FRAME. Anchored on the first group that was raw in each band of the matrix.
  R14legendsA: legendState(
    'catalog',
    'the first raw legend: catalog, compliance, controlled_substances',
  ),
  R15legendsB: legendState('finance', 'the middle band: finance, inventory, mobile, notifications'),
  R16legendsC: legendState(
    'notifications',
    'the second band: notifications, prescriptions, privacy, purchases',
  ),
  R17legendsD: legendState('purchases', 'the third band: purchases, receivables, reports, sales'),
  R18legendsE: legendState(
    'reports',
    'the last band: reports, sales, settings - the tail of the matrix',
  ),
};
