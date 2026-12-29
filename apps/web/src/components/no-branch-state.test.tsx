// @vitest-environment jsdom
/**
 * The state ten screens show before this device has a branch.
 *
 * The defect it replaces: a bare centred paragraph reading «لا يوجد فرع. أنشئ
 * فرعاً أولاً» with nothing to press, on a screen that had no way to create one.
 * The two properties that matter are the pair of them - an editor gets a control
 * that goes to the one place that fixes it, and a reader who cannot create a
 * branch is told who can instead of being handed a control that refuses.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';

import { setI18nLocale, t } from '@/lib/i18n';
import { useAuth } from '@/lib/auth-store';
import { NoBranchState } from './no-branch-state';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const push = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn() }),
}));

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  setI18nLocale('ar');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  push.mockReset();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('NoBranchState', () => {
  it('offers an editor the one control that creates the branch', async () => {
    const grants = Object.keys(PERMISSIONS).filter((code) =>
      systemRoleHasPermission('super_admin', code),
    );
    setEffectivePermissions(grants);
    act(() =>
      useAuth.getState().setUser({
        id: 'u',
        username: 'owner',
        role: 'super_admin',
        full_name: 'owner',
        permissions: grants,
      } as never),
    );
    await act(async () => root.render(<NoBranchState />));

    expect(container.textContent).toContain(t('no_branch.title'));
    const control = container.querySelector('[data-no-branch-action]') as HTMLButtonElement | null;
    expect(control).not.toBeNull();
    expect(control?.textContent).toContain(t('no_branch.action'));

    await act(async () => control?.click());
    // The wizard, not the branch screen: its till step creates the branch AND the counter.
    expect(push).toHaveBeenCalledWith('/setup');
  });

  it('names who can act instead, and shows no control, to a reader who cannot', async () => {
    setEffectivePermissions(['inventory.view']);
    act(() =>
      useAuth.getState().setUser({
        id: 'u',
        username: 'cashier',
        role: 'cashier',
        full_name: 'cashier',
        permissions: ['inventory.view'],
      } as never),
    );
    await act(async () => root.render(<NoBranchState />));

    expect(container.textContent).toContain(t('no_branch.ask_manager'));
    expect(container.textContent).not.toContain(t('no_branch.action'));
    expect(container.querySelector('[data-no-branch-action]')).toBeNull();
  });
});
