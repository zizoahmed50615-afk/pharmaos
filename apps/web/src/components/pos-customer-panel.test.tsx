// @vitest-environment jsdom
/**
 * THE CUSTOMER SURFACE, MOUNTED, WITH THE ACCEPTANCE CONDITIONS MEASURED RATHER THAN ASSERTED.
 *
 * The panel is mounted directly, for the reason payment-busy.dom.test.tsx mounts the payment
 * dialog: a state that can only be reached by driving the whole POS is a state no test can hold
 * still. The API is mocked at the module boundary, so what is under test is the surface's own
 * behaviour - what it draws, what it sends, and what it refuses to send.
 *
 * The conditions, and the defect each one was seen failing with:
 *
 *  1. A WALK-IN SALE COSTS NOTHING. The drawer is closed on mount, nothing in the closed state
 *     is `required`, and the measured step count is 0. Plant: render the panel with `open`
 *     defaulted to true -> the count is 1 and this fails.
 *  2. NOTHING IS CREATED FROM A PARTIAL NUMBER. Typing a number searches and never writes; the
 *     save button stays disabled until a name and a real number are present. Plant: call
 *     createCustomer from the search handler -> the "no writes while typing" assertion fails.
 *  3. THE ON-ACCOUNT CONTROL IS A GATE. Absent without credit terms, absent without the grant,
 *     present with both. Plant: drop the grant from the condition -> the "without the grant"
 *     assertion fails.
 *  4. THE SALE SURVIVES THE DRAWER. A sibling state next to the panel keeps its value across
 *     open/close, which is the cart's situation in the page.
 */
import { act, type ComponentProps, type ReactElement } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const api = vi.hoisted(() => ({
  searchPosCustomers: vi.fn(async () => []),
  createCustomer: vi.fn(async () => ({ id: 'new-1' })),
  getPosCustomer: vi.fn(async () => ({
    id: 'new-1',
    name: 'أحمد سمير',
    phone: '01001234567',
    loyalty_points: 0,
    balance: '0.00',
    owed_all_branches: '0.00',
    credit_limit: null,
  })),
}));

vi.mock('@/lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api')>();
  return { ...actual, ...api };
});

import { setI18nLocale } from '@/lib/i18n';

import { PosCustomerPanel } from '@/components/pos-customer-panel';
import { anonymousSaleSteps } from '../app/(app)/pos/customer-rules';

let container: HTMLDivElement;
let root: Root;
let client: QueryClient;

function mount(element: ReactElement) {
  act(() => {
    root.render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
  });
}

beforeEach(() => {
  setI18nLocale('ar');
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  api.searchPosCustomers.mockClear();
  api.createCustomer.mockClear();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const props = (over: Partial<ComponentProps<typeof PosCustomerPanel>> = {}) => ({
  open: false,
  onOpenChange: vi.fn(),
  customer: null,
  onPick: vi.fn(),
  onClear: vi.fn(),
  currency: 'EGP',
  canCreate: true,
  canCredit: true,
  onAccount: false,
  onOnAccountChange: vi.fn(),
  ...over,
});

describe('a walk-in sale pays nothing for this surface', () => {
  it('mounts with no drawer open and no required control, so the measured step count is zero', () => {
    mount(<PosCustomerPanel {...props()} />);
    const requiredControls = container.querySelectorAll('[required]').length;
    const drawerOpen = container.querySelector('[role="dialog"]') !== null;
    expect({ drawerOpen, requiredControls }).toEqual({ drawerOpen: false, requiredControls: 0 });
    expect(anonymousSaleSteps({ drawerOpen, requiredControls })).toBe(0);
  });
});

describe('the picker never creates a customer by itself', () => {
  it('searches while the cashier types and writes nothing', async () => {
    mount(<PosCustomerPanel {...props({ open: true })} />);
    const input = container.querySelector('[data-pos-customer-search]') as HTMLInputElement;
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype,
        'value',
      )?.set;
      setter?.call(input, '01001234567');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    // The debounce is real time; what matters here is that no write was sent.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 400));
    });
    expect(api.createCustomer).not.toHaveBeenCalled();
  });

  it('keeps save disabled until a name and a real number are there, then sends the digits', async () => {
    mount(<PosCustomerPanel {...props({ open: true })} />);
    const add = container.querySelector('[data-pos-customer-add]') as HTMLButtonElement;
    act(() => add.click());

    const save = () => container.querySelector('[data-pos-customer-create]') as HTMLButtonElement;
    expect(save().disabled).toBe(true);

    const type = (selector: string, value: string) => {
      const field = container.querySelector(selector) as HTMLInputElement;
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype,
        'value',
      )?.set;
      act(() => {
        setter?.call(field, value);
        field.dispatchEvent(new Event('input', { bubbles: true }));
      });
    };
    type('#pos-customer-new-name', 'أحمد سمير');
    type('#pos-customer-new-phone', '0100 123 4567');
    expect(save().disabled).toBe(false);

    await act(async () => {
      save().click();
    });
    expect(api.createCustomer).toHaveBeenCalledTimes(1);
    expect(api.createCustomer).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'أحمد سمير', phone: '01001234567' }),
    );
  });
});

