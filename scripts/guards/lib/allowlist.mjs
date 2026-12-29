/**
 * Allowlist and ratchet handling - the two ways a finding is not a failure,
 * and they are not the same thing.
 *
 *   ALLOWLIST  a value that is correct. A brand, a unit, a code, a keyboard
 *              key label. It stays forever, so its entry names the file and the
 *              reason in one line, and a gate refuses the whole run when an
 *              entry has no reason.
 *
 *   RATCHET    a real defect that is written down and waiting for its owner.
 *              The gate is green while the set of findings is EXACTLY the
 *              pinned set; a new finding fails, and a pin whose defect is gone
 *              fails too, so the debt can only fall. This is the tree's own
 *              idiom (tools/design-rules/*.ratchet.json) and the reason a gate
 *              can land green without pretending the tree is clean.
 *
 * Every gate prints both counts, so neither file can grow unnoticed.
 */
import { readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Resolved from this file, not from the caller's cwd: the gate runner spawns
// gates from apps/web, and a default that depends on where you stand is a
// default that silently finds no allowlist and skips nothing.
const GUARDS_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const DEFAULT_ALLOWLIST = path.join(GUARDS_DIR, 'allowlist.json');
export const DEFAULT_RATCHET = path.join(GUARDS_DIR, 'ratchet.json');
const MIN_REASON = 15;

function load(file, fallback, kind) {
  const target = path.resolve(file ?? fallback);
  if (!statSync(target, { throwIfNoEntry: false })) {
    return { entries: [], path: target, problems: [], missing: true, kind };
  }
  let parsed;
  try {
    parsed = JSON.parse(readFileSync(target, 'utf8'));
  } catch (error) {
    return {
      entries: [],
      path: target,
      problems: [`${kind} is not valid JSON: ${error.message}`],
      kind,
    };
  }
  const entries = Array.isArray(parsed) ? parsed : parsed?.entries;
  if (!Array.isArray(entries)) {
    return { entries: [], path: target, problems: [`${kind} has no "entries" array`], kind };
  }
  const problems = [];
  entries.forEach((entry, i) => {
    const where = entry?.file ? `${entry.file}` : `${kind} entry ${i}`;
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
      problems.push(`${kind} entry ${i}: not an object`);
      return;
    }
    if (!/^(G[1-5]|\*)$/.test(String(entry.gate ?? ''))) {
      problems.push(`${where}: gate must be G1..G5 or "*"`);
    }
    if (typeof entry.file !== 'string' || entry.file.trim() === '') {
      problems.push(`${where}: file is required`);
    }
    if (typeof entry.match !== 'string' || entry.match.trim() === '') {
      problems.push(`${where}: match is required ("*" skips every finding in that file)`);
    }
    if (typeof entry.reason !== 'string' || entry.reason.trim().length < MIN_REASON) {
      problems.push(`${where}: no reason - every ${kind} entry names why, in one line`);
    }
  });
  return { entries, path: target, problems, missing: false, kind };
}

export const loadAllowlist = (file) => load(file, DEFAULT_ALLOWLIST, 'allowlist');
export const loadRatchet = (file) => load(file, DEFAULT_RATCHET, 'ratchet');

/** A finding is { gate, file, line, subject, value, message }. */
export function entryMatches(entry, finding) {
  if (entry.gate !== '*' && entry.gate !== finding.gate) return false;
  const file = finding.file;
  const entryFile = entry.file;
  const fileOk =
    file === entryFile ||
    file.endsWith(`/${entryFile}`) ||
    file.startsWith(`${entryFile}/`) ||
    file.includes(entryFile);
  if (!fileOk) return false;
  if (entry.match === '*') return true;
  return `${finding.subject ?? ''}\u0000${finding.value ?? ''}\u0000${finding.message ?? ''}`.includes(
    entry.match,
  );
}

/**
 * Split findings into kept and skipped. `stale` names entries of this gate that
 * matched nothing: for the allowlist that is a note (the value may legitimately
 * be gone), for the ratchet it is a failure (the defect was fixed and the pin
 * has to go, or it will hide the next one).
 */
export function applyAllowlist(findings, list, gate) {
  const kept = [];
  const skipped = [];
  const used = new Set();
  for (const finding of findings) {
    const hit = list.entries.findIndex((entry) => entryMatches(entry, { gate, ...finding }));
    if (hit >= 0) {
      used.add(hit);
      skipped.push({
        file: finding.file,
        line: finding.line,
        subject: finding.subject,
        value: finding.value,
        reason: list.entries[hit].reason,
      });
    } else {
      kept.push(finding);
    }
  }
  // Only an entry that names THIS gate can be stale for it: a "*" entry is
  // shared, and it matching nothing here only means another gate produces that
  // finding.
  const stale = list.entries
    .map((entry, index) => ({ entry, index }))
    .filter(({ entry, index }) => !used.has(index) && entry.gate === gate)
    .map(({ entry }) => `${entry.file} :: ${entry.match}`);
  return { kept, skipped, total: skipped.length, stale };
}
