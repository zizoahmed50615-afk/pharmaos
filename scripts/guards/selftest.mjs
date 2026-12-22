#!/usr/bin/env node
/**
 * Self-test for the five text guards.
 *
 * A gate that has never been red is not a gate. This proves each one both
 * directions against its own fixture tree:
 *
 *   clean     -> exit 0, and the pass line reports a real population
 *   planted   -> exit 1, naming the exact file:line and the offending value
 *   nothing   -> exit 1, "scanned nothing" (an empty tree is not a pass)
 *
 * plus the rules that decide whether the gates are worth anything:
 *   - an allowlist entry with no reason is refused
 *   - a reasoned entry skips exactly one finding and is reported
 *   - a ratchet pin holds a known defect green, prints it, and a pin whose
 *     defect is gone is red (the debt can only fall)
 *   - the advisory findings stay advisory: exit 0, still printed
 *   - legitimate unicode escapes in TypeScript are not flagged
 *
 * Every plant is assembled from pieces in this file, so the self-test never
 * contains the broken shapes it plants - otherwise the guards would flag their
 * own test, and the first thing anyone would do is allowlist it.
 */
import { spawnSync } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const GUARDS = path.dirname(fileURLToPath(import.meta.url));
const CLEAN = path.join(GUARDS, 'fixtures', 'clean');

const GATE_FILES = {
  G1: 'g1-wrong-script.mjs',
  G2: 'g2-escaped-text.mjs',
  G3: 'g3-dictionary-direction.mjs',
  G4: 'g4-mixed-word.mjs',
  G5: 'g5-numerals.mjs',
};

// Pieces, never whole shapes.
const HEX_RUN = ['u0635', 'u064A', 'u062F'].join(''); // the ASCII a shell leaves behind
const MOJIBAKE = String.fromCharCode(0x00d8, 0x00b5); // «ص» read as Latin-1
const CYRILLIC_A = String.fromCharCode(0x0430); // а, drawn like a
const ARABIC_DIGITS = String.fromCharCode(0x0663, 0x0660); // the Arabic-Indic 3 and 0
const BACKSLASH = String.fromCharCode(92);

const I18N = 'apps/web/src/lib/i18n.ts';
const SEED = 'packages/db/seeds/rbac_seed.sql';
const CSV = 'labels.csv';

const results = [];
let failures = 0;

function record(ok, name, detail = '') {
  results.push({ ok, name, detail });
  if (!ok) failures += 1;
  const label = ok ? 'ok  ' : 'FAIL';
  process.stdout.write(
    `${label} ${name}${ok || !detail ? '' : `\n       ${detail.replace(/\n/g, '\n       ')}`}\n`,
  );
}

// Lists live OUTSIDE the fixture tree: a JSON file inside it would be a file
// the gates scan, and the "empty tree" case would stop being empty.
const LISTS = mkdtempSync(path.join(os.tmpdir(), 'pharmaos-guard-lists-'));
let counter = 0;
function emptyList(kind) {
  counter += 1;
  const file = path.join(LISTS, `${kind}-${counter}.json`);
  writeFileSync(file, JSON.stringify({ entries: [] }, null, 2), 'utf8');
  return file;
}

/**
 * Run one gate against a fixture tree. The allowlist and ratchet are passed
 * explicitly and default to empty: a gate's defaults point at the repo's own
 * files, and a self-test that inherited them would be testing the tree's debt
 * instead of the fixture.
 */
function run(gate, cwd, args = [], overrides = {}) {
  const allowlist = overrides.allowlist ?? emptyList('allowlist');
  const ratchet = overrides.ratchet ?? emptyList('ratchet');
  const result = spawnSync(
    process.execPath,
    [path.join(GUARDS, GATE_FILES[gate]), ...args, '--allowlist', allowlist, '--ratchet', ratchet],
    { cwd, encoding: 'utf8' },
  );
  return { status: result.status, out: `${result.stdout ?? ''}${result.stderr ?? ''}` };
}

