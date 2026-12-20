// @vitest-environment jsdom
/**
 * The palette in a real DOM (plan item 10, round 3).
 *
 * The plan's own component test names: palette.opens-with-shortcut,
 * palette.esc-restores-focus, palette.partial-failure, palette.empty-state. Its
 * edge case about the sale screen is proven here too: on /pos the shortcut is
 * ignored, because a panel that swallowed the cashier's keys would cost a sale.
 */
import { act } from 'react';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { PALETTE_DEBOUNCE_MS } from '@/lib/command-sources';
import type { PaletteApi } from '@/lib/command-search';
import { PERMISSIONS, setEffectivePermissions, systemRoleHasPermission } from '@pharmaos/shared';
import { setI18nLocale, t } from '@/lib/i18n';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const { CommandPalette } = await import('./command-palette');

const fakeApi = (overrides: Partial<PaletteApi> = {}): PaletteApi => ({
  searchPos: vi.fn(async () => [
    { medication_id: 'med-1', trade_name: 'Panadol', trade_name_ar: 'بنادول' },
  ]),
  searchCatalog: vi.fn(async () => [{ id: 'med-2', trade_name: 'Aspirin', trade_name_ar: null }]),
  searchCustomers: vi.fn(async () => [{ id: 'cus-1', name: 'سارة', phone: '0100' }]),
  lookupInvoice: vi.fn(async () => null),
  ...overrides,
});

let container: HTMLDivElement;
let root: Root;
let api: PaletteApi;

beforeEach(() => {
  setI18nLocale('ar');
  // THE PALETTE GATES ON THE SERVER'S PERMISSION SET NOW, not on a role code. hasPermission() reads a
  // module-level set that the shell fills from the session (lib/auth-store.ts:27), and nothing fills it in a
  // unit test - so every source was filtered out, searchPalette returned before any request, and six tests
  // failed on "searchCatalog was not called" while the debounce was working perfectly. The set is derived from
  // the static matrix for the role the test renders, which is what the matrix is still for.
  setEffectivePermissions(
    Object.keys(PERMISSIONS).filter((code) => systemRoleHasPermission('super_admin', code)),
  );
  push.mockClear();
  api = fakeApi();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const render = (pathname = '/catalog') =>
  act(() =>
    root.render(<CommandPalette role="super_admin" branchId="b-1" api={api} pathname={pathname} />),
  );

const press = (init: KeyboardEventInit) =>
  act(() => {
    document.dispatchEvent(
      new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }),
    );
  });

const type = (value: string) => {
  const input = container.querySelector<HTMLInputElement>('[data-palette-input]');
  if (!input) throw new Error('no input');
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
};

const wait = async (ms: number) => {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms));
  });
};

