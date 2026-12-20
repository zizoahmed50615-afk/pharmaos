'use client';

/**
 * The palette as the shell mounts it (plan item 10).
 *
 * The layout should not have to know where the branch id, the role or the route
 * come from, so they are gathered here: the branch through the same
 * useSelectedBranch hook every screen uses, the role from the session, the route
 * from the router. The palette itself stays a pure-ish component that a test can
 * hand a fake API.
 */
import { useQuery } from '@tanstack/react-query';
import { usePathname } from 'next/navigation';

import { CommandPalette } from '@/components/command-palette';
import { listInventoryBranches } from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { realPaletteApi } from '@/lib/command-api';
import { useSelectedBranch } from '@/lib/use-selected-branch';

export function CommandPaletteMount() {
  const role = useAuth((state) => state.user?.role);
  const pathname = usePathname();
  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  const { branchId } = useSelectedBranch(branches);

  return (
    <CommandPalette
      role={role}
      branchId={branchId}
      // A FAILED BRANCH READ IS NOT A PALETTE WITH NO STOCK IN IT. Without this the stock search
      // ran with no branch, failed, and the palette named «نقطة البيع» as a failed source - true,
      // and not the reason. The reason is that the branch list did not answer.
      branchUnread={branchesQuery.isError}
      api={realPaletteApi}
      pathname={pathname}
    />
  );
}
