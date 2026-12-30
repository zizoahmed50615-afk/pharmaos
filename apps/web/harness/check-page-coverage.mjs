// A shipped route with no harness page is a screen nothing has ever looked at.
//
// THE DEFECT THIS EXISTS FOR, measured 30 December 2026. apps/web/harness/target-size-pages.json is the
// register of every route in src/app and what the harness can render for it, and it carried
// `"/inventory/opening": { "unreachable": "no harness page." }` while entry.tsx had carried
// `opening: () => <OpeningBalancesPage />` for hours. The gate read the register, printed NOT COVERED for
// a screen it could have swept, and the screen went unmeasured by every rendered gate - target size,
// contrast, below-fold - because one line in a JSON file said something false. The same file says
// `"/devices": { "unreachable": "no harness page." }` and PAGES has a `devices` key too.
//
// A register that nobody checks against the thing it describes is a claim, not a measurement. So this
// compares the three lists that have to agree and fails when they do not:
//
//   1. the routes the app ships            (src/app/**/page.tsx)
//   2. the pages the harness can render     (PAGES in harness/entry.tsx)
//   3. the mapping the gates read           (harness/target-size-pages.json)
//
// The three findings it can produce, each a different lie:
//
//   * a route in no column of the mapping - a screen the population does not know exists;
//   * a harness page that no route maps to - a page that renders and measures nothing;
//   * an `unreachable` whose own reason says "no harness page" while PAGES has one by that name - the
//     defect above, and the only one of the three that was already costing measurement when it was found.
//
// WHAT IT DOES NOT DECIDE. Whether a route SHOULD have a harness page. Some routes cannot be rendered
// without a route param or a fixture family that does not exist yet, and `unreachable` with a reason is
// the honest answer for those. This gate only refuses an unreachable that is contradicted by the harness
// itself, and a route that is in neither list.

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = resolve(HERE, '..');
const APP = join(WEB, 'src', 'app');
const ENTRY = join(HERE, 'entry.tsx');
const MAPPING = join(HERE, 'target-size-pages.json');

const ROUTE_GROUPS = /^\(.+\)$/;

// THE PAGES THAT ARE NOT A ROUTE, WITH THE REASON EACH ONE EXISTS. A print view, a receipt, a card and an
// exchange slip are rendered by the harness because a gate has to measure them, and they are reached from
// another screen rather than by a URL a pharmacy types - so no route maps to them and that is correct.
// The list is by name and each entry says what it is; a page added here without a reason is a page that
// stopped being measured, which is the defect this file exists to find.
const NOT_A_ROUTE = new Map([
  ['license', 'the licence recovery screen, reached from the login form rather than by a route of its own'],
  ['rxprint', 'a prescription print view, reached from the prescription screen'],
  ['zreport', 'the Z report print view, reached from the cashier screen'],
  ['receipt', 'a sale receipt, reached from the sale it belongs to'],
  ['exchange', 'an exchange slip, reached from the return it belongs to'],
  ['card', 'a customer card, reached from the customer it belongs to'],
  ['designGrid', 'the design page in its grid state, reached from /design'],
]);

/** Every route the app ships, from the file tree rather than from a list somebody maintains. */
function shippedRoutes(dir = APP) {
  const routes = [];
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      routes.push(...shippedRoutes(path));
    } else if (name === 'page.tsx') {
      const parts = relative(APP, dir)
        .split('/')
        .filter((part) => part && !ROUTE_GROUPS.test(part));
      routes.push(`/${parts.join('/')}`.replace(/\/$/, '') || '/');
    }
  }
  return [...new Set(routes)].sort();
}

/** The pages the harness can render, read out of the registry it actually uses. */
function harnessPages() {
  const source = readFileSync(ENTRY, 'utf8');
  const start = source.indexOf('const PAGES: Record<string, () => React.ReactElement> = {');
  if (start === -1) {
    throw new Error('PAGES is not declared in harness/entry.tsx as this gate expects');
  }
  const body = source.slice(start, source.indexOf('\n};', start));
  const keys = [...body.matchAll(/^ {2}([A-Za-z][\w-]*):/gm)].map((m) => m[1]);
  if (keys.length === 0) throw new Error('PAGES parsed to zero keys - the registry changed shape');
  return keys;
}

const mapping = JSON.parse(readFileSync(MAPPING, 'utf8')).mapping;
const routes = shippedRoutes();
const pages = harnessPages();
const mapped = Object.keys(mapping);
const used = new Set(Object.values(mapping).filter((v) => typeof v === 'string'));

const findings = [];

// 1. A ROUTE IN NEITHER COLUMN IS A SCREEN THE POPULATION DOES NOT KNOW EXISTS.
const unmapped = routes.filter((route) => !mapped.includes(route));
for (const route of unmapped) {
  findings.push(
    `${route}: ships a page and appears in no column of target-size-pages.json - map it to a harness page, or name it unreachable WITH the reason it cannot be rendered`,
  );
}

// 2. A PAGE NO ROUTE MAPS TO RENDERS AND MEASURES NOTHING - unless it is one of the declared non-routes.
for (const page of pages) {
  if (!used.has(page) && !NOT_A_ROUTE.has(page)) {
    findings.push(
      `${page}: harness/entry.tsx can render this page and no route in target-size-pages.json maps to it, so every rendered gate that reads the mapping skips it`,
    );
  }
}

// 3. THE DEFECT: "no harness page" while the harness has one by that name.
for (const [route, value] of Object.entries(mapping)) {
  if (typeof value !== 'object' || !value?.unreachable) continue;
  if (!/no harness page/i.test(String(value.unreachable))) continue;
  const last = route.split('/').filter(Boolean).pop() ?? '';
  // BY NAME, AND ONLY WHEN NO OTHER ROUTE ALREADY OWNS THAT PAGE. /purchases/returns is unreachable and
  // the harness has a `returns` page, but that page is /returns - a different screen - so the name alone
  // is not evidence. An unowned page with this route's name is.
  const byName = pages.find((page) => page === last && !used.has(page));
  if (byName) {
    findings.push(
      `${route}: mapped unreachable with the reason "${value.unreachable}", and harness/entry.tsx has a page named "${byName}" - the reason is false and the screen is measured by nothing`,
    );
  }
}

if (findings.length) {
  console.error(`✖ page coverage: ${findings.length} finding(s)\n  ${findings.join('\n  ')}`);
  process.exit(1);
}

console.log(
  `✓ page coverage: ${routes.length} shipped route(s), ${pages.length} harness page(s), ${mapped.length} mapped, ` +
    `${mapped.length - used.size} unreachable with a reason. Every route is in one column, every harness page is ` +
    'reachable from a route, and no unreachable is contradicted by the harness.',
);
