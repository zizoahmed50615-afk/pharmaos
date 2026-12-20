// @vitest-environment jsdom
/** An interrupted import has to survive a page reload.
 *
 * The job runs on the device, and the tab that started it is not always the tab
 * that comes back. Before this, the interrupted banner and its resume button
 * were rendered from state set only by an upload in this same tab, so a
 * pharmacist who reloaded saw a screen with nothing wrong on it while an import
 * sat half-applied on their machine.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const interruptedJob = {
  id: 'job-1',
  file_name: 'PharmaOS_catalog_Inventory_Import_pass5.xlsx',
  status: 'running' as const,
  stage: 'items',
  counts: { rows_read: 12000, accepted: 11980 },
  batch_code: null,
  error_code: null,
  started_at: '2026-12-16T08:00:00Z',
  finished_at: null,
  created_at: '2026-12-16T08:00:00Z',
  retryable: false,
  interrupted: true,
  recoverable: true,
};

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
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
    listWorkbookImports: vi.fn(async () => [interruptedJob]),
    getWorkbookImport: vi.fn(async () => interruptedJob),
    startWorkbookImport: vi.fn(),
    retryWorkbookImport: vi.fn(),
    recoverWorkbookImport: vi.fn(async () => interruptedJob),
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

beforeEach(async () => {
  setI18nLocale('ar');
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
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('setup: an import that was interrupted in an earlier tab', () => {
  it('setup.the-interrupted-banner-is-there-after-a-reload', () => {
    const text = container.textContent ?? '';
    expect(text).toContain('استيراد');
    // The banner text and the resume action, both keyed off the interrupted job
    // the screen fetched rather than a job it started.
    const banner = [...container.querySelectorAll('p')].find((p) =>
      (p.textContent ?? '').includes('توقّف الاستيراد'),
    );
    expect(banner, `no interrupted banner; saw: ${text.slice(0, 400)}`).toBeDefined();
    const resume = [...container.querySelectorAll('button')].find((b) =>
      (b.textContent ?? '').includes('استئناف الاستيراد'),
    );
    expect(resume).toBeDefined();

    // The sentence points at the resume button, so that is the filled one and
    // choosing a file again is the outlined alternative. Asserted on the
    // rendered class, because the hierarchy is a visual fact and a test that
    // only found the button would pass with the two swapped.
    expect(resume?.className).toContain('bg-primary-600');
    const picker = [...container.querySelectorAll('button')].find((b) =>
      (b.textContent ?? '').includes('اختر ملف الأصناف'),
    );
    expect(picker?.className).toContain('border-border');
    expect(picker?.className).not.toContain('bg-primary-600');
  });

  it('setup.the-step-list-has-no-separator-glyph', () => {
    // Five dashes for five steps meant one labelled nothing, and it stranded at
    // the end of a wrapped line at 390. The numbers carry the order now.
    const steps = container.querySelector('ol');
    // The list is identified by its own content, not by being the first <ol> on
    // the page: a test that inspects the wrong list would pass on a page that
    // still had the dash.
    expect(steps?.textContent ?? '').toContain('ملف الأصناف');
    expect(steps?.textContent ?? '').toContain('الفحص الأخير');
    expect(steps?.textContent ?? '').not.toContain('—');
  });
});
