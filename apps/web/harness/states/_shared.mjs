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
