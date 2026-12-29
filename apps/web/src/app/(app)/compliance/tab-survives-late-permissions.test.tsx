// @vitest-environment jsdom
/**
 * THE TAB THE PAGE SHOWS MUST NOT BE DECIDED BEFORE THE SESSION ARRIVES.
 *
 * The first version resolved the tab in a useState initializer. The initializer runs once, on the
 * first render, and the first render happens before /auth/me's codes are in the store - so it
 * resolved to null and stayed null. A user holding all four permissions then read the
 * misconfigured-role sentence. A captured frame proved it: the client held 68 codes and the page
 * drew zero tabs.
 *
 * This test mounts the page with an EMPTY store, then installs the codes, which is the order the
 * browser actually sees. It fails on the tree before the fix (zero tabs after the codes arrive)
 * and passes after it.
 */

import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@tanstack/react-query', () => ({
  useQuery: (options: { queryKey?: readonly unknown[] }) => ({
    // The page refuses to draw without a branch, and that guard is not what this test is about.
    data: options.queryKey?.[0] === 'inv-branches' ? [{ id: 'b1', currency_code: 'EGP' }] : undefined,
    isPending: false,
    isError: false,
    error: null,
  }),
  useMutation: () => ({ mutate: () => {}, mutateAsync: async () => {}, isPending: false }),
  useQueryClient: () => ({ invalidateQueries: async () => {} }),
}));

vi.mock('@/lib/use-selected-branch', () => ({
  useSelectedBranch: () => ({ branchId: 'b1', selectBranch: () => {} }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { error: () => {}, success: () => {} } }));

import { useAuth } from '@/lib/auth-store';

import CompliancePage from './page';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

const ALL_FOUR = [
  'compliance.ereceipt',
  'compliance.tt_report',
  'reports.inventory',
  'compliance.dispense_review',
];

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  useAuth.getState().setUser(null);
});

describe('the compliance tab strip', () => {
  it('draws the tabs a permitted user holds when the codes arrive after the first render', () => {
    // The order the browser sees: the shell mounts, /auth/me has not answered.
    act(() => {
      root.render(<CompliancePage />);
    });
    expect(container.querySelectorAll('[role="tab"]').length).toBe(0);
    // AND IT DOES NOT BLAME THE ROLE YET. "Not told yet" is a spinner, not a sentence.
    expect(container.querySelector('[data-compliance-no-tabs]')).toBeNull();

    // /auth/me answers with the effective codes.
    act(() => {
      useAuth.getState().setUser({
        id: 'u1',
        username: 'owner',
        full_name: 'Owner',
        role: 'owner',
        permissions: ALL_FOUR,
      } as never);
    });

    const tabs = container.querySelectorAll('[role="tab"]');
    expect(tabs.length).toBe(4);
    expect(container.querySelector('[data-compliance-no-tabs]')).toBeNull();
  });

  it('says the role holds nothing only once the codes are known and empty', () => {
    act(() => {
      root.render(<CompliancePage />);
    });
    act(() => {
      useAuth.getState().setUser({
        id: 'u2',
        username: 'viewer',
        full_name: 'Viewer',
        role: 'viewer',
        permissions: [],
      } as never);
    });
    expect(container.querySelectorAll('[role="tab"]').length).toBe(0);
    expect(container.querySelector('[data-compliance-no-tabs]')).not.toBeNull();
  });
});
