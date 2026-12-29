import { renderedNode } from '../rendered-node.mjs';

/**
 * The URL, the window and the role: what a capture is TOLD before it renders.
 *
 * Split out of `harness/entry.tsx` on 2026-12-19. Every one of these reads `window.location.search`, so
 * they are a module rather than a block of statements: the stub and the page map both need them, and the
 * page map is the file that is being split next. Nothing here decides what a state MEANS - that is the
 * state's declaration and its assertion - it only carries what the harness was asked for.
 */
export const params = new URLSearchParams(window.location.search);
// THE AUDIT SCREEN'S TWO DRIVEN EMPTIES LIVE IN THEIR STATES NOW. This file carried a driver for
// them: it set the field's value through the prototype setter and dispatched an input event, which
// is the path the harness already documents as a lie for a React controlled field - the page's own
// state never changed, so `audit-filtered` submitted an empty search and photographed the PERIOD
// empty state under a filtered state's name, and the assert caught it. Both states declare their
// own `clicks` (CDP's real text path), so there is nothing left for a URL-time driver to do, and a
// driver that duplicates a state's driving is a second way for the two to disagree.
// THE PERIOD-EMPTY STATE SETS THE PAGE'S OWN TWO DATE FIELDS. It is two interactions, and the
// general `type=` path is one field: the state cannot express "from, then to". The field is a
// controlled text box that formats DD/MM/YYYY, and this path was proved on it - the earlier
// `audit-filtered` driver beside it was NOT, because a search field's value set through the
// prototype setter never reached the page's state and the frame showed the period empty state
// under a filtered state's name. That state now types through CDP and submits itself.
if (params.get('query') === 'audit-past-window') {
  const setInput = (selector: string, text: string): boolean => {
    const el = document.querySelector(selector) as HTMLInputElement | null;
    if (!el) return false;
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    setter?.call(el, text);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  };
  setTimeout(() => {
    if (!setInput('#audit-from', '01/11/2026')) {
      markOpenMissing('#audit-from');
      return;
    }
    document.body.setAttribute('data-drive', 'from-set');
    setTimeout(() => {
      if (!setInput('#audit-to', '07/11/2026')) markOpenMissing('#audit-to');
    }, 200);
  }, 1600);
}

// ?router=1 mounts the shell with a real in-memory router (shims/next-navigation.ts)
// and routes by pathname, so the tab strip's own push() moves between screens the
// way it does in the product: leaving POS unmounts it, coming back mounts it again.
// Without this the harness's router answered every question with '/' and its push()
// did nothing, so "the sale survives leaving and returning" was measured on a page
// that never left. ?route=<path> seeds the starting screen.
// THE STATE HANDLERS BELOW OPEN PANELS BY CLICKING TEXT AND FINDING PLACEHOLDERS, AND THEY USED TO GIVE UP
// SILENTLY. A renamed button or a field behind a sheet meant the frame was the resting screen with a state name
// on it, and the only thing that could have said so was never set. `data-open-missing` is the harness's existing
// signal for exactly this - the URL `click=` and `type=` paths set it - and every named state now sets it too.
export const markOpenMissing = (what: string) => {
  document.body.setAttribute('data-open-missing', what);
};

export const waitForRendered = async (selector: string, matches?: (node: Element) => boolean) => {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const target = renderedNode(selector, matches);
    if (target) return target;
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  return undefined;
};

export const ROUTER_MODE = params.get('router') === '1';
if (ROUTER_MODE) {
  (window as unknown as { __HARNESS_ROUTE?: string }).__HARNESS_ROUTE =
    params.get('route') ?? '/pos';
}

// ?open=fullscreen puts the document in the fullscreen state the way the DOM
// tests do - the property and the event - because headless Chrome refuses a
// programmatic requestFullscreen without a real user gesture. Everything drawn
// after this is the product's own fullscreen path, not a second layout.
if (params.get('open') === 'fullscreen' || params.get('open') === 'fullscreen-bottom') {
  Object.defineProperty(document, 'fullscreenElement', {
    configurable: true,
    get: () => document.documentElement,
  });
}

