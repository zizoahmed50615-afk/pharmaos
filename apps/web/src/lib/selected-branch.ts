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
