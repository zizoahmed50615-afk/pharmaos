// @vitest-environment jsdom
/**
 * THE BUSY SERVER, ON THE SCREEN, IN A REAL DOM.
 *
 * `server-busy.test.ts` proves what the client decides and what it puts on the wire. It cannot
 * prove the three things the cashier actually meets, and those are the ones this file mounts:
 *
 *   1. the sentence is on the screen, in Arabic, with the wait the server named - not a toast that
 *      is gone before the queue moves, and not the generic sentence;
 *   2. the cart is untouched: the dialog's own summary still names the lines and the money, the
 *      commit is still there to press, and the sale callback was never called;
 *   3. nothing was reported as a generic failure - the toast queue is empty, because the notice is
 *      the message.
 *
 * And then the end of the state: after the one automatic retry has also met a busy server, the
 * notice stays and stops promising another attempt, so the cashier is told to press the button.
 *
 * The dialog is mounted directly rather than through the page. A screen that can only be reached by
 * driving the whole POS is a state no test can hold still, and the press this file makes is the same
 * press - the form's own submit, which is what the commit button does.
 */
import { act, useState } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { counted, LINES } from '@/lib/arabic-count';
import { formatMoney } from '@/lib/format';
import type { CartLine } from '@/lib/pos-cart-store';
import { setI18nLocale, t } from '@/lib/i18n';
import { useToasts } from '@/lib/toast-store';
import { clearAllIdempotencyKeys } from '@/lib/idempotency';

import { PaymentModal } from './page';

let container: HTMLDivElement;
let root: Root;
let client: QueryClient;

const CART: CartLine[] = [
  {
    medicationId: 'm1',
    name: 'بانادول 500 مجم 20 قرص',
    shelfLocation: 'A1',
    levels: [
      { id: 'p1', level: 1, name_ar: 'علبة', selling_price: '45.00', is_default_sale: true },
    ],
    packagingId: 'p1',
    unitName: 'علبة',
    unitPrice: '45.00',
    qty: '1',
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  },
  {
    medicationId: 'm2',
    name: 'أوجمنتين 1 جم 14 قرص',
    shelfLocation: 'B4',
    levels: [
      { id: 'p2', level: 1, name_ar: 'علبة', selling_price: '80.00', is_default_sale: true },
    ],
    packagingId: 'p2',
    unitName: 'علبة',
    unitPrice: '80.00',
    qty: '1',
    requiresPrescription: false,
    controlled: false,
    prescriptionItemId: null,
    prescriptionRemainingHint: null,
    expiryWarning: null,
  },
];

const TOTAL = 125;

const busyResponse = (seconds: number) =>
  new Response(
    JSON.stringify({
      success: false,
      error: {
        code: 'E-BKP-005',
        message: 'The system is temporarily unavailable for maintenance.',
      },
    }),
    {
      status: 503,
      headers: { 'Content-Type': 'application/json', 'Retry-After': String(seconds) },
    },
  );

beforeEach(() => {
  setI18nLocale('ar');
  clearAllIdempotencyKeys();
  useToasts.setState({ toasts: [] });
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  document.body.innerHTML = '';
  vi.unstubAllGlobals();
});

type Props = { onDone?: () => void; onClose?: () => void };

/**
 * The page's half of the contract, in three lines: it owns the busy state and hands the setter to
 * the dialog. Held as React state, not as a closure variable - a variable would never re-render the
 * dialog, and the test would pass on a screen that never showed the notice.
 */
function Screen({ onDone, onClose }: { onDone: () => void; onClose: () => void }) {
  const [busy, setBusy] = useState<Parameters<typeof PaymentModal>[0]['busy']>(null);
  return (
    <QueryClientProvider client={client}>
      <PaymentModal
        branchId="b1"
        cart={CART}
        clientTotal={TOTAL}
        redeemPoints={0}
        discountPercent={null}
        discountApproval={null}
        onApproval={() => {}}
        serials={[]}
        stockAcks={{}}
        currency="EGP"
        customerId={null}
        canCredit={false}
        onAccount={false}
        ddiAckToken={null}
        busy={busy}
        onBusy={setBusy}
        // The page's three new props, at their quiet values: this test is about the busy notice,
        // and a sale that is refused for its total is a different screen's subject.
        expectedTotal="24.00"
        saleCartKey="pos"
        belowCostAcks={{}}
        onBelowCost={() => {}}
        onPriceChanged={() => {}}
        onUnresolved={() => {}}
        onClose={onClose}
        onDone={onDone}
        onStockError={() => {}}
      />
    </QueryClientProvider>
  );
}

