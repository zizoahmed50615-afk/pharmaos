'use client';

/**
 * The remembered branch, as a hook.
 *
 * `branches[0]` was the default on ten screens. It is right for a pharmacy with
 * one branch and wrong for every other pharmacy: the screen shows another
 * branch's stock and reports while looking completely normal. This hook is the
 * shared answer — the branch the user last chose, while it is still one they can
 * use, otherwise the first one.
 *
 * The choice is remembered in `localStorage` per device, which is the right scope
 * for an offline-first till: the cashier's screen reopens on the branch they were
 * working in.
 */

import { useCallback, useEffect, useState } from 'react';

import {
  readStoredBranchId,
  resolveSelectedBranch,
  writeStoredBranchId,
  type BranchLike,
} from './selected-branch';

export interface SelectedBranch {
  /** Empty until the list has loaded and a branch resolved. */
  branchId: string;
  /** Choose a branch and remember it on this device. */
  selectBranch: (branchId: string) => void;
}

export function useSelectedBranch<T extends BranchLike>(branches: readonly T[]): SelectedBranch {
  const [branchId, setBranchId] = useState('');

  useEffect(() => {
    // Resolve on every list change, so a branch that disappears (deleted or
    // membership revoked) moves the screen to a branch the user still has.
    const resolved = resolveSelectedBranch(
      branches,
      readStoredBranchId(typeof window === 'undefined' ? null : window.localStorage),
    );
    if (resolved === null) {
      if (branchId !== '') setBranchId('');
      return;
    }
    if (resolved.id !== branchId) setBranchId(resolved.id);
  }, [branches, branchId]);

  const selectBranch = useCallback((next: string) => {
    setBranchId(next);
    writeStoredBranchId(typeof window === 'undefined' ? null : window.localStorage, next);
  }, []);

  return { branchId, selectBranch };
}
