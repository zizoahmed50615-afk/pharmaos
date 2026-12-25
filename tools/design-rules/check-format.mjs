// Formatting, ratcheted the way the lint gate is ratcheted.
//
// THE WHOLE-REPOSITORY CHECK WAS RED ON ARRIVAL. `prettier --check "**/*.{ts,tsx,...}"`
// over this tree reports 119 files, and it reported them at 4e560d00 before any of the
// work that made the CI job run for the first time. A job that is red for a reason nobody
// reads is the disease, not the cure, and reformatting 119 files under nine patches in
// flight is the worst diff that could be landed.
//
// So the rule is the lint ratchet's rule: a named list of files prettier OWNS, which must
// be formatted, and a printed count of the rest that may only fall. A file joins the list
// when it is formatted, or when a lane substantially rewrites it - without that last part
// the list never grows and this is decoration.
//
// Exit codes: 0 every owned file is formatted, 1 an owned file is not, 2 prettier could
// not run.
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

const GLOB = '**/*.{ts,tsx,js,jsx,mjs,cjs,json,md,yml,yaml,css}';
const RATCHET = new URL('./prettier-owned.json', import.meta.url).pathname;

let ratchet;
try {
  ratchet = JSON.parse(readFileSync(RATCHET, 'utf8'));
} catch (error) {
  console.error(`format: the ratchet file is unreadable: ${error.message}`);
  process.exit(2);
}
const owned = new Set(ratchet.owned ?? []);
if (owned.size === 0) {
  console.error('format: the owned list is empty - a ratchet with nothing in it cannot fail');
  process.exit(2);
}

let different;
try {
  different = execFileSync('npx', ['prettier', '--list-different', GLOB], {
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
  });
} catch (error) {
  // prettier exits 1 when it has files to report, which is the normal path here.
  different = String(error.stdout ?? '');
  if (error.status !== 1) {
    console.error(`format: prettier could not run: ${error.message}`);
    process.exit(2);
  }
}

const unformatted = different
  .split('\n')
  .map((line) => line.trim())
  .filter(Boolean);
const unowned = unformatted.filter((file) => !owned.has(file));
const brokenOwned = unformatted.filter((file) => owned.has(file));

// A FILE THIS BATCH TOUCHES AND DOES NOT FORMAT IS THE HOLE THE OWNED LIST COULD NOT SEE. The list is a
// ratchet over named files, and a NEW file is unowned until someone remembers to add it - so "every owned
// file is formatted" stayed true while the batch's own file was not. Asked of this gate on 2026-12-25,
// after a land chain turned out not to run prettier at all: the answer is a second population, the files
// the batch changed. An unformatted file the batch touched must be formatted or added to the owned list in
// the same commit, and the gate names it rather than counting it.
const touched = (() => {
  const git = (args) => {
    try {
      return execFileSync('git', args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
    } catch {
      return '';
    }
  };
  const names = `${git(['diff', '--name-only', 'HEAD'])}${git(['diff', '--name-only', '--cached'])}${git(['ls-files', '--others', '--exclude-standard'])}`;
  return new Set(
    names
      .split('\n')
      .map((f) => f.trim())
      .filter(Boolean),
  );
})();
const touchedUnformatted = unformatted.filter((file) => touched.has(file) && !owned.has(file));

console.log(
  `format: ${unowned.length} file(s) not yet formatted, ${owned.size} owned` +
    (brokenOwned.length ? `, ${brokenOwned.length} owned file(s) NOT formatted` : ''),
);
if (brokenOwned.length || touchedUnformatted.length) {
  for (const file of brokenOwned) console.log(`  NOT FORMATTED  ${file} (owned)`);
  for (const file of touchedUnformatted)
    console.log(`  NOT FORMATTED  ${file} (this batch touched it)`);
  console.log(
    '\nAn owned file must be formatted, and so must a file this batch touched. Format it, or add it to tools/design-rules/prettier-owned.json in the same commit with the reason it is not being formatted now.',
  );
  process.exit(1);
}
console.log(
  `format: every owned file is formatted, and every file this batch touched is formatted or owned (${touched.size} touched)`,
);