function render(props: Props = {}) {
  const onDone = props.onDone ?? (() => {});
  const onClose = props.onClose ?? (() => {});
  act(() => root.render(<Screen onDone={onDone} onClose={onClose} />));
  return { onDone };
}

const submit = () => container.querySelector<HTMLButtonElement>('button[type="submit"]');
const notice = () => container.querySelector<HTMLElement>('[data-pos-server-busy]');

const press = async () => {
  const form = container.querySelector('form');
  expect(form).not.toBeNull();
  await act(async () => {
    form?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    // The submit starts the mutation; the first answer is a microtask away.
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  });
};

const settle = async (ms: number) => {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms));
  });
};

describe('a busy server during a sale', () => {
  it('says so in Arabic with the wait, on the screen, and never as the generic sentence', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => busyResponse(2)),
    );
    render();
    await press();

    const box = notice();
    expect(box).not.toBeNull();
    // ANNOUNCED, NOT ONLY PAINTED: a role=status is what a screen reader hears.
    expect(box?.getAttribute('role')).toBe('status');
    // The sentence and its figure come from the dictionary and the counted-noun table, so the
    // noun agrees with the number and the copy is the product's, not this file's.
    expect(box?.textContent).toContain('النظام مشغول شوية، وهيرد بعد ثانيتين.');
    expect(box?.textContent).toContain(t('pos.server_busy_safe'));
    expect(box?.textContent).toContain(t('pos.server_busy_retrying'));
    // NOT THE GENERIC PATH: no toast was pushed for this failure.
    expect(useToasts.getState().toasts).toEqual([]);
    // The commit is still the commit - held while the one automatic attempt is in flight, not
    // replaced by a dead control or a second flow.
    expect(submit()).not.toBeNull();
    expect(submit()?.textContent).toContain(t('pos.completing'));

    // The retry lands (and is busy too) before this test ends: a pending attempt left behind would
    // fire inside the next test and count against its stub.
    await settle(2200);
    expect(notice()).not.toBeNull();
  });

  it('leaves the cart exactly as it was, and completes nothing', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => busyResponse(1)),
    );
    const done = vi.fn();
    render({ onDone: done });
    await press();

    // The money and the line count the cashier committed to are still on the screen, from the same
    // cart: a failed submit never touches the basket (it is page state, and nothing here clears it).
    expect(container.textContent).toContain(
      t('pos.pay_summary', { lines: counted(2, LINES), total: formatMoney(TOTAL, 'EGP') }),
    );
    expect(done).not.toHaveBeenCalled();
    expect(CART).toHaveLength(2);

    await settle(1200);
    expect(done).not.toHaveBeenCalled();
    expect(container.textContent).toContain(
      t('pos.pay_summary', { lines: counted(2, LINES), total: formatMoney(TOTAL, 'EGP') }),
    );
  });

  it('retries once on its own, and after that tells the cashier to press again', async () => {
    const seen: string[] = [];
    const fetchStub = vi.fn(async (url: string) => {
      seen.push(String(url));
      return busyResponse(1);
    });
    vi.stubGlobal('fetch', fetchStub);
    render();
    await press();
    // ONE attempt at the press; the second is the automatic retry, after the delay.
    expect(seen).toEqual(['/api/v1/pos/sale']);

    await settle(1400);

    expect(seen).toEqual(['/api/v1/pos/sale', '/api/v1/pos/sale']);
    const box = notice();
    expect(box).not.toBeNull();
    // THE PROMISE IS NOT RENEWED: one attempt was made, so the line names the button instead of
    // claiming another automatic try is coming.
    expect(box?.textContent).toContain(t('pos.server_busy_retry_spent'));
    expect(box?.textContent).not.toContain(t('pos.server_busy_retrying'));
    expect(useToasts.getState().toasts).toEqual([]);
    // ...and the commit is the cashier's again, which is what the sentence tells them to use.
    expect(submit()?.disabled).toBe(false);
    expect(submit()?.textContent).toContain(t('pos.complete_sale'));
  });

  it('a 500 is not this state: the notice stays away and the generic sentence is used', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({ success: false, error: { code: 'E-SYS-999', message: 'Boom.' } }),
            { status: 500, headers: { 'Content-Type': 'application/json' } },
          ),
      ),
    );
    render();
    await press();

    expect(notice()).toBeNull();
    expect(useToasts.getState().toasts.map((toast) => toast.tone)).toEqual(['error']);
  });
});
