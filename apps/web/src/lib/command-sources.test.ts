/**
 * The palette's sources and their two rules (plan item 10, round 1).
 *
 * The plan's own unit test name for this item is palette.debounce-cancels-stale;
 * the debounce number lives here and the cancellation is proven in the component
 * round. The permission rule is here because it decides which sources are called
 * at all.
 */
import { describe, expect, it } from 'vitest';

import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';

import {
  PALETTE_DEBOUNCE_MS,
  PALETTE_KINDS,
  PALETTE_SOURCES,
  flatResults,
  groupResults,
  sourcesForRole,
  type PaletteResult,
} from './command-sources';

const result = (kind: PaletteResult['kind'], id: string): PaletteResult => ({
  kind,
  id,
  title: id,
  subtitle: '',
  href: `/${kind}`,
});

describe('palette sources', () => {
  it('palette.four-sources-no-new-route: the plan names four, and only four', () => {
    expect(PALETTE_SOURCES.map((source) => source.kind)).toEqual([...PALETTE_KINDS]);
    expect(PALETTE_SOURCES).toHaveLength(4);
    for (const source of PALETTE_SOURCES) {
      expect(source.permission).toBeTruthy();
      expect(source.labelKey).toMatch(/^palette\.kind\./);
    }
  });

  it('palette.filters-sources-by-permission: an unpermitted source is never called', () => {
    // The plan: "مستخدم بلا صلاحية الأصناف مثلًا: مصدر الأصناف لا يُنادى أصلًا".
    // The sources gate on the SESSION's permission set, so the role has to be put in place first - the same wiring
    // the shell does at login.
    const asRole = (role: string | null) =>
      setEffectivePermissions(
        role ? Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission(role, code)) : [],
      );
    asRole('viewer');
    const viewer = sourcesForRole('viewer').map((source) => source.kind);
    expect(viewer).not.toContain('pos'); // a viewer cannot open a sale
    // A viewer CAN open the returns screen (sales.view), so the invoice source
    // stays - my first draft of this test asserted otherwise and was wrong.
    expect(viewer).toContain('invoices');
    asRole(null);
    expect(sourcesForRole(null)).toEqual([]);
    asRole('super_admin');
    expect(sourcesForRole('super_admin').map((source) => source.kind)).toEqual([...PALETTE_KINDS]);
  });

  it('palette.debounce-is-250: the plan number, not a guess', () => {
    expect(PALETTE_DEBOUNCE_MS).toBe(250);
  });

  it('palette.groups-by-kind-in-the-plan-order: and never an empty heading', () => {
    const groups = groupResults([
      result('invoices', 'inv-1'),
      result('catalog', 'med-1'),
      result('catalog', 'med-2'),
    ]);
    expect(groups.map((group) => group.kind)).toEqual(['catalog', 'invoices']);
    expect(groups[0]?.results.map((item) => item.id)).toEqual(['med-1', 'med-2']);
    expect(groupResults([])).toEqual([]);
  });

  it('palette.arrows-walk-the-grouped-order: the flat list matches what is drawn', () => {
    const results = [
      result('invoices', 'inv-1'),
      result('pos', 'pos-1'),
      result('customers', 'cus-1'),
    ];
    expect(flatResults(results).map((item) => item.id)).toEqual(['pos-1', 'cus-1', 'inv-1']);
  });
});