function withTree(fn) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'pharmaos-guards-'));
  try {
    cpSync(CLEAN, dir, { recursive: true });
    return fn(dir);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

function lineOf(file, needle) {
  const text = readFileSync(file, 'utf8');
  const index = text.indexOf(needle);
  if (index < 0) throw new Error(`plant not found in ${file}: ${needle}`);
  return text.slice(0, index).split('\n').length;
}

function insertBefore(dir, relFile, marker, line) {
  const file = path.join(dir, relFile);
  const text = readFileSync(file, 'utf8');
  if (!text.includes(marker)) throw new Error(`marker ${marker} missing from ${relFile}`);
  writeFileSync(file, text.replace(marker, `${line}\n${marker}`), 'utf8');
  return lineOf(file, line);
}

function writeFile(dir, relFile, content) {
  const file = path.join(dir, relFile);
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, content, 'utf8');
  return file;
}

/* ------------------------------------------------------------------ *
 * 1) every gate passes its own clean fixture, with a real population
 * ------------------------------------------------------------------ */
for (const gate of Object.keys(GATE_FILES)) {
  withTree((dir) => {
    const { status, out } = run(gate, dir, ['.']);
    const populated = /\b(files|dictionaries|ar keys|tokens) [1-9]/.test(out);
    record(
      status === 0 && out.includes('PASS') && populated,
      `${gate} clean fixture passes with a population`,
      out.trim(),
    );
  });
}

/* ------------------------------------------------------------------ *
 * 2) every gate turns red on a plant, naming file:line and the value
 * ------------------------------------------------------------------ */
const plants = [
  {
    gate: 'G2',
    name: 'G2 hex run (the branch-name bug)',
    plant: (dir) => {
      const file = writeFile(
        dir,
        'packages/db/seeds/branch_seed.sql',
        `-- seeded branch\nINSERT INTO branches (name_ar) VALUES ('${HEX_RUN}');\n`,
      );
      return {
        file: 'packages/db/seeds/branch_seed.sql',
        line: lineOf(file, HEX_RUN),
        value: HEX_RUN,
      };
    },
  },
  {
    gate: 'G2',
    name: 'G2 mojibake',
    plant: (dir) => {
      const line = `    'branch.mojibake': '${MOJIBAKE}',`;
      const at = insertBefore(dir, I18N, '//@plant-ar', line);
      return { file: I18N, line: at, value: MOJIBAKE };
    },
  },
  {
    gate: 'G1',
    name: 'G1 Arabic key holding Latin',
    plant: (dir) => {
      const line = "    'branch.name': 'Al Raf Branch',";
      const at = insertBefore(dir, I18N, '//@plant-ar', line);
      return { file: I18N, line: at, value: 'Al Raf Branch' };
    },
  },
  {
    gate: 'G1',
    name: 'G1 English key holding Arabic',
    plant: (dir) => {
      const line = "    'branch.arabic': 'فرع',";
      const at = insertBefore(dir, I18N, '//@plant-en', line);
      return { file: I18N, line: at, value: 'فرع' };
    },
  },
  {
    gate: 'G1',
    name: 'G1 seed column *_ar holding Latin',
    plant: (dir) => {
      const file = writeFile(
        dir,
        'packages/db/seeds/plant_seed.sql',
        "INSERT INTO branches (code, name_ar) VALUES ('x', 'Shelf');\n",
      );
      return {
        file: 'packages/db/seeds/plant_seed.sql',
        line: lineOf(file, 'Shelf'),
        value: 'Shelf',
      };
    },
  },
  {
    gate: 'G3',
    name: 'G3 Arabic entry identical to English',
    plant: (dir) => {
      insertBefore(dir, I18N, '//@plant-ar', "    'pos.change': 'Change',");
      const at = insertBefore(dir, I18N, '//@plant-en', "    'pos.change': 'Change',");
      return { file: I18N, line: at, value: 'Change' };
    },
  },
  {
    gate: 'G3',
    name: 'G3 Arabic entry with no Arabic',
    plant: (dir) => {
      const line = "    'pos.missing': 'Missing',";
      const at = insertBefore(dir, I18N, '//@plant-ar', line);
      return { file: I18N, line: at, value: 'Missing' };
    },
  },
  {
    gate: 'G4',
    name: 'G4 one word holding both scripts',
    plant: (dir) => {
      const glued = 'فارماس' + 'POS';
      const at = insertBefore(dir, I18N, '//@plant-ar', `    'pos.brand': '${glued}',`);
      return { file: I18N, line: at, value: glued };
    },
  },
  {
    gate: 'G4',
    name: 'G4 Cyrillic lookalike inside a Latin word',
    plant: (dir) => {
      const word = `c${CYRILLIC_A}shier`;
      const at = insertBefore(dir, I18N, '//@plant-ar', `    'pos.role': '${word}',`);
      return { file: I18N, line: at, value: word };
    },
  },
  {
    gate: 'G5',
    name: 'G5 one seeded value mixing both numeral systems',
    plant: (dir) => {
      const file = path.join(dir, CSV);
      const text = readFileSync(file, 'utf8');
      const row = `mixed,الرف المختلط,Mixed,30 و ${ARABIC_DIGITS}`;
      writeFileSync(file, `${text}${row}\n`, 'utf8');
      return { file: CSV, line: lineOf(file, row), value: ARABIC_DIGITS };
    },
  },
];

