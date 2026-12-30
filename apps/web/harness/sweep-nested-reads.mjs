/**
 * A STATIC SWEEP FOR THE SHAPE THAT BLANKED TWO SCREENS: a nested read on a fetched payload.
 *
 * WHAT IT FOUND, on 2026-12-19, and why the distinction below is the whole point.
 *
 * A page binds a query's payload (`const x = useQuery(...).data`) and then reads `x.a.b` in the
 * render. If the endpoint answers 200 with a shape the page did not expect, `x.a` is undefined,
 * `.b` throws, and - with nothing above the page catching it - React unmounts the root. That is
 * how the cashier (`z.cash_in_session.total`) and the tills status screen (`status.name`) came
 * back with no header, no rail and an empty body at 1440 and at 390. `PageBoundary` in the shell
 * now stops the frame being erased; this sweep is how the rest of the class gets found.
 *
 * TWO SHAPES, AND THEY ARE DIFFERENT DEFECTS:
 *   HARD  `x.a.b`   - no optional chaining anywhere. Throws as soon as `x.a` is missing.
 *   HALF  `x?.a.b`  - the guard stops at the FIRST hop. Throws when `x` exists and `x.a` does
 *                     not, which is exactly the 200-of-the-wrong-shape case.
 *
 * AND A THIRD VARIANT, which reaches a screen as visible text and which no compiler can see:
 *
 *   t('setup.printer.why?.owner_said_no')      // the ?. is INSIDE the key string
 *
 * An optional chain inside a quoted key is not an optional chain - it is part of the name. `t()`
 * looks up a key that does not exist, returns it verbatim, and the pharmacist reads
 * `setup.printer.why?.owner_said_no` in a toast. This arrived on 2026-12-19 from exactly the edit
 * this sweep recommends: converting `printer.target.host` from HALF to HARD, the same pass put a
 * `?.` into the translation key one line below. `check:i18n` rule 3 (used-key existence) caught it,
 * and it is the reason to re-run that gate after any sweep like this one.
 *
 * HALF is the one a person reading for bugs passes over. The instance that made the point:
 *   if (printer?.target.configured && !host) {      // guarded
 *     ...printer.target.host...                     // unguarded, one line later
 * The eye reads the `?.` and stops. Report both shapes, and say which is which.
 *
 * THE DEFERRALS, recorded here because a deferral in a chat message is a deferral that gets lost.
 * Each of these is the same one-line change when its page is next touched, and none can erase the
 * shell now that the boundary is in the shell:
 *   apps/web/src/app/(app)/pos/page.tsx             draft `data.lines.length` sits behind
 *                                                   `if (!data) return;`, the rest behind
 *                                                   `altQuery.data &&` - read-only in effect.
 *   apps/web/src/app/(app)/alerts/page.tsx          `data?.pagination.total ?? 0` - HALF.
 *   apps/web/src/app/(app)/customers/page.tsx       `loyalty?.transactions.*` - HALF.
 *   apps/web/src/components/medication-editor.tsx   `detail.packaging.map` behind
 *                                                   `if (!detail) return;` - HALF in effect.
 *
 * THE INSTRUMENT'S LIMITS, written next to it because an instrument is only honest if its limit
 * is stated where it runs. This sweep sees identifiers bound from `Query.data` IN THE SAME FILE.
 * It cannot see:
 *   - a payload passed down as a prop and read in the child;
 *   - a payload renamed through a destructure (`const { eta } = state`), where the guarded name
 *     and the read name are no longer the same token.
 * Those two are covered by `PageBoundary` until someone reads the page. It also cannot tell a
 * guard that is in scope from one that is not: it looks for a guard on the same identifier in the
 * lines above, so a guard inside a sibling branch counts as a guard here.
 *
 * Usage: node harness/sweep-nested-reads.mjs [--root src]
 */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';

const argv = process.argv.slice(2);
const at = (flag, fallback) => {
  const i = argv.indexOf(flag);
  return i === -1 ? fallback : argv[i + 1];
};
const ROOT = at('--root', new URL('../src', import.meta.url).pathname);
// A COUNT IS NOT A GATE. This sweep printed "40 unguarded nested read(s)" and exited 0, so wiring it into
// the runner unchanged would have produced a green that certifies nothing - the shape this programme keeps
// finding. It now reads a ratchet with the number measured on a named commit and fails three ways: above the
// ratchet it names the new offenders, below it calls itself stale and requires the number to be lowered in
// the same commit, and a ratchet with no measured commit or no file at all is exit 2 with no verdict, because
// a number without provenance is how a defect becomes a policy.
const RATCHET = at('--ratchet', new URL('./nested-reads.ratchet.json', import.meta.url).pathname);

const BIND = /(?:const|let)\s+(\w+)\s*=\s*[^;\n]*?Query\.data\b/;
const GUARD = (name) => [
  `if\\s*\\(\\s*!${name}\\b`,
  `if\\s*\\(\\s*!${name}\\?`,
  `${name}\\s*===?\\s*undefined`,
  `\\b${name}\\s*===?\\s*undefined`,
  `${name}\\s*\\?\\s*\\.`,
];

