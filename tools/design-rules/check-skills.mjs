#!/usr/bin/env node
/**
 * A SKILL FILE IS AN INSTRUCTION, AND AN INSTRUCTION THAT POINTS AT A FILE WHICH IS NOT THERE IS A DEAD END.
 *
 * THE DEFECT THIS EXISTS FOR: `skills/` holds 23 `SKILL.md` files (24 with `skills/grilling/`, which lands
 * with this gate) that tell an agent to run
 * `scripts/x.mjs` or read `references/y.md`, and nothing in the register read them. A renamed script, a
 * path that was never committed, or a skill whose frontmatter lost its `name` is a lane following a
 * sentence into an empty directory - and it fails the way a missing tool always fails: quietly, with the
 * agent improvising around it and reporting success. The register had 114 rows before this one and not
 * one of them had these files as its subject.
 *
 * THE FOUR RULES, each mechanical:
 *   1. a frontmatter block, with a non-empty `name` and a non-empty `description`;
 *   2. `name` agrees with the directory the file sits in - a skill installed under one name and announced
 *      under another is two skills to whoever reads the index;
 *   3. every literal relative path the file names under scripts|references|assets|evals|examples exists
 *      beside it;
 *   4. every file under the skill's own `scripts/` is named somewhere else in that skill - in prose, or by
 *      an import from a sibling - so a script nothing points at is not a capability, it is a file;
 *   5. every skill folder under `skills/` is named in `skills/README.md`, and every section there names a
 *      folder that exists - the index is where a skill's source, its adaptation and the occasion a lane
 *      uses it are recorded, so a skill with no section is a download with a frontmatter block.
 *
 * WHAT IT CANNOT SEE, stated rather than implied: it reads text, not meaning. A skill can name a script
 * that exists and still tell an agent to do the wrong thing, and nothing here reads intent. It does not
 * execute a script, so a path that resolves to a broken command passes. A path assembled at run time - a
 * variable, a glob, a `${...}` - is invisible, because only literal relative paths under those five
 * directories are resolved; `apps/web/src/x.ts` inside a sentence is not a reference and is not checked.
 * It does not judge a `description`, which is the half of a skill that decides whether it is ever loaded.
 * Rule 5 reads the index's headings and not its prose: a section that exists and says nothing useful passes,
 * and the arm's population is the folders directly under `skills/`, because that is the directory the index
 * describes - a SKILL.md elsewhere in the tree is judged by rules 1 to 4 and has no section to check.
 *
 * WHAT THE POPULATION IS, AND WHAT IT LEAVES OUT: every `SKILL.md` in the tree outside `node_modules`, `.git`,
 * `.next`, `dist`, `build`, `coverage`, `.venv` and `venv` - a virtualenv's `site-packages` carries other
 * projects' skills and the lockfile decides how many, so counting them would make this gate's own number
 * depend on an install. Symlinked directories are not descended either: `.venv/lib64 -> lib` counted one
 * file twice before that rule, which is how a number gets reported that nobody can reproduce.
 *
 * WHY RULE 2 IS SAFE TO APPLY TO A VERBATIM COPY: `skills/design-hillclimb` was copied from another
 * repository with its LICENSE, and a rule that demanded our house frontmatter would have rejected it. This
 * rule asks only that a file agrees with its own folder, which a verbatim copy does. Measured on the tree
 * it landed on: 24 skill files, 0 findings - `scripts/implementers.mjs` in `delegate-setup` is imported by
 * three siblings, which is why rule 4 reads the whole skill and not only the prose.
 *
 * PLANT: `--plant` appends a synthetic finding; the gate must exit 1 on it.
 * SELF-TEST: `--self-test` builds eleven throwaway trees with known answers and requires every one.
 * POPULATION: no SKILL.md anywhere is exit 1, not a pass - an empty tree is not a clean tree (it was exit 2, "measured
 * nothing", until check:gate-subjects refused the gate on 1 Jan 2027 for reporting a clean tree from an empty one).
 *
 * Usage: node tools/design-rules/check-skills.mjs [--plant] [--self-test] [--root <dir>]
 */
import { spawnSync } from 'node:child_process';
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const argv = process.argv.slice(2);
const ROOT_ARG = argv.indexOf('--root');
const ROOT = ROOT_ARG >= 0 ? resolve(argv[ROOT_ARG + 1]) : REPO;