for (const plant of plants) {
  withTree((dir) => {
    const expected = plant.plant(dir);
    const { status, out } = run(plant.gate, dir, ['.']);
    const names = out.includes(`${expected.file}:${expected.line}`);
    const value = out.includes(expected.value);
    record(
      status === 1 && names && value,
      plant.name,
      `status=${status} names=${names} value=${value}\n${out.trim()}`,
    );
  });
}

/* ------------------------------------------------------------------ *
 * 3) a gate pointed at nothing fails instead of passing
 * ------------------------------------------------------------------ */
for (const gate of Object.keys(GATE_FILES)) {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'pharmaos-empty-'));
  try {
    const { status, out } = run(gate, dir, ['.']);
    record(
      status === 1 && out.includes('scanned nothing'),
      `${gate} empty tree fails as "scanned nothing"`,
      out.trim(),
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

/* ------------------------------------------------------------------ *
 * 4) the allowlist rules
 * ------------------------------------------------------------------ */
withTree((dir) => {
  insertBefore(dir, I18N, '//@plant-ar', "    'branch.name': 'Al Raf Branch',");
  const allowlist = path.join(dir, 'no-reason.json');
  writeFileSync(
    allowlist,
    JSON.stringify({ entries: [{ gate: 'G1', file: I18N, match: 'branch.name' }] }, null, 2),
    'utf8',
  );
  const { status, out } = run('G1', dir, ['.'], { allowlist });
  record(
    status === 1 && out.includes('no reason'),
    'allowlist entry with no reason is refused',
    `status=${status}\n${out.trim()}`,
  );
});

withTree((dir) => {
  insertBefore(dir, I18N, '//@plant-ar', "    'branch.name': 'Al Raf Branch',");
  const allowlist = path.join(dir, 'with-reason.json');
  writeFileSync(
    allowlist,
    JSON.stringify(
      {
        entries: [
          {
            gate: 'G1',
            file: I18N,
            match: 'branch.name',
            reason: 'Plant kept in place on purpose for the allowlist test.',
          },
        ],
      },
      null,
      2,
    ),
    'utf8',
  );
  const { status, out } = run('G1', dir, ['.'], { allowlist });
  record(
    status === 0 && out.includes('allowlist 1'),
    'a reasoned allowlist entry skips one finding and says so',
    `status=${status}\n${out.trim()}`,
  );
});

/* ------------------------------------------------------------------ *
 * 5) the ratchet rules: a pin holds a defect green, a stale pin is red
 * ------------------------------------------------------------------ */
withTree((dir) => {
  insertBefore(dir, I18N, '//@plant-ar', "    'branch.name': 'Al Raf Branch',");
  const ratchet = path.join(dir, 'pin.json');
  writeFileSync(
    ratchet,
    JSON.stringify(
      {
        entries: [
          {
            gate: 'G1',
            file: I18N,
            match: 'branch.name',
            reason: 'DEFECT: pinned on purpose so the self-test can prove the pin holds.',
          },
        ],
      },
      null,
      2,
    ),
    'utf8',
  );
  const { status, out } = run('G1', dir, ['.'], { ratchet });
  record(
    status === 0 && out.includes('pinned debt 1') && out.includes('pinned '),
    'a ratchet pin holds a known defect green and prints it',
    `status=${status}\n${out.trim()}`,
  );
});

withTree((dir) => {
  const ratchet = path.join(dir, 'stale.json');
  writeFileSync(
    ratchet,
    JSON.stringify(
      {
        entries: [
          {
            gate: 'G1',
            file: I18N,
            match: 'branch.never-written',
            reason: 'DEFECT: pinned on purpose so the self-test can prove a stale pin is red.',
          },
        ],
      },
      null,
      2,
    ),
    'utf8',
  );
  const { status, out } = run('G1', dir, ['.'], { ratchet });
  record(
    status === 1 && out.includes('stale pin'),
    'a ratchet pin whose defect is gone is red',
    `status=${status}\n${out.trim()}`,
  );
});

/* ------------------------------------------------------------------ *
 * 6) the gates do not cry wolf: advisory and legitimate cases stay green
 * ------------------------------------------------------------------ */
withTree((dir) => {
  insertBefore(dir, I18N, '//@plant-ar', "    'brand.line': 'صيدلية PharmaOS',");
  const { status, out } = run('G1', dir, ['.']);
  record(
    status === 0 && out.includes('note') && out.includes('PharmaOS'),
    'G1: Arabic copy carrying a Latin brand stays advisory',
    `status=${status}\n${out.trim()}`,
  );
});

withTree((dir) => {
  const file = path.join(dir, CSV);
  const text = readFileSync(file, 'utf8');
  writeFileSync(file, `${text}arabic,رف عربي,Arabic ${ARABIC_DIGITS},5.00\n`, 'utf8');
  const { status, out } = run('G5', dir, ['.']);
  record(
    status === 0 && out.includes('1 Arabic-Indic only'),
    'G5: a value in the other numeral system is counted, not fatal',
    `status=${status}\n${out.trim()}`,
  );
});

withTree((dir) => {
  writeFile(
    dir,
    'apps/web/src/lib/escapes.ts',
    `export const greeting = '${BACKSLASH}u0645${BACKSLASH}u0631${BACKSLASH}u062D${BACKSLASH}u0628${BACKSLASH}u0627';\n`,
  );
  const { status, out } = run('G2', dir, ['.']);
  record(
    status === 0,
    'G2: legitimate unicode escapes in TypeScript are not flagged',
    `status=${status}\n${out.trim()}`,
  );
});

withTree((dir) => {
  insertBefore(dir, I18N, '//@plant-ar', "    'fmt.pair': '{host}:{port}',");
  insertBefore(dir, I18N, '//@plant-en', "    'fmt.pair': '{host}:{port}',");
  const { status, out } = run('G3', dir, ['.']);
  record(
    status === 0,
    'G3: a format-only value identical in both languages is not copy',
    `status=${status}\n${out.trim()}`,
  );
});

withTree((dir) => {
  // The Arabic conjunction glued to a Latin term is ordinary Arabic prose.
  insertBefore(dir, I18N, '//@plant-ar', "    'feat.label': 'وFEFO مع دعم بـpsql',");
  const { status, out } = run('G4', dir, ['.']);
  record(
    status === 0,
    'G4: an Arabic prefix on a Latin term is not a mixed word',
    `status=${status}\n${out.trim()}`,
  );
});

/* ------------------------------------------------------------------ *
 * summary
 * ------------------------------------------------------------------ */
rmSync(LISTS, { recursive: true, force: true });
process.stdout.write(
  `\ntext guards self-test: ${results.length - failures}/${results.length} checks passed\n`,
);
process.exitCode = failures === 0 ? 0 : 1;
