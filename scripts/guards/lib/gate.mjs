/**
 * One judgement for every text gate: allowlist first, ratchet second, then the
 * severity split. Kept in one place so the five gates cannot drift apart in how
 * they treat the same finding.
 */
import { applyAllowlist, loadAllowlist, loadRatchet } from './allowlist.mjs';

export function loadJudgement(options) {
  const allowlist = loadAllowlist(options.allowlist);
  const ratchet = loadRatchet(options.ratchet);
  return { allowlist, ratchet, problems: [...allowlist.problems, ...ratchet.problems] };
}

export function judge({ id, findings, allowlist, ratchet, options }) {
  const allow = applyAllowlist(findings, allowlist, id);
  const pinned = applyAllowlist(allow.kept, ratchet, id);
  const violations = pinned.kept.filter((finding) => finding.severity !== 'note' || options.strict);
  const notes = pinned.kept.filter((finding) => finding.severity === 'note' && !options.strict);
  return {
    violations,
    notes,
    skipped: { allow: allow.total, ratchet: pinned.total, entries: allow.skipped },
    pinned: pinned.skipped,
    staleAllowlist: allow.stale,
    staleRatchet: pinned.stale,
  };
}
