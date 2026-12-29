// @vitest-environment jsdom
/** The item step previews the file before it commits it.
 *
 * The wizard used to POST a workbook-import job and poll it. That route is retired: the pharmacy's
 * path is `POST /catalog/import`, which is synchronous and answers a dry run with what the file
 * would do. The two things this test holds in place are the ones a re-point can quietly lose:
 *
 *   1. THE COMMIT IS A SECOND, DELIBERATE CALL. Choosing a file previews it (dry_run=true) and
 *      writes nothing; only the button calls again with dry_run=false. A screen that applied on
 *      file selection would pass a test that only checked "the import happened".
 *   2. THE REJECTIONS CARRY THEIR SPREADSHEET ROW NUMBERS. That number is the only thing that
 *      tells a pharmacist which line of their own file was wrong.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const { importCatalog } = vi.hoisted(() => ({ importCatalog: vi.fn() }));

const rejectedRow = { row: 7, trade_name: 'أموكسيسيلين', reason: 'expiry_date غير مقروء' };

const previewReport = {
  branch_id: 'branch-1',
  outcome: 'preview' as const,
  dry_run: true,
  total: 3,
  to_create: 2,
  to_update: 0,
  batches: 2,
  quantity_total: '40',
  requires_prescription_defaulted: 1,
  rejected: [rejectedRow],
};

const appliedReport = {
  branch_id: 'branch-1',
  outcome: 'applied' as const,
  dry_run: false,
  total: 3,
  created: 2,
  updated: 0,
  batches: 2,
  batches_skipped: 1,
  quantity_total: '40',
  requires_prescription_defaulted: 1,
  rejected: [rejectedRow],
};

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    importCatalog,
    listBranches: vi.fn(async () => [{ id: 'branch-1', name: 'الفرع الرئيسي' }]),
    getSetupReadiness: vi.fn(async () => ({
      overall: 'not_ready',
      ready: false,
      setup_complete: false,
      schema_version: '119',
      checks: [],
      open_blocking: [],
      warnings: [],
      next_action: 'import_catalog',
    })),
    getPrinterState: vi.fn(async () => ({ target: { configured: false }, test: null })),
    getCurrentTill: vi.fn(async () => ({ till: null, client_address: null })),
    discoverPrinters: vi.fn(async () => []),
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({ user: { full_name: 'مصطفى', role: 'super_admin' }, hasPermission: () => true }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const Setup = (await import('@/app/(app)/setup/page')).default;

let container: HTMLDivElement;
let root: Root;

function buttons(): HTMLButtonElement[] {
  return [...container.querySelectorAll('button')];
}

function buttonWith(text: string): HTMLButtonElement | undefined {
  return buttons().find((b) => (b.textContent ?? '').includes(text));
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function chooseFile(name = 'أصناف.xlsx') {
  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  expect(input, 'the step has no file input').not.toBeNull();
  const file = new File(['x'], name, { type: 'application/octet-stream' });
  Object.defineProperty(input, 'files', { value: [file], configurable: true });
  await act(async () => {
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await settle();
  return file;
}

beforeEach(async () => {
  setI18nLocale('ar');
  importCatalog.mockReset();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Setup />
      </QueryClientProvider>,
    );
  });
  await settle();
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('setup: the item file is previewed before it is imported', () => {
  it('setup.choosing-a-file-previews-it-and-writes-nothing', async () => {
    importCatalog.mockResolvedValueOnce(previewReport);
    const file = await chooseFile();

    // Exactly one call, and it is the dry run against the branch the screen named.
    expect(importCatalog).toHaveBeenCalledTimes(1);
    const first = importCatalog.mock.calls[0]!;
    expect(first[0]).toBe(file);
    expect(first[1]).toBe('branch-1');
    expect(first[2]).toBe(true);

    const text = container.textContent ?? '';
    // The rejection, with the row number the pharmacist needs to find it in their own file.
    expect(text).toContain('صف 7');
    expect(text).toContain('expiry_date غير مقروء');
    // And the count of rows whose values the importer supplied rather than read.
    expect(text).toContain('1');
    // Nothing has been committed: the apply button is offered, the summary is not.
    expect(buttonWith('استورد الملف')).toBeDefined();
    expect(text).not.toContain('تم الاستيراد:');
  });

  it('setup.the-apply-button-is-the-second-call-and-the-summary-replaces-the-preview', async () => {
    importCatalog.mockResolvedValueOnce(previewReport).mockResolvedValueOnce(appliedReport);
    const file = await chooseFile();

    const apply = buttonWith('استورد الملف');
    expect(apply, 'no apply button after a preview').toBeDefined();
    await act(async () => {
      apply?.click();
    });
    await settle();

    // The commit is a separate call with dry_run=false, on the same file and branch.
    expect(importCatalog).toHaveBeenCalledTimes(2);
    const second = importCatalog.mock.calls[1]!;
    expect(second[0]).toBe(file);
    expect(second[1]).toBe('branch-1');
    expect(second[2]).toBe(false);

    const text = container.textContent ?? '';
    expect(text).toContain('تم الاستيراد:');
    // The preview's offer is gone once the file has been imported.
    expect(buttonWith('استورد الملف')).toBeUndefined();
  });

  it('setup.a-preview-with-nothing-to-do-cannot-be-applied', async () => {
    importCatalog.mockResolvedValueOnce({
      ...previewReport,
      total: 0,
      to_create: 0,
      to_update: 0,
      batches: 0,
      rejected: [],
    });
    await chooseFile();

    const apply = buttonWith('استورد الملف');
    expect(apply, 'no apply button on an empty preview').toBeDefined();
    // A file that would change nothing is not a file to commit; the button is there so the reader
    // knows what the next step would be, and disabled so they cannot take it.
    expect(apply?.disabled).toBe(true);
    expect(importCatalog).toHaveBeenCalledTimes(1);
  });
});