// The large-button mode matters most at the bottom of the sale - the totals and
// the pay button - and a 1000px viewport cuts it off. This scrolls the shell's
// own scroll container, the one the app uses, so the second capture shows the
// end of the same screen rather than a second layout.
if (params.get('open') === 'fullscreen-bottom') {
  setTimeout(() => {
    const main = document.querySelector('main');
    main?.scrollTo(0, main.scrollHeight);
  }, 1500);
}
// A CAPTURE THAT MUST SHOW THE ROWS RATHER THAN THE TOP OF THE SCREEN. The variance screen's card list
// sits below the filter card at 390, so a narrow frame of the top of that page shows the filters and no
// figures at all - and the figures are the screen. `scroll=rows` scrolls the first rendered row or card
// into view, so the offset comes from the layout instead of from a number typed for one width and one
// font. The assertion for any state that uses it requires the row to be ON SCREEN, not merely rendered:
// an element below the fold has a non-zero box and passes a query that only asks whether it exists.
// THE BASELINE FIXTURE, FOR A MATCHED A/B. A comparison between two packs whose fixtures differ is a
// comparison between two sets of rows, not two screens: the baseline set had no 4.1650 row, so its
// totals read 695.50 where this tree's read 610.16. `?fixture=baseline` drops the rows added after the
// baseline and nothing else, so the pair differs in the code under test and in nothing a judge can see.
export const BASELINE_FIXTURE = params.get('fixture') === 'baseline';
// THE OLD ARITHMETIC, FOR A PAIR WHOSE ONLY DIFFERENCE IS THE DEFECT. `?arith=old` reproduces the two
// conventions the baseline shipped: a cell rounded by `toFixed` (a binary float, which rounds 4.165
// DOWN) and a total summed from the unrounded products and rounded half away from zero, which is the
// SQL the baseline ran. The new mode is the product's rule: one rounding, half up, and a total made of
// the cells. Everything else about the two frames is identical by construction.
export const OLD_ARITH = params.get('arith') === 'old';
export const SCROLL_TO = params.get('scroll');
// THE BOTTOM OF THE CART, WHERE THE QUESTION IS. The POS keeps its scroll in `main`, and the pay bar
// is pinned over the end of it. A frame of the top of a long cart cannot answer whether the last
// row's actions can be reached, because the last row is not in it - the answer needs the list at
// its true end, with the bar over it.
if (SCROLL_TO === 'bottom') {
  let bottomTries = 0;
  // THE CART HAS ITS OWN SCROLLER NOW, and scrolling `main` past it would photograph a page that
  // does not exist: when the cart body is bounded at lg, `main` no longer overflows at all and this
  // scrolled nothing while the frame still looked scrolled. The cart body is scrolled first, by its
  // own name; `main` stays in the loop for the widths where the page is still the scroller.
  const scrollToBottom = () => {
    const cartBody = document.querySelector('[data-pos-cart-scroll]');
    if (cartBody && cartBody.scrollHeight > cartBody.clientHeight + 1) {
      cartBody.scrollTo(0, cartBody.scrollHeight);
    }
    const main = document.querySelector('main');
    if (main) main.scrollTo(0, main.scrollHeight);
    bottomTries += 1;
    if (bottomTries < 30) setTimeout(scrollToBottom, 100);
  };
  setTimeout(scrollToBottom, 300);
}
// ONE LINE CLEAR, NOT THE END OF THE LIST. The cart's count of lines below the bar is only proven by
// a frame that differs from the rest frame by exactly one line: same cart, same width, same theme,
// scrolled by one row's own measured height, so one row has cleared the bar and the count has moved by
// one. A pixel offset typed for one width and one font would photograph a different cart. The height
// comes from the row the layout drew - the card below xl, the table row at xl and up.
if (SCROLL_TO === 'one-line') {
  let lineTries = 0;
  const clearOneLine = () => {
    const rows = Array.from(document.querySelectorAll('[data-pos-line-total]'))
      .filter((el) => el.getBoundingClientRect().height > 0)
      .map((el) => el.closest('[data-pos-line], tr'))
      .filter((el): el is Element => Boolean(el));
    if (!rows.length) {
      lineTries += 1;
      if (lineTries < 30) setTimeout(clearOneLine, 100);
      return;
    }
    const first = rows[0];
    if (!first) return;
    const height = first.getBoundingClientRect().height;
    const cartBody = document.querySelector('[data-pos-cart-scroll]');
    const scroller =
      cartBody && cartBody.scrollHeight > cartBody.clientHeight + 1
        ? cartBody
        : document.querySelector('main');
    if (scroller) scroller.scrollTop = Math.round(scroller.scrollTop + height);
    // RECORDED, so the state's assertion can tell this frame from the rest frame instead of assuming
    // which one it is holding.
    document.documentElement.setAttribute('data-one-line', String(Math.round(height)));
  };
  setTimeout(clearOneLine, 600);
}
// `scroll=to:<css selector>` is the same idea with the target named instead of guessed: a state whose
// evidence is a form at the bottom of a page cannot be framed by a pixel offset typed for one width and
// one font, and `rows`/`last` only know the variance screen's hooks. The element is found by the layout's
// own selector and centred, with the same polling, because a target that arrives with an answer is not in
// the DOM when the timer first fires.
export const SCROLL_SELECTOR = SCROLL_TO && SCROLL_TO.startsWith('to:') ? SCROLL_TO.slice(3) : null;
// A NAMED TARGET, BECAUSE THE THING THAT HAS TO BE IN THE PICTURE IS NOT ALWAYS A ROW. The loading
// spinner, the failed sentence with its retry, and the pager all sit below the filter card at 390, so a
// narrow frame of any of those states was a photograph of the header: three states, three identical
// images, and a frame that proves nothing while looking like evidence. `scroll=target:<name>` resolves
// to `[data-ov-<name>]` and centres the first one that has a box, so the offset comes from the layout
// rather than from a number typed for one width and one font.
export const SCROLL_TARGET = SCROLL_TO && SCROLL_TO.startsWith('target:') ? SCROLL_TO.slice(7) : '';
if (SCROLL_TO === 'rows' || SCROLL_TO === 'last' || SCROLL_SELECTOR || SCROLL_TARGET) {
  // Poll rather than fire once: the rows arrive with the answer, and an answer that lands after a single
  // timer would leave the frame at the top of the page with the assertion refusing it for a reason that
  // reads as a layout fault. `block: 'center'` puts the row in the middle of the viewport, so the frame
  // shows the row and the rows around it whatever the header's height turns out to be.
  let tries = 0;
  const scrollToRows = () => {
    // THE FIRST MATCH IN THE DOM IS NOT THE ONE ON SCREEN. The table and the card list are both rendered,
    // and the table comes first, so `querySelector('[data-ov-row], [data-ov-card]')` returns a row inside a
    // `display: none` wrapper at 390 - and scrollIntoView on a display:none element scrolls nothing, which
    // reads as a scroll that did not happen rather than as a target that is not on the page. Pick the first
    // element that actually has a box.
    const selector = SCROLL_SELECTOR
      ? SCROLL_SELECTOR
      : SCROLL_TARGET
        ? `[data-ov-${SCROLL_TARGET}]`
        : '[data-ov-card], [data-ov-row], [data-sh-row]';
    const drawn = Array.from(document.querySelectorAll(selector)).filter((el) => {
      const b = el.getBoundingClientRect();
      return b.width > 0 && b.height > 0;
    });
    // `last` exists because a state whose evidence is the LAST row - the one carrying the figure nobody
    // expects - is not served by centring the first one: the row it has to prove sits pages below it.
    const shown = SCROLL_TO === 'last' ? drawn[drawn.length - 1] : drawn[0];
    if (shown) {
      shown.scrollIntoView({ block: 'center' });
      return;
    }
    if (tries++ < 40) return void setTimeout(scrollToRows, 200);
    // A SCROLL THAT NEVER HAPPENED IS NOT A SCROLL THAT HAD NOTHING TO DO. The driver used to give up in
    // silence when its selector matched nothing on the page, and the frame then carried the state's name
    // at the top of the list.
    markOpenMissing(`scroll=${SCROLL_TO}: no row with a box to scroll to`);
  };
  setTimeout(scrollToRows, 600);
}
export const theme = params.get('theme') === 'dark' ? 'dark' : 'light';
// A scrolled capture: the only way to prove a sticky element stays put.
export const scrollY = Number(params.get('scroll') ?? 0);
if (scrollY > 0) {
  setTimeout(() => {
    document.querySelector('main')?.scrollTo(0, scrollY);
  }, 1500);
}
document.documentElement.setAttribute('data-theme', theme);
document.documentElement.setAttribute('dir', 'rtl');
document.documentElement.setAttribute('lang', 'ar');

export const ROLE_FOR_FIXTURES = params.get('role') ?? 'super_admin';
