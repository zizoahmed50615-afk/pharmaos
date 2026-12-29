/**
 * Which branch is the screen looking at?
 *
 * Every page used to answer that with `branches[0]`, which is only correct for a
 * pharmacy that has exactly one branch. In a two-branch pharmacy it silently
 * shows the first branch's stock, customers and reports no matter which branch
 * the user works in — and the failure looks like wrong data, not like a missing
 * feature.
 *
 * The rule here is deliberately boring and testable:
 *   * the remembered branch wins while it is still one the caller may use;
 *   * otherwise the first available branch;
 *   * nothing at all when the caller has none.
 *
 * Storage is passed in rather than reached for, so this module is pure and can
 * be tested without a browser (the same shape the rest of `lib/` uses).
 */

export const BRANCH_STORAGE_KEY = 'pharmaos.selectedBranchId';

export interface BranchLike {
  id: string;
  name: string;
}

/** The slice of Storage this module needs — `window.localStorage` or a stub. */
export interface BranchStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

function normaliseId(value: string | null | undefined): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

/**
 * The branch a screen should show.
 *
 * A remembered id that no longer resolves (branch deleted, membership revoked,
 * stale storage from another device profile) falls back to the first available
 * branch instead of rendering an empty screen.
 */
export function resolveSelectedBranch<T extends BranchLike>(
  branches: readonly T[],
  storedId: string | null | undefined,
): T | null {
  if (branches.length === 0) return null;
  const wanted = normaliseId(storedId);
  if (wanted !== null) {
    const match = branches.find((branch) => branch.id === wanted);
    if (match) return match;
  }
  return branches[0] ?? null;
}

/** Read the remembered branch id. Unreadable storage is "nothing remembered". */
export function readStoredBranchId(storage: BranchStorage | null | undefined): string | null {
  if (!storage) return null;
  try {
    return normaliseId(storage.getItem(BRANCH_STORAGE_KEY));
  } catch {
    return null; // private mode, disabled storage, quota errors — never fatal
  }
}

/** Remember a branch, or forget it when the id is empty. */
export function writeStoredBranchId(
  storage: BranchStorage | null | undefined,
  branchId: string | null | undefined,
): void {
  if (!storage) return;
  try {
    const wanted = normaliseId(branchId);
    if (wanted === null) {
      storage.removeItem(BRANCH_STORAGE_KEY);
    } else {
      storage.setItem(BRANCH_STORAGE_KEY, wanted);
    }
  } catch {
    // Remembering the choice is a convenience, not a requirement.
  }
}

/**
 * The branch's NAME, remembered beside its id.
 *
 * The id is what a screen needs to ask the right question; the name is what the top bar needs
 * to answer "which branch am I selling from". Until 2026-12-20 the bar resolved the name from
 * the branch list on every render, so a failed read of that list deleted the name entirely and
 * left the shell saying nothing about where the till was. A failed read is not a pharmacy with
 * no branch, and the last name this device read is still the best answer it has - it is marked
 * as remembered, not as fresh, by the caller.
 */
export const BRANCH_NAME_STORAGE_KEY = 'pharmaos.selectedBranchName';

/** Read the remembered branch name. Unreadable storage is "nothing remembered". */
export function readStoredBranchName(storage: BranchStorage | null | undefined): string | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(BRANCH_NAME_STORAGE_KEY);
    if (typeof raw !== 'string') return null;
    const trimmed = raw.trim();
    return trimmed.length > 0 ? trimmed : null;
  } catch {
    return null; // private mode, disabled storage, quota errors — never fatal
  }
}

/** Remember a branch's name, or forget it when the name is empty. */
export function writeStoredBranchName(
  storage: BranchStorage | null | undefined,
  name: string | null | undefined,
): void {
  if (!storage) return;
  try {
    const trimmed = (name ?? '').trim();
    if (trimmed.length === 0) {
      storage.removeItem(BRANCH_NAME_STORAGE_KEY);
    } else {
      storage.setItem(BRANCH_NAME_STORAGE_KEY, trimmed);
    }
  } catch {
    // Remembering the name is a convenience, not a requirement.
  }
}