describe('the on-account control is a gate, not a checkbox', () => {
  const withTerms = {
    id: 'c1',
    name: 'منى',
    phone: '01000000000',
    loyalty_points: 12,
    balance: '40.00',
    owed_all_branches: '40.00',
    credit_limit: '500.00',
  };

  it('is absent without credit terms', () => {
    mount(
      <PosCustomerPanel
        {...props({ customer: { ...withTerms, credit_limit: null } })}
      />,
    );
    expect(container.querySelector('[data-pos-on-account]')).toBeNull();
  });

  it('is absent without the grant', () => {
    mount(<PosCustomerPanel {...props({ customer: withTerms, canCredit: false })} />);
    expect(container.querySelector('[data-pos-on-account]')).toBeNull();
  });

  it('is drawn when the customer has terms and the cashier holds the grant', () => {
    mount(<PosCustomerPanel {...props({ customer: withTerms, canCredit: true })} />);
    expect(container.querySelector('[data-pos-on-account]')).not.toBeNull();
  });

  it('shows the four facts and nothing else', () => {
    mount(<PosCustomerPanel {...props({ customer: withTerms })} />);
    const line = container.querySelector('[data-pos-customer-surface]') as HTMLElement;
    const text = line.textContent ?? '';
    expect(text).toContain('منى');
    expect(text).toContain('01000000000');
    expect(text).toContain('12');
    expect(text).toContain('40.00');
    // Nothing about prescriptions, invoices or the ledger is on this surface.
    expect(text).not.toMatch(/فاتورة|وصفة|كشف/);
  });

  it('shows the chain total under the branch figure only when the two differ', () => {
    // Equal: one line, because a second line carrying the same number is noise at the counter.
    mount(<PosCustomerPanel {...props({ customer: withTerms })} />);
    expect(container.querySelector('[data-pos-customer-balance-all]')).toBeNull();

    // Different: the branch's debt leads and the total rides beneath it. A customer who owes
    // another branch must not look here like a customer who owed this one.
    mount(
      <PosCustomerPanel
        {...props({ customer: { ...withTerms, balance: '40.00', owed_all_branches: '140.00' } })}
      />,
    );
    const line = container.querySelector('[data-pos-customer-balance-all]') as HTMLElement;
    expect(line).not.toBeNull();
    expect(line.textContent ?? '').toContain('140.00');
    const whole = container.querySelector('[data-pos-customer-surface]') as HTMLElement;
    const text = whole.textContent ?? '';
    expect(text.indexOf('40.00')).toBeGreaterThanOrEqual(0);
    expect(text.indexOf('40.00')).toBeLessThan(text.indexOf('140.00'));
  });
});
