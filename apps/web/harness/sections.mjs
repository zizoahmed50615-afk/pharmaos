// SECTIONS: a sweep's rows, cut into named groups that each print their own line and can be run alone.
//
// WHY THIS EXISTS, 27 Dec 2026, in the owner's words: «تقدر تقسم البوابة أكثر من قسم / للسرعة وتوفير
// مجهود في معرفة الخطأ». The three design rows that had not been re-read in thirteen commits were not
// ignored out of carelessness: the sweep that would have read them took twelve minutes, so nobody ran
// it. A gate whose whole subject takes twelve minutes is a gate that gets skipped, and a skipped gate
// reads exactly like a clean one.
//
// So the partition is declared here, once, and the sweep is cut along it:
//   - every section has a name and its own page list;
//   - `--section <name>` runs that section alone;
//   - a full run prints one line per section and a total that states how many sections ran and how
//     many rows each covered;
//   - A SECTION THAT MEASURED NOTHING IS A FAILURE, NOT A PASS. If a declared section produces no
//     rows the total says NOT RUN for it and the sweep exits non-zero, because the alternative - a
//     section that silently vanished from the run - is how a hole becomes a green.
//
// A GATE THAT CANNOT BE CUT IS NAMED, NOT FAKED. If a sweep's subject is one global measurement, it
// belongs in a single section called "whole" and the total says so; splitting it would produce two
// lines that each measured the same thing and a reader who believes there are two subjects.

/** The sections, in the order a run prints them. Membership is by page name, declared, not inferred. */
export const PAGE_SECTIONS = {
  shell: ['login', 'home', 'about', 'alerts', 'notifications', 'settings', 'setup', 'design', 'designStage', 'designGrid'],
  sell: ['pos', 'cashier', 'tills', 'exchange', 'returns', 'card'],
  stock: ['catalog', 'inventory', 'shortages', 'prescriptions', 'stocktake'],
  money: ['reports', 'finance', 'periods', 'purchases', 'receivables', 'customers', 'customers-detail', 'staff-detail'],
  admin: ['users', 'roles', 'audit', 'compliance', 'health', 'license'],
};

export const SECTION_NAMES = Object.keys(PAGE_SECTIONS);

/**
 * Which section a page belongs to. A page in no declared section goes to "other", and the total names
 * every page in "other" - a new page must be given a section on purpose, not by being forgotten.
 */
export function sectionOfPage(page) {
  for (const [name, pages] of Object.entries(PAGE_SECTIONS)) {
    if (pages.includes(page)) return name;
  }
  return 'other';
}

/** `--section <name>` → the name, checked against the declared list. An unknown name exits 2. */
export function requestedSection(argv) {
  const at = argv.indexOf('--section');
  if (at === -1) return null;
  const name = argv[at + 1];
  if (!name) {
    console.error('REFUSING: --section needs a name. Declared: ' + SECTION_NAMES.join(', '));
    process.exit(2);
  }
  if (!SECTION_NAMES.includes(name) && name !== 'other') {
    console.error(
      `REFUSING: --section named "${name}", which is not a section. Declared: ${SECTION_NAMES.join(', ')}`,
    );
    process.exit(2);
  }
  return name;
}

/**
 * The lines a full run prints after its sweep: one per declared section, each carrying its own row
 * count and the sha it measured, then the total.
 *
 * `rows` is what the sweep actually pushed - never what it intended to walk - so a section whose
 * pages failed to render shows zero and is named NOT RUN rather than counted as clean.
 */
export function printSections({ gate, rows, sha, verdict, unit = 'row' }) {
  const bySection = new Map(SECTION_NAMES.map((name) => [name, { rows: 0, bad: 0 }]));
  const otherPages = new Set();
  for (const row of rows) {
    const name = sectionOfPage(row.page);
    if (name === 'other') otherPages.add(row.page);
    const bucket = bySection.get(name) ?? { rows: 0, bad: 0 };
    bucket.rows += 1;
    if ((row.hides ?? 0) > 0 || (row.offenders ?? 0) > 0) bucket.bad += 1;
    bySection.set(name, bucket);
  }

  let covered = 0;
  let missing = [];
  for (const name of SECTION_NAMES) {
    const bucket = bySection.get(name) ?? { rows: 0, bad: 0 };
    if (bucket.rows === 0) {
      missing.push(name);
      console.log(`  SECTION ${gate} ${name}: NOT RUN - 0 ${unit}(s) measured at ${sha}`);
      continue;
    }
    covered += 1;
    const state = bucket.bad === 0 ? 'PASS' : 'FAIL';
    console.log(
      `  SECTION ${gate} ${name}: ${state} - ${bucket.rows} ${unit}(s) measured, ${bucket.bad} with a finding, at ${sha}`,
    );
  }
  if (otherPages.size > 0) {
    console.log(
      `  SECTION ${gate} other: ${otherPages.size} page(s) in no declared section - ${[...otherPages].sort().join(', ')} - give them a section in harness/sections.mjs`,
    );
  }

  const totalRows = rows.length;
  console.log(
    `SECTIONS ${gate}: ${covered} of ${SECTION_NAMES.length} sections measured, ${totalRows} ${unit}(s) in total at ${sha}${missing.length ? ` - NOT RUN: ${missing.join(', ')}` : ''}`,
  );
  const badSections = SECTION_NAMES.filter((name) => (bySection.get(name)?.bad ?? 0) > 0);
  if (badSections.length > 0) {
    // A SECTION WITH A FINDING IS A RED SWEEP, whatever the total says. The total is a count; a
    // count can hold still while one screen regresses and another improves, which is the swap the
    // per-page ratchet exists to refuse.
    console.log(
      `FAIL  ${gate}: ${badSections.length} section(s) have a finding (${badSections.join(', ')})`,
    );
    return false;
  }
  if (missing.length > 0) {
    // A section that produced no row is not a pass. The sweep may still be green on what it did
    // measure, and it is still not allowed to report a total as if the whole subject was covered.
    console.log(
      `FAIL  ${gate}: ${missing.length} declared section(s) measured nothing (${missing.join(', ')}) - a missing section is a hole, not a clean result`,
    );
    return false;
  }
  return verdict !== 'FAIL';
}
