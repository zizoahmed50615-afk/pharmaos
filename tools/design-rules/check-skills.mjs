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
 *      an import from a sibling - so a script nothing points at is not a capability, it is a file.
 *
 * WHAT IT CANNOT SEE, stated rather than implied: it reads text, not meaning. A skill can name a script
 * that exists and still tell an agent to do the wrong thing, and nothing here reads intent. It does not
 * execute a script, so a path that resolves to a broken command passes. A path assembled at run time - a
 * variable, a glob, a `${...}` - is invisible, because only literal relative paths under those five
 * directories are resolved; `apps/web/src/x.ts` inside a sentence is not a reference and is not checked.
 * It does not judge a `description`, which is the half of a skill that decides whether it is ever loaded.
 *
 * WHY RULE 2 IS SAFE TO APPLY TO A VERBATIM COPY: `skills/design-hillclimb` was copied from another
 * repository with its LICENSE, and a rule that demanded our house frontmatter would have rejected it. This
 * rule asks only that a file agrees with its own folder, which a verbatim copy does. Measured on the tree
 * it landed on: 24 skill files, 0 findings - `scripts/implementers.mjs` in `delegate-setup` is imported by
 * three siblings, which is why rule 4 reads the whole skill and not only the prose.
 *
 * PLANT: `--plant` appends a synthetic finding; the gate must exit 1 on it.
 * SELF-TEST: `--self-test` builds six throwaway trees with known answers and requires every one.
 * POPULATION: no SKILL.md anywhere is exit 2, not a pass - an empty tree is not a clean tree.
 *
 * Usage: node tools/design-rules/check-skills.mjs [--plant] [--self-test] [--root <dir>]
 */
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const argv = process.argv.slice(2);
const ROOT_ARG = argv.indexOf('--root');
const ROOT = ROOT_ARG >= 0 ? resolve(argv[ROOT_ARG + 1]) : REPO;

const SKIP_DIRS = new Set(['node_modules', '.git', '.next', 'dist', 'build', 'coverage']);
const REF_DIRS = ['scripts', 'references', 'assets', 'evals', 'examples'];
const TEXT_EXT = /\.(md|mjs|cjs|js|jsx|ts|tsx|py|sh|json|ya?ml|txt)$/;

const walk = (dir, hit) => {
  let names;
  try {
    names = readdirSync(dir);
  } catch {
    return;
  }
  for (const name of names) {
    if (SKIP_DIRS.has(name)) continue;
    const p = join(dir, name);
    let st;
    try {
      st = statSync(p);
    } catch {
      continue;
    }
    if (st.isDirectory()) walk(p, hit);
    else hit(p);
  }
};

const skillFiles = [];
walk(ROOT, (p) => {
  if (basename(p) === 'SKILL.md') skillFiles.push(p);
});

// THE POPULATION IS A FACT ON EVERY RUN. A gate that walks a tree and says nothing when the tree is
// missing is the defect check:gate-subjects exists for; this one refuses instead of passing.
if (skillFiles.length === 0) {
  console.error(`FAIL  skills: no SKILL.md under ${ROOT} - this check measured nothing`);
  process.exit(2);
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
      findings.push({ where: rel, what: `name "${fm.name}" does not match its folder "${folder}"` });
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

if (argv.includes('--plant')) {
  findings.push({ where: '<plant>', what: 'PLANT: an instruction naming a file that is not there' });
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
    'epsilon/SKILL.md': '---\nname: epsilon\ndescription: points at a ghost\n---\n\nRead `references/ghost.md`.\n',
  });
  const orphan = make('orphan', {
    'zeta/SKILL.md': '---\nname: zeta\ndescription: has an unreachable script\n---\n\nNothing.\n',
    'zeta/scripts/lost.mjs': 'console.log("nobody calls me");\n',
  });
  const empty = make('empty', { 'placeholder.txt': 'no skills here\n' });

  const cases = [
    ['clean tree', clean, 0],
    ['no name', noName, 1],
    ['name != folder', mismatch, 1],
    ['missing reference', missingPath, 1],
    ['unreachable script', orphan, 1],
    ['no SKILL.md at all', empty, 2],
  ];
  let failed = 0;
  for (const [label, dir, want] of cases) {
    const out = spawnScan(dir);
    // NOT RUN IS NOT A PASS. A child killed by a signal, or a node that never started, returns no status -
    // and a self-test that read that as "not the expected number" would still fail, but a reader would not
    // know whether the rule was broken or the subject never ran. The branch is here so the two read apart.
    if (out === null) {
      failed += 1;
      console.log(`  NOT RUN ${label}: the gate produced no exit status, so this case measured nothing`);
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
    `FAIL  skills: ${findings.length} finding(s) across ${skillFiles.length} skill file(s); a skill that names a file it does not have is a lane reading a dead end`,
  );
  process.exit(1);
}

console.log(
  `PASS  skills: ${skillFiles.length} skill file(s), ${refsResolved} path reference(s) resolved, ${scriptsReachable} script(s) reachable`,
);

// THE SELF-TEST RUNS THIS FILE AS A CHILD, so the exit code it reads is the one the register reads. A test
// that called the scanner in-process would pass on a gate whose process.exit had been changed to 0.
function spawnScan(dir) {
  const out = spawnSync(process.execPath, [fileURLToPath(import.meta.url), '--root', dir], {
    encoding: 'utf8',
  });
  return typeof out.status === 'number' ? out.status : null;
}
