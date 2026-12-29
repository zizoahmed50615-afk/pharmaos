/**
 * CLI plumbing shared by the five text guards.
 *
 * Every guard takes paths as arguments and defaults to the current directory,
 * so it runs from a repo root with no configuration and can also be pointed at
 * one fixture directory by its own self-test.
 */
import path from 'node:path';
import { statSync } from 'node:fs';
import { LineIndex, loadTree, parseDictionaries, readText } from './scan.mjs';

const VALUE_FLAGS = new Set(['--root', '--allowlist', '--ratchet', '--dict', '--seed']);

export function parseArgs(argv) {
  const options = {
    root: process.cwd(),
    allowlist: null,
    ratchet: null,
    dicts: [],
    seeds: [],
    json: false,
    strict: false,
    quiet: false,
    help: false,
  };
  const paths = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--json') options.json = true;
    else if (arg === '--strict') options.strict = true;
    else if (arg === '--quiet') options.quiet = true;
    else if (arg === '--help' || arg === '-h') options.help = true;
    else if (VALUE_FLAGS.has(arg)) {
      const value = argv[i + 1];
      if (value === undefined || value.startsWith('--')) {
        throw new Error(`${arg} needs a value`);
      }
      i += 1;
      if (arg === '--root') options.root = value;
      else if (arg === '--allowlist') options.allowlist = value;
      else if (arg === '--ratchet') options.ratchet = value;
      else if (arg === '--dict') options.dicts.push(value);
      else options.seeds.push(value);
    } else if (arg.startsWith('--')) {
      throw new Error(`unknown option ${arg}`);
    } else {
      paths.push(arg);
    }
  }
  return { paths, options };
}

function entryFor(abs, displayPath) {
  const text = readText(abs);
  return { abs, rel: displayPath, text, lines: new LineIndex(text) };
}

/** Expand the given paths into scannable files (dirs walked, files kept). */
export function collectFiles(paths, { exts } = {}) {
  const seen = new Set();
  const files = [];
  for (const given of paths) {
    const abs = path.resolve(given);
    const stat = statSync(abs, { throwIfNoEntry: false });
    if (!stat) throw new Error(`path not found: ${given}`);
    if (stat.isDirectory()) {
      for (const found of loadTree(abs, exts ? { exts } : undefined)) {
        if (seen.has(found.abs)) continue;
        seen.add(found.abs);
        const rel = path.relative(process.cwd(), found.abs).split(path.sep).join('/') || found.rel;
        files.push({ ...found, rel });
      }
    } else {
      if (seen.has(abs)) continue;
      seen.add(abs);
      const rel = path.relative(process.cwd(), abs).split(path.sep).join('/') || path.basename(abs);
      files.push(entryFor(abs, rel));
    }
  }
  files.sort((a, b) => (a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0));
  return files;
}

/**
 * Find i18n dictionaries among the inputs. A file counts as a dictionary when
 * it parses into at least one locale block with entries - no path is assumed,
 * so moving the dictionaries does not silently empty the gate.
 */
export function findDictionaries(files, explicit = []) {
  const candidates = explicit.length
    ? collectFiles(explicit)
    : files.filter((file) => /(^|\/)i18n\.[cm]?[jt]s$/.test(file.rel));
  const dictionaries = [];
  for (const file of candidates) {
    const blocks = parseDictionaries(file.text);
    if (blocks.some((block) => block.entries.length > 0)) dictionaries.push({ ...file, blocks });
  }
  return dictionaries;
}

/** Files the guards treat as seed data (SQL tuples, CSV columns). */
export function findSeeds(files, explicit = []) {
  const fromInputs = files.filter((file) => /\.(sql|csv)$/i.test(file.rel));
  const extra = explicit.length ? collectFiles(explicit) : [];
  const seen = new Set();
  const out = [];
  for (const file of [...fromInputs, ...extra]) {
    if (seen.has(file.abs)) continue;
    seen.add(file.abs);
    out.push(file);
  }
  return out;
}
export function usage(id, title, extra = '') {
  return [
    `${id} ${title}`,
    '',
    'Usage:',
    `  node scripts/guards/${id.toLowerCase()}-*.mjs [paths...] [options]`,
    '',
    'Options:',
    '  --root DIR        base directory when no path is given (default: cwd)',
    '  --dict PATH       an i18n dictionary file (repeatable; default: discover i18n.ts)',
    '  --seed PATH       a seed file to include (repeatable; default: *.sql, *.csv)',
    '  --allowlist PATH  allowlist JSON (default: scripts/guards/allowlist.json)',
    '  --ratchet PATH    pinned-debt JSON (default: scripts/guards/ratchet.json)',
    '  --strict          treat advisory findings as failures',
    '  --json            machine-readable result',
    '  --quiet           only print failures',
    extra,
  ]
    .filter(Boolean)
    .join('\n');
}

