/**
 * THE STATE REGISTRY IS ONE FILE PER PAGE. Read this before adding a state.
 *
 *   harness/states/<page>.mjs   that page's states and nothing else. A lane adds its own file and
 *                               never touches another screen's.
 *   harness/states/_shared.mjs  this file: the declarations more than one page needs.
 *   harness/states.mjs          the import list and the spread. The QUEUE owns it, like GATES,
 *                               check:all and plant-audit - a lane sends the file name, not an edit.
 *
 * TWO THINGS THAT COST A LANE AN HOUR IF IT DOES NOT KNOW THEM:
 *
 *   1. A SHARED DECLARATION MUST BE EXPORTED. `AUDIT_SHEET_DUPLICATES` arrived in this header as a
 *      bare `const`, and the failure was a runtime `does not provide an export named ...` with no
 *      parse error to point at it. If a page file needs it, `export const` it here.
 *
 *   2. THIS FILE IS ONE DIRECTORY BELOW harness/, so its own imports go up one level:
 *      `from '../rendered-node.mjs'`, not `./rendered-node.mjs`.
 *
 * WHY IT IS SPLIT AT ALL: a union of two STATES objects can produce a file that parses and declares
 * the wrong state for someone else's screen - a conflict whose wrong resolution is invisible. One
 * file per page makes that impossible rather than unlikely.
 */

import { renderedNode } from '../rendered-node.mjs';

export const visibleAssertion = (assertion) =>
  `(${assertion.toString()})(${renderedNode.toString()})`;

/**
 * ONE DEFINITION OF "A RAW IDENTIFIER", FOR EVERY FRAME THAT SWEEPS FOR ONE.
 *
 * The audit sheet's assertion caught `discount_amount` in a row's reference column, and the panel
 * printed the same key in the details block - a second <tr> with one colSpan cell, which is not a
 * row, so the row's cells were the wrong population. Two frames now sweep with this one function
 * instead of two regexes that drift: A1pop over the sheet with the block closed, A8details over the
 * block cell and over the sheet with it open. It returns the number of text nodes it read beside
 * its hits, because a sweep that prints only its findings cannot be checked for having looked.
 *
 * A LITERAL ISLAND IS NOT A RAW KEY. A stored code the product cannot name is printed inside
 * <code> or a [data-i18n-code] element - the product saying "this is a stored name", the same skip
 * check-raw-keys.mjs makes - so those nodes are not read. Everything else in the population is.
 */
export const rawIdentifierSweep = (root) => {
  // Two shapes, one cause: a snake_case fragment (`discount_amount`, `opening_approve`) and an
  // `audit.` namespace key are both the product printing a stored name where a person reads words.
  const SNAKE = /[a-z][a-z0-9]*(?:_[a-z0-9]+)+/g;
  const NAMESPACE = /audit\./;
  const hits = [];
  let nodes = 0;
  if (!root) return { nodes, hits };
  const walker = document.createTreeWalker(root, window.NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!parent || parent.closest('code, [data-i18n-code]')) continue;
    const value = (node.textContent || '').trim();
    if (!value) continue;
    nodes += 1;
    const snake = value.match(SNAKE);
    if (snake) hits.push(...snake);
    else if (NAMESPACE.test(value)) hits.push(value.slice(0, 40));
  }
  return { nodes, hits };
};

export const OV_DUPLICATES = {
  text: [
    {
      pattern: 'الدواء',
      reason:
        'the filter control is labelled with the noun and the table heads a column with it; two different things - a control you type into and a column you read - told apart by position and control, not a repeated rendering',
    },
  ],
};

export const AUDIT_SHEET_DUPLICATES = [
  {
    pattern: 'mostafa',
    reason:
      'five of the twelve entries were done by the same person, and each row names its own actor; five rows naming one person are five facts.',
  },
  {
    pattern: '1,204',
    reason:
      'the newest-entry tile and the first row say the same number because the newest entry is the first row; both are labelled.',
  },
  {
    // READ IN THE PAGE, NOT AT IMPORT. `window` does not exist when Node imports this module, so a
    // `window.say(...)` evaluated here threw ReferenceError and took the harness render down with it -
    // CI, 22 Dec, step 13, the first run that rendered the bundle before the gates. A getter defers the
    // read to whoever asks for the pattern, which is code running in the page.
    get pattern() {
      return globalThis.window?.say?.('audit.col_action') ?? 'audit.col_action';
    },
    reason:
      'the column header names the column and the filter label names the control that narrows it: two different things a reader expects to be called the same thing.',
  },
  {
    get pattern() {
      return globalThis.window?.say?.('audit.meta.username') ?? 'audit.meta.username';
    },
    reason:
      'the column header names the column and the filter label names the control that narrows it; the same word, two different jobs.',
  },
  {
    pattern: 'الفرع',
    reason:
      'the column header names the column and the filter label names the control that narrows it; the same word, two different jobs.',
  },
];