const SKIP_DIRS = new Set([
  'node_modules',
  '.git',
  '.next',
  'dist',
  'build',
  'coverage',
  '.venv',
  'venv',
]);
const REF_DIRS = ['scripts', 'references', 'assets', 'evals', 'examples'];
const TEXT_EXT = /\.(md|mjs|cjs|js|jsx|ts|tsx|py|sh|json|ya?ml|txt)$/;

// A SYMLINKED DIRECTORY IS NOT DESCENDED. `statSync` follows a link, so `.venv/lib64 -> lib` made the same
// SKILL.md count twice in one run - 32 files for 31 - and a population that depends on how a filesystem
// lays out links is a population that changes under the gate. `readdirSync(..., {withFileTypes: true})`
// reports the entry itself, so a link is neither a directory to walk nor a file to read.
const walk = (dir, hit) => {
  let entries;
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return;
  }
  for (const entry of entries) {
    const name = entry.name;
    if (SKIP_DIRS.has(name)) continue;
    const p = join(dir, name);
    if (entry.isDirectory()) walk(p, hit);
    else if (entry.isFile()) hit(p);
  }
};

const skillFiles = [];
walk(ROOT, (p) => {
  if (basename(p) === 'SKILL.md') skillFiles.push(p);
});

// THE POPULATION IS A FACT ON EVERY RUN. A gate that walks a tree and says nothing when the tree is
// missing is the defect check:gate-subjects exists for; this one refuses instead of passing.
if (skillFiles.length === 0) {
  // RED, NOT AN ABSTENTION. This arm exited 2 - "measured nothing" - and check:gate-subjects refused the gate
  // on 1 Jan 2027 for it: a walk that finds nothing reported a clean tree from an empty one. The distinction
  // that matters here is not "could not run" but "counted zero", and zero is the finding: this product ships
  // skills, so a tree with none is a tree whose skills are all missing. Exit 1, and the sentence names the
  // directory it found nothing in.
  console.error(
    `FAIL  skills: no SKILL.md under ${ROOT} - this check walked the tree and found no skill, so it would ` +
      'report a clean tree from an empty one',
  );
  process.exit(1);
}

const findings = [];
let refsResolved = 0;
let scriptsReachable = 0;

const frontmatter = (src) => {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n/.exec(src);
  if (!m) return null;
  const lines = m[1].split(/\r?\n/);
  const field = (key) => {
    const re = new RegExp(`^${key}:`);
    const i = lines.findIndex((l) => re.test(l));
    if (i < 0) return '';
    let value = lines[i].replace(re, '').trim();
    if (/^[>|][-+]?$/.test(value)) value = '';
    for (let j = i + 1; j < lines.length; j++) {
      if (/^[A-Za-z0-9_-]+:/.test(lines[j])) break;
      value += ` ${lines[j].trim()}`;
    }
    return value.replace(/^['"]|['"]$/g, '').trim();
  };
  return { name: field('name'), description: field('description') };
};

for (const file of skillFiles) {
  const dir = dirname(file);
  const rel = relative(ROOT, file);
  const src = readFileSync(file, 'utf8');
  const fm = frontmatter(src);
  if (!fm) {
    findings.push({ where: rel, what: 'no frontmatter block' });
  } else {
    if (!fm.name) findings.push({ where: rel, what: 'frontmatter has no name' });
    if (!fm.description) findings.push({ where: rel, what: 'frontmatter has no description' });
    const folder = basename(dir);
    if (fm.name && fm.name !== folder) {
      findings.push({
        where: rel,
        what: `name "${fm.name}" does not match its folder "${folder}"`,
      });
    }
  }

  // RULE 3: LITERAL PATHS ONLY. A path built at run time is not readable here, so a glob, a variable or a
  // template is skipped rather than guessed at - and the header says so, because a gate that silently
  // narrows its own subject is the failure mode this register was built to make visible.
  const refRe = new RegExp(
    `(?:^|[\\s(\`'"\\[])((?:\\.{1,2}\\/)*(?:${REF_DIRS.join('|')})\\/[A-Za-z0-9._\\-\\/%]+)`,
    'g',
  );
  src.split(/\r?\n/).forEach((line, i) => {
    for (const m of line.matchAll(refRe)) {
      const raw = m[1];
      if (/[$<*{}]/.test(raw)) continue;
      const target = raw.replace(/[.,;:)\]]+$/, '').replace(/\/+$/, '');
      if (!target || target.endsWith('/')) continue;
      const clean = target.split('#')[0];
      if (!clean) continue;
      if (existsSync(join(dir, clean))) {
        refsResolved += 1;
      } else {
        findings.push({ where: `${rel}:${i + 1}`, what: `names ${clean}, which is not beside it` });
      }
    }
  });

  // RULE 4: A SCRIPT IS REACHABLE IF THE SKILL POINTS AT IT - prose or a sibling's import. The corpus is
  // the skill's own text files, so an import in `discover.mjs` counts and an orphan does not.
  const scriptsDir = join(dir, 'scripts');
  if (existsSync(scriptsDir)) {
    const corpus = [];
    walk(dir, (p) => {
      if (!TEXT_EXT.test(p)) return;
      corpus.push({ path: p, text: readFileSync(p, 'utf8') });
    });
    const scriptFiles = [];
    walk(scriptsDir, (p) => {
      if (TEXT_EXT.test(p) || !/\.(png|jpg|svg|gif|webp|pdf)$/i.test(p)) scriptFiles.push(p);
    });
    for (const script of scriptFiles) {
      // A SCRIPT THAT NAMES ITSELF IS NOT REACHABLE BY THAT. The corpus is every other text file in the
      // skill, its own SKILL.md included, because the prose is the first place an agent looks.
      const named = corpus.some((f) => f.path !== script && f.text.includes(basename(script)));
      if (named) {
        scriptsReachable += 1;
      } else {
        findings.push({
          where: relative(ROOT, script),
          what: 'nothing in its skill names this script - an agent reading the skill cannot reach it',
        });
      }
    }
  }
}

