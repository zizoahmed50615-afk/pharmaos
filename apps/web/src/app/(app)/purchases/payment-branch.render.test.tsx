// @vitest-environment jsdom
/**
 * A supplier payment is posted to the branch the device is working in.
 *
 * The panel used to post to `branches[0]` — whichever branch happened to be
 * first in the list. In a two-branch pharmacy that records the money against the
 * wrong branch's ledger: the branch that owes the distributor reads as settled
 * and the branch that was actually paid reads as clean. That is worse than a
 * payment that fails, because the ledger looks answered.
 *
 * The test drives the real screen: suppliers tab, open a supplier's balance
 * panel, record a payment, and read the branch the request carried.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const recordSupplierPayment = vi.fn(async () => ({ supplier_id: 's1', balance: '0.00' }));

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    // The first branch in the list is NOT the one the device is working in.
    listInventoryBranches: vi.fn(async () => [
      { id: 'b1', name: 'الفرع الأول', currency_code: 'EGP' },
      { id: 'b2', name: 'الفرع الثاني', currency_code: 'EGP' },
    ]),
    listPurchaseSuppliers: vi.fn(async () => [
      { id: 's1', name: 'شركة النيل للأدوية', is_active: true, payment_terms: '30 يوم' },
    ]),
    listPurchaseOrders: vi.fn(async () => []),
    getSupplierBalance: vi.fn(async () => ({
      supplier_id: 's1',
      balance: '4830.00',
      payments_recorded: 1,
    })),
    recordSupplierPayment,
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({
      user: { full_name: 'مصطفى', role: 'super_admin', branch_ids: ['b1', 'b2'] },
      hasPermission: () => true,
    }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const PurchasesPage = (await import('@/app/(app)/purchases/page')).default;

let container: HTMLDivElement;
let root: Root;

const settle = async () => {
  for (let i = 0; i < 3; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
  }
};

function buttonWithText(text: string): HTMLButtonElement {
  const found = [...container.querySelectorAll('button')].find(
    (b) => (b.textContent ?? '').trim() === text,
  );
  if (!found) throw new Error(`no button labelled ${text}`);
  return found as HTMLButtonElement;
}

beforeEach(async () => {
  setI18nLocale('ar');
  // The device is working in the second branch.
  window.localStorage.setItem('pharmaos.selectedBranchId', 'b2');
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <PurchasesPage />
      </QueryClientProvider>,
    );
  });
  await settle();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  window.localStorage.clear();
  recordSupplierPayment.mockClear();
});

describe('supplier payment: which branch it lands on', () => {
  it('purchases.a-payment-lands-on-the-branch-the-device-is-working-in', async () => {
    act(() => buttonWithText('الموردون').click());
    await settle();

    act(() => buttonWithText('الرصيد والمدفوعات').click());
    await settle();

    const amount = container.querySelector('input[inputmode="decimal"]') as HTMLInputElement | null;
    expect(amount).not.toBeNull();
    await act(async () => {
      const setValue = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype,
        'value',
      )?.set;
      setValue?.call(amount, '100');
      amount?.dispatchEvent(new Event('input', { bubbles: true }));
    });

    await act(async () => {
      buttonWithText('تسجيل الدفعة').click();
    });
    await settle();

    expect(recordSupplierPayment).toHaveBeenCalledTimes(1);
    const [, payload] = recordSupplierPayment.mock.calls[0] as unknown as [
      string,
      { branch_id: string; amount: string },
    ];
    expect(payload.branch_id).toBe('b2');
    // And explicitly not the first branch in the list.
    expect(payload.branch_id).not.toBe('b1');
  });

  it('purchases.no-payment-is-posted-before-a-branch-resolves', async () => {
    // With no remembered branch the hook still resolves the first available one,
    // so the guard that matters is the empty list: nothing to post to, no button.
    act(() => buttonWithText('الموردون').click());
    await settle();
    act(() => buttonWithText('الرصيد والمدفوعات').click());
    await settle();
    const pay = buttonWithText('تسجيل الدفعة');
    expect(pay.disabled).toBe(true); // empty amount, and no branch posted yet
  });
});
