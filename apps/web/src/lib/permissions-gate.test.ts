/**
 * The screen gate answers from the server's set, not from the role's name.
 *
 * This is the property two comments on the old roles screen contradicted each other about, and a
 * comment cannot settle it. `hasPermission` used to read the static matrix keyed by role code, which
 * answers false for every custom role - so a pharmacy could build a role, assign it, and find the
 * screens blank while the API allowed the calls.
 *
 * The test passes a role code the matrix has never heard of, because that is the case the static
 * table cannot answer and the only one that proves which source the answer came from.
 */

import { hasPermission, permissionsLoaded, setEffectivePermissions } from '@pharmaos/shared';
import { afterEach, describe, expect, it } from 'vitest';

afterEach(() => setEffectivePermissions(null));

describe('hasPermission', () => {
  it('answers a custom role by its permissions, not by its name', () => {
    setEffectivePermissions(['settings.users', 'inventory.view']);
    expect(hasPermission('clerk_ab12cd', 'settings.users')).toBe(true);
    expect(hasPermission('clerk_ab12cd', 'inventory.view')).toBe(true);
    expect(hasPermission('clerk_ab12cd', 'sales.void')).toBe(false);
  });

  it('gives the same answer whatever the role is called', () => {
    setEffectivePermissions(['inventory.view']);
    // A built-in role that the static matrix WOULD grant settings.users to, and a code it has never
    // seen: the server says this person does not have it, and the screen must agree with the server.
    expect(hasPermission('super_admin', 'settings.users')).toBe(false);
    expect(hasPermission('clerk_ab12cd', 'settings.users')).toBe(false);
    // And the one thing the server did grant is granted under both names.
    expect(hasPermission('super_admin', 'inventory.view')).toBe(true);
    expect(hasPermission('clerk_ab12cd', 'inventory.view')).toBe(true);
  });

  it('fails closed before the set arrives, and says so', () => {
    setEffectivePermissions(null);
    expect(permissionsLoaded()).toBe(false);
    expect(hasPermission('super_admin', 'settings.users')).toBe(false);
  });
});