// RULE 5: THE INDEX. An adopted skill is a folder AND a section in skills/README.md naming its source, what
// was adapted and when a lane uses it - so a folder with no section is the download the README warns about.
// THE POPULATION IS THE FOLDERS ON DISK, checked against the index, never the index checked against itself:
// a README that is consistent with its own headings and describes nothing that exists is the other failure.
//
// FAMILY-HEADED SKILLS. The delegate family is described once over twenty-two folders, so those have no
// section of their own. That is a decision with a name beside it rather than a hole in the rule: a skill
// added without a section and without an entry here fails, and the entry itself must point at a heading
// that exists - an exemption naming a section somebody deleted is the same defect one level down.
const SKILLS_DIR = join(ROOT, 'skills');
const INDEX_FILE = join(SKILLS_DIR, 'README.md');
const FAMILY_HEADED = new Map([
  ['delegate-setup', 'the delegate skills'],
  ['agy-delegate', 'the delegate skills'],
  ['aider-delegate', 'the delegate skills'],
  ['claude-delegate', 'the delegate skills'],
  ['cline-delegate', 'the delegate skills'],
  ['codex-delegate', 'the delegate skills'],
  ['commandcode-delegate', 'the delegate skills'],
  ['copilot-delegate', 'the delegate skills'],
  ['cursor-delegate', 'the delegate skills'],
  ['devin-delegate', 'the delegate skills'],
  ['grok-delegate', 'the delegate skills'],
  ['kimi-delegate', 'the delegate skills'],
  ['mcode-delegate', 'the delegate skills'],
  ['muse-delegate', 'the delegate skills'],
  ['omp-delegate', 'the delegate skills'],
  ['opencode-delegate', 'the delegate skills'],
  ['pi-delegate', 'the delegate skills'],
  ['qoder-delegate', 'the delegate skills'],
  ['trae-delegate', 'the delegate skills'],
  ['vibe-delegate', 'the delegate skills'],
  ['warp-delegate', 'the delegate skills'],
  ['zcode-delegate', 'the delegate skills'],
]);
let indexChecked = 0;
let indexSections = 0;
if (existsSync(SKILLS_DIR)) {
  if (!existsSync(INDEX_FILE)) {
    findings.push({
      where: 'skills/README.md',
      what: 'there is no index beside the skills - every adopted skill has a section there, so a skills directory without one has no record of any of them',
    });
  } else {
    const indexRel = relative(ROOT, INDEX_FILE);
    const indexLines = readFileSync(INDEX_FILE, 'utf8').split(/\r?\n/);
    const headings = [];
    const sectionNames = new Map();
    // A SECTION IS A HEADING THAT NAMES A FOLDER, AT LEVEL 2 OR 3. Measured 1 Jan 2027: the six
    // pharmaos-* skills are named under one `## the pharmaos-* skills` heading as `### <folder>/`, which is
    // the same claim in a smaller type - a rule that read only level 2 called six named skills unnamed and
    // would have been narrowed to fit a README rather than the README corrected to fit a rule. Level 4 and
    // deeper are not read: at that depth a heading is a sub-topic of a skill, not a skill.
    indexLines.forEach((line, i) => {
      const m = /^#{2,3}\s+(.+?)\s*$/.exec(line);
      if (!m) return;
      headings.push(m[1]);
      const named = /^([A-Za-z0-9._-]+)\/$/.exec(m[1]);
      if (named) sectionNames.set(named[1], i + 1);
    });
    indexSections = sectionNames.size;
    const folders = readdirSync(SKILLS_DIR, { withFileTypes: true })
      .filter(
        (entry) => entry.isDirectory() && existsSync(join(SKILLS_DIR, entry.name, 'SKILL.md')),
      )
      .map((entry) => entry.name);
    // AND ZERO FOLDERS UNDER skills/ IS A RED TOO, named so a reader (and check:gate-subjects, which reads
    // this source) can see the empty case guarded by the population it guards: the walk above produces
    // `folders`, and a skills directory that exists and holds no skill folder is the same empty tree one
    // level down.
    if (folders.length === 0) {
      console.error(
        `FAIL  skills: ${relative(ROOT, SKILLS_DIR) || SKILLS_DIR} exists and holds no folder with a ` +
          'SKILL.md, so this check has nothing to judge there',
      );
      process.exit(1);
    }
    indexChecked = folders.length;
    for (const folder of folders) {
      if (sectionNames.has(folder)) continue;
      const family = FAMILY_HEADED.get(folder);
      if (family) {
        if (!headings.includes(family)) {
          findings.push({
            where: `skills/${folder}/SKILL.md`,
            what: `is described by the "${family}" section, and skills/README.md has no section of that name`,
          });
        }
        continue;
      }
      findings.push({
        where: `skills/${folder}/SKILL.md`,
        what: 'its folder is not named in skills/README.md - a skill with no section there has no source line, no adaptation record and no statement of when a lane uses it',
      });
    }
    for (const [name, line] of sectionNames) {
      if (folders.includes(name)) continue;
      findings.push({
        where: `${indexRel}:${line}`,
        what: `names ${name}/ but no skill folder of that name is on disk - a section for a skill that is not here`,
      });
    }
  }
}