const walk = (dir) =>
  readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });

let total = 0;
const SWEPT = walk(ROOT).filter((p) => p.endsWith('.tsx') && !p.includes('.test.'));
if (SWEPT.length === 0) {
  console.log(
    `FAIL: the sweep found no .tsx page under ${ROOT} - a glob that stopped matching is not a clean sweep`,
  );
  process.exit(1);
}
// A COMMENT AND A STRING LITERAL ARE NOT READS. Measured 30 Dec 2026, on a tree whose only two
// remaining findings were both prose: `t('setup.printer.why.owner_said_no')` is an i18n key whose
// NAME has the shape of a three-part read, and the tills list's guard is explained in a JSX comment
// that quotes the very expression the guard removed (`status.tills.map`). The instrument sent a
// reader to edit a translation key and a comment - and the comment had been written, in good faith,
// in the commit that fixed the read it describes, which then made the count it lowered off by one.
// Blanking comments and single/double-quoted literals before the match is not a relaxation: a read
// inside a quoted string is not code, and a template literal keeps its `${...}` visible, so a read
// written inside an interpolation is still counted. Line numbers are preserved (a block comment is
// blanked in place, newlines kept), so the file:line it prints still points at the read.
const stripNonCode = (source) =>
  source
    .replace(/\/\*[\s\S]*?\*\//g, (block) => block.replace(/[^\n]/g, ' '))
    .split('\n')
    .map((line) => line.replace(/'(?:[^'\\]|\\.)*'/g, "''").replace(/"(?:[^"\\]|\\.)*"/g, '""'));

for (const path of SWEPT) {
  const text = readFileSync(path, 'utf8');
  if (!text.includes('Query.data')) continue;
  const lines = text.split('\n');
  const code = stripNonCode(text);
  for (let i = 0; i < lines.length; i += 1) {
    const bind = BIND.exec(lines[i]);
    if (!bind) continue;
    const name = bind[1];
    for (let j = i + 1; j < lines.length; j += 1) {
      if (lines[j].trimStart().startsWith('//')) continue;
      const read = new RegExp(`\\b${name}(\\??)\\.(\\w+)\\.(\\w+)`).exec(code[j]);
      if (!read) continue;
      // A GUARD ON THE SAME LINE IS A GUARD. The window was lines j-60..j-1, so a read written
      // `{report?.till ? `${report.till.label}` : ''}` was reported as unguarded: the `?.` that
      // protects it sits to the LEFT of the read on its own line, which the window never looked at.
      // Measured 25 Dec 2026: one of the thirteen findings counted as new since 7bd1b205 was this
      // exact shape, in the Z report's print header. An instrument that accuses a guarded read of
      // being unguarded sends someone to edit code that is already right, so the window includes the
      // read's own line up to the read itself.
      const above = `${code.slice(Math.max(0, j - 60), j).join('\n')}\n${code[j].slice(0, read.index)}`;
      if (GUARD(name).some((g) => new RegExp(g).test(above))) continue;
      const kind = read[1] === '?' ? 'HALF' : 'HARD';
      total += 1;
      console.log(`${kind}\t${path.replace(`${ROOT}/`, '')}:${j + 1}\t${read[0]}`);
    }
  }
}
console.log(
  `\n${total} unguarded nested read(s). HARD throws on a missing field, HALF throws on a`,
);
console.log(
  'missing second hop - and HALF is the shape a reader passes over. See the header for the',
);
console.log('deferrals and for the two shapes this sweep cannot see.');

// The verdict, and the only place this file exits non-zero on a count.
let ratchet;
try {
  ratchet = JSON.parse(readFileSync(RATCHET, 'utf8'));
} catch (error) {
  console.error(
    `\nnested-reads: no ratchet at ${RATCHET} (${error.message}). A count with nothing to compare it against is a number, not a gate.`,
  );
  process.exit(2);
}
if (!ratchet.measured_at_commit) {
  console.error(
    '\nnested-reads: the ratchet names no measured_at_commit. A number without provenance is how a defect becomes a policy.',
  );
  process.exit(2);
}
if (total > ratchet.max) {
  console.error(
    `\nnested-reads: ${total} unguarded nested read(s), the ratchet allows ${ratchet.max} (measured at ${ratchet.measured_at_commit.slice(0, 8)}). The lines above are the new ones.`,
  );
  process.exit(1);
}
if (total < ratchet.max) {
  console.error(
    `\nnested-reads: ${total} unguarded nested read(s) and the ratchet still allows ${ratchet.max} - a ratchet that is too high hides the next regression. Lower it to ${total} in this commit.`,
  );
  process.exit(1);
}
console.log(
  `nested-reads: ${total} unguarded nested read(s), equal to the ratchet measured at ${ratchet.measured_at_commit.slice(0, 8)} - it may only go down.`,
);