describe('command palette', () => {
  it('palette.opens-with-shortcut: Ctrl+K opens it and focuses the box', () => {
    render();
    expect(container.querySelector('[data-command-palette]')).toBeNull();
    press({ key: 'k', ctrlKey: true });
    expect(container.querySelector('[data-command-palette]')).not.toBeNull();
    expect(document.activeElement).toBe(container.querySelector('[data-palette-input]'));
  });

  it('palette.esc-restores-focus: Esc closes and puts focus back where it was', () => {
    const before = document.createElement('button');
    document.body.appendChild(before);
    act(() => before.focus());
    render();
    press({ key: 'k', metaKey: true });
    expect(document.activeElement).toBe(container.querySelector('[data-palette-input]'));
    press({ key: 'Escape' });
    expect(container.querySelector('[data-command-palette]')).toBeNull();
    expect(document.activeElement).toBe(before);
    before.remove();
  });

  it('palette.debounce-cancels-stale: nothing is asked until the 250ms is up', async () => {
    const searchCatalog = vi.fn(async (term: string) => [
      { id: `med-${term}`, trade_name: term, trade_name_ar: null },
    ]);
    api = fakeApi({ searchCatalog });
    render();
    press({ key: 'k', ctrlKey: true });
    type('a');
    type('as');
    type('asp');
    // Immediately after typing, and 100ms later, NO request: the plan's
    // debounce is what stops a request per keystroke.
    expect(searchCatalog).not.toHaveBeenCalled();
    await wait(100);
    expect(searchCatalog).not.toHaveBeenCalled();
    await wait(PALETTE_DEBOUNCE_MS + 60);
    expect(searchCatalog).toHaveBeenCalledTimes(1);
    expect(searchCatalog).toHaveBeenCalledWith('asp');
    expect(container.querySelector('[data-palette-result="catalog:med-asp"]')).not.toBeNull();
  });

  it('palette.slow-answer-cannot-overwrite-a-newer-one: results never come back reversed', async () => {
    // The first term answers late; the second answers at once. Without the
    // ticket the late answer would land last and show the wrong results.
    const searchCatalog = vi.fn(async (term: string) => {
      if (term === 'slow') {
        // Answers well after the next term's answer would land.
        await new Promise((resolve) => setTimeout(resolve, PALETTE_DEBOUNCE_MS * 2 + 150));
        return [{ id: 'stale', trade_name: 'stale', trade_name_ar: null }];
      }
      return [{ id: 'fresh', trade_name: 'fresh', trade_name_ar: null }];
    });
    api = fakeApi({ searchCatalog });
    render();
    press({ key: 'k', ctrlKey: true });
    type('slow');
    await wait(PALETTE_DEBOUNCE_MS + 20);
    type('fresh');
    await wait(PALETTE_DEBOUNCE_MS * 4);
    expect(container.querySelector('[data-palette-result="catalog:stale"]')).toBeNull();
    expect(container.querySelector('[data-palette-result="catalog:fresh"]')).not.toBeNull();
  });

  it('palette.partial-failure: one source down, the others still show and it is named', async () => {
    api = fakeApi({
      searchCatalog: vi.fn(async () => {
        throw new Error('down');
      }),
    });
    render();
    press({ key: 'k', ctrlKey: true });
    type('pan');
    await wait(PALETTE_DEBOUNCE_MS + 60);
    expect(container.querySelector('[data-palette-result="pos:med-1"]')).not.toBeNull();
    const failed = container.querySelector('[data-palette-failed]');
    expect(failed?.textContent).toContain(t('palette.kind.catalog'));
  });

  it('palette.empty-state: text with no results offers the nearest action', async () => {
    api = fakeApi({
      searchPos: vi.fn(async () => []),
      searchCatalog: vi.fn(async () => []),
      searchCustomers: vi.fn(async () => []),
    });
    render();
    press({ key: 'k', ctrlKey: true });
    type('zzzz');
    await wait(PALETTE_DEBOUNCE_MS + 60);
    expect(container.querySelector('[data-palette-empty]')?.textContent).toContain(
      t('palette.empty'),
    );
    act(() => container.querySelector<HTMLButtonElement>('[data-palette-empty-action]')?.click());
    expect(push).toHaveBeenCalledWith('/catalog');
  });

  it('palette.arrows-and-enter: Enter opens the highlighted result', async () => {
    render();
    press({ key: 'k', ctrlKey: true });
    type('pan');
    await wait(PALETTE_DEBOUNCE_MS + 60);
    const input = container.querySelector<HTMLInputElement>('[data-palette-input]');
    // The first result is highlighted as soon as results land, so Enter alone
    // opens it; ArrowDown moves to the second (the catalog row).
    act(() => {
      input?.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    });
    act(() => {
      input?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    });
    expect(push).toHaveBeenCalledWith('/catalog');
    expect(container.querySelector('[data-command-palette]')).toBeNull();

    // And Enter on the untouched first row opens the POS result.
    press({ key: 'k', ctrlKey: true });
    type('pan');
    await wait(PALETTE_DEBOUNCE_MS + 60);
    act(() => {
      container
        .querySelector<HTMLInputElement>('[data-palette-input]')
        ?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    });
    expect(push).toHaveBeenLastCalledWith('/pos');
    expect(container.querySelector('[data-command-palette]')).toBeNull();
  });

  it('palette.not-on-the-sale-screen: Ctrl+K belongs to the sale there', () => {
    render('/pos');
    press({ key: 'k', ctrlKey: true });
    expect(container.querySelector('[data-command-palette]')).toBeNull();
  });

  it('palette.announces-itself-as-a-dialog-and-a-list: the shape a listener meets', async () => {
    render();
    press({ key: 'k', ctrlKey: true });
    const dialog = container.querySelector('[data-command-palette]');
    expect(dialog?.getAttribute('role')).toBe('dialog');
    expect(dialog?.getAttribute('aria-modal')).toBe('true');
    expect(dialog?.getAttribute('aria-label')).toBe(t('palette.label'));

    type('pan');
    await wait(PALETTE_DEBOUNCE_MS + 60);
    const list = container.querySelector('[role="listbox"]');
    expect(list).not.toBeNull();
    const options = [...container.querySelectorAll('[role="option"]')];
    expect(options.length).toBeGreaterThan(0);
    // Exactly one option is selected, and the input points at it.
    const selected = options.filter((option) => option.getAttribute('aria-selected') === 'true');
    expect(selected).toHaveLength(1);
    const input = container.querySelector<HTMLInputElement>('[data-palette-input]');
    expect(input?.getAttribute('aria-activedescendant')).toBe(selected[0]?.getAttribute('id'));
    expect(input?.getAttribute('aria-controls')).toBe(list?.getAttribute('id'));

    // Arrow moves the highlight, and the input's pointer follows it.
    act(() => {
      input?.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    });
    const after = [...container.querySelectorAll('[role="option"]')].filter(
      (option) => option.getAttribute('aria-selected') === 'true',
    );
    expect(after).toHaveLength(1);
    expect(after[0]?.getAttribute('id')).not.toBe(selected[0]?.getAttribute('id'));
    expect(input?.getAttribute('aria-activedescendant')).toBe(after[0]?.getAttribute('id'));
  });

  it('palette.more-route-opens-the-screen: a capped kind is not a dead end', async () => {
    api = fakeApi({
      searchCatalog: vi.fn(async () =>
        Array.from({ length: 8 }, (_, i) => ({
          id: `med-${i}`,
          trade_name: `Med ${i}`,
          trade_name_ar: null,
        })),
      ),
    });
    render();
    press({ key: 'k', ctrlKey: true });
    type('med');
    await wait(PALETTE_DEBOUNCE_MS + 60);
    const more = container.querySelector<HTMLButtonElement>('[data-palette-more="catalog"]');
    expect(more).not.toBeNull();
    act(() => more?.click());
    expect(push).toHaveBeenCalledWith('/catalog');
    expect(container.querySelector('[data-command-palette]')).toBeNull();
  });
});