if (argv.includes('--plant')) {
  findings.push({
    where: '<plant>',
    what: 'PLANT: an instruction naming a file that is not there',
  });
}

if (argv.includes('--self-test')) {
  const base = mkdtempSync(join(tmpdir(), 'check-skills-'));
  const make = (name, files) => {
    const dir = join(base, name);
    for (const [p, body] of Object.entries(files)) {
      const full = join(dir, p);
      mkdirSync(dirname(full), { recursive: true });
      writeFileSync(full, body);
    }
    return dir;
  };
  const clean = make('clean', {
    'alpha/SKILL.md':
      '---\nname: alpha\ndescription: >-\n  A skill that names a real script.\n---\n\nRun `scripts/go.mjs`.\n',
    'alpha/scripts/go.mjs': 'console.log("ok");\n',
  });
  const noName = make('no-name', {
    'beta/SKILL.md': '---\ndescription: no name here\n---\n\nNothing.\n',
  });
  const mismatch = make('mismatch', {
    'gamma/SKILL.md': '---\nname: delta\ndescription: wrong folder\n---\n\nNothing.\n',
  });
  const missingPath = make('missing-path', {
    'epsilon/SKILL.md':
      '---\nname: epsilon\ndescription: points at a ghost\n---\n\nRead `references/ghost.md`.\n',
  });
  const orphan = make('orphan', {
    'zeta/SKILL.md': '---\nname: zeta\ndescription: has an unreachable script\n---\n\nNothing.\n',
    'zeta/scripts/lost.mjs': 'console.log("nobody calls me");\n',
  });
  const empty = make('empty', { 'placeholder.txt': 'no skills here\n' });
  const indexed = make('indexed', {
    'skills/README.md': '# skills/\n\n## alpha/\n\nA skill with a section.\n',
    'skills/alpha/SKILL.md': '---\nname: alpha\ndescription: has a section\n---\n\nNothing.\n',
  });
  const unindexed = make('unindexed', {
    'skills/README.md': '# skills/\n\n## alpha/\n\nA skill with a section.\n',
    'skills/alpha/SKILL.md': '---\nname: alpha\ndescription: has a section\n---\n\nNothing.\n',
    'skills/beta/SKILL.md':
      '---\nname: beta\ndescription: no section in the index\n---\n\nNothing.\n',
  });
  // THE TWO TREES THE WIDENING IS JUDGED BY. A rule that reads a section at level 3 has to be shown to still
  // fail on a skill that has no section anywhere - otherwise "it reads one level deeper" is indistinguishable
  // from "it stopped reading". The first tree proves a level-3 section counts; the second proves a level-3
  // section does not excuse the skill beside it that has none.
  const nested = make('nested', {
    'skills/README.md': '# skills/\n\n## family\n\n### alpha/\n\nA skill named at level three.\n',
    'skills/alpha/SKILL.md':
      '---\nname: alpha\ndescription: named at level three\n---\n\nNothing.\n',
  });
  const nestedUnnamed = make('nested-unnamed', {
    'skills/README.md': '# skills/\n\n## family\n\n### alpha/\n\nA skill named at level three.\n',
    'skills/alpha/SKILL.md':
      '---\nname: alpha\ndescription: named at level three\n---\n\nNothing.\n',
    'skills/beta/SKILL.md': '---\nname: beta\ndescription: no section anywhere\n---\n\nNothing.\n',
  });
  const phantom = make('phantom', {
    'skills/README.md':
      '# skills/\n\n## alpha/\n\nA skill with a section.\n\n## ghost/\n\nA skill that is not here.\n',
    'skills/alpha/SKILL.md': '---\nname: alpha\ndescription: has a section\n---\n\nNothing.\n',
  });

  const cases = [
    ['clean tree', clean, 0],
    ['no name', noName, 1],
    ['name != folder', mismatch, 1],
    ['missing reference', missingPath, 1],
    ['unreachable script', orphan, 1],
    ['no SKILL.md at all', empty, 1],
    ['index names every skill', indexed, 0],
    ['skill with no section', unindexed, 1],
    ['section with no skill', phantom, 1],
    ['a skill named at level three', nested, 0],
    ['level three beside an unnamed skill', nestedUnnamed, 1],
  ];
  let failed = 0;
  for (const [label, dir, want] of cases) {
    const out = spawnScan(dir);
    // NOT RUN IS NOT A PASS. A child killed by a signal, or a node that never started, returns no status -
    // and a self-test that read that as "not the expected number" would still fail, but a reader would not
    // know whether the rule was broken or the subject never ran. The branch is here so the two read apart.
    if (out === null) {
      failed += 1;
      console.log(
        `  NOT RUN ${label}: the gate produced no exit status, so this case measured nothing`,
      );
      continue;
    }
    const ok = out === want;
    if (!ok) failed += 1;
    console.log(`  ${ok ? 'ok  ' : 'FAIL'} ${label}: exit ${out}, expected ${want}`);
  }
  rmSync(base, { recursive: true, force: true });
  if (failed > 0) {
    console.error(`FAIL  skills self-test: ${failed} of ${cases.length} case(s) answered wrongly`);
    process.exit(1);
  }
  console.log(`PASS  skills self-test: ${cases.length} trees, 0 failed`);
  process.exit(0);
}

for (const f of findings) console.error(`  ${f.where}  ${f.what}`);

if (findings.length > 0) {
  console.error(
    `FAIL  skills: ${findings.length} finding(s) across ${skillFiles.length} skill file(s); a skill that names a file it does not have, or that the index does not name, is a lane reading a dead end`,
  );
  process.exit(1);
}

console.log(
  `PASS  skills: ${skillFiles.length} skill file(s), ${refsResolved} path reference(s) resolved, ${scriptsReachable} script(s) reachable, ${indexChecked} skill folder(s) named in the index beside ${indexSections} section(s)`,
);

// THE SELF-TEST RUNS THIS FILE AS A CHILD, so the exit code it reads is the one the register reads. A test
// that called the scanner in-process would pass on a gate whose process.exit had been changed to 0.
function spawnScan(dir) {
  const out = spawnSync(process.execPath, [fileURLToPath(import.meta.url), '--root', dir], {
    encoding: 'utf8',
  });
  return typeof out.status === 'number' ? out.status : null;
}