/**
 * Print the result and set the exit code. A gate that scanned nothing is a
 * failure: an empty population means the gate was pointed at the wrong tree,
 * not that the tree is clean. A ratchet pin that matches nothing is a failure
 * too, because a pin whose defect is fixed will hide the next one.
 */
export function finish({
  id,
  title,
  violations,
  notes = [],
  population,
  skipped,
  pinned = [],
  staleAllowlist = [],
  staleRatchet = [],
  options,
  extraLines = [],
}) {
  const numbers = Object.entries(population)
    .map(
      ([key, value]) =>
        `${key} ${typeof value === 'number' ? value.toLocaleString('en-US') : value}`,
    )
    .join(' · ');
  const empty = Object.values(population).every((value) => value === 0);
  const allowTotal = skipped?.allow ?? 0;
  const pinnedTotal = skipped?.ratchet ?? 0;
  const failures = violations.length + staleRatchet.length + (empty ? 1 : 0);

  if (options.json) {
    const payload = {
      gate: id,
      title,
      ok: failures === 0,
      population,
      allowlist_skipped: allowTotal,
      pinned_debt: pinnedTotal,
      skipped: skipped?.entries ?? [],
      pinned,
      violations,
      notes,
      stale_ratchet: staleRatchet,
      stale_allowlist: staleAllowlist,
      scanned_nothing: empty,
    };
    process.stdout.write(`${JSON.stringify(payload, null, 2)}\n`);
    process.exitCode = failures === 0 ? 0 : 1;
    return;
  }

  if (empty) {
    process.stdout.write(
      `${id} ${title}: FAIL - scanned nothing (${numbers}); point it at the tree or its fixtures\n`,
    );
  }
  if (violations.length || staleRatchet.length || empty) {
    for (const violation of violations) {
      process.stdout.write(
        `  ${violation.file}:${violation.line}  ${violation.message} - ${violation.detail}\n`,
      );
    }
    for (const pin of staleRatchet) {
      process.stdout.write(
        `  stale pin: ${pin} - nothing matches it any more, so the defect is gone; remove the pin\n`,
      );
    }
    for (const line of extraLines) process.stdout.write(`  ${line}\n`);
    if (!empty) {
      process.stdout.write(
        `${id} ${title}: FAIL - ${violations.length} violation${violations.length === 1 ? '' : 's'}` +
          `${staleRatchet.length ? `, ${staleRatchet.length} stale pin${staleRatchet.length === 1 ? '' : 's'}` : ''}` +
          ` (${numbers}; allowlist ${allowTotal} · pinned debt ${pinnedTotal})\n`,
      );
    }
    process.exitCode = 1;
    return;
  }

  if (!options.quiet) {
    process.stdout.write(
      `${id} ${title}: PASS - ${numbers} · allowlist ${allowTotal} · pinned debt ${pinnedTotal}\n`,
    );
    for (const note of notes.slice(0, 10)) {
      process.stdout.write(`  note ${note.file}:${note.line}  ${note.message} - ${note.detail}\n`);
    }
    if (notes.length > 10) process.stdout.write(`  note … ${notes.length - 10} more\n`);
    for (const pin of pinned.slice(0, 10)) {
      process.stdout.write(
        `  pinned ${pin.file}:${pin.line}  ${pin.subject ?? ''} - ${pin.reason}\n`,
      );
    }
    if (pinned.length > 10) process.stdout.write(`  pinned … ${pinned.length - 10} more\n`);
    for (const stale of staleAllowlist) {
      process.stdout.write(`  stale allowlist entry (matches nothing now): ${stale}\n`);
    }
    for (const line of extraLines) process.stdout.write(`  ${line}\n`);
  }
  process.exitCode = 0;
}
