// @vitest-environment jsdom
/**
 * The two privacy screens, in a real DOM (plan 4.1).
 *
 * The three claims, and each one is a way the screen could be wrong while looking finished:
 *
 *  1. NOTHING IS OFFERED BEFORE A PERSON IS CHOSEN. Both screens are about one person and the API is
 *     addressed by `subject_id`, so the first state is an empty state with a sentence, not a form
 *     whose fields would post to nowhere.
 *  2. THE PREVIEW IS READ BEFORE THE BUTTON, and it is what the button is drawn from: the fields that
 *     will be cleared, the records that stay with their end date, and the marker sentence for the
 *     allergy warning. A screen that only told the pharmacist afterwards would have made them
 *     promise something they could not keep.
 *  3. THE EXPORT IS A LINK TO THE API'S DOCUMENT, not a button that fetches and re-packs a person's
 *     whole record in the browser.
 */
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const person = {
  id: 'c-1',
  name: 'هدى شعبان',
  phone: '01000000001',
  loyalty_points: 0,
  is_active: true,
  has_national_id: false,
  has_insurance_number: false,
};

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api');
  return {
    ...actual,
    listCustomers: vi.fn(async () => [person]),
    listSubjectConsents: vi.fn(async () => []),
    listPrivacyNotices: vi.fn(async () => [
      {
        code: 'pharmacy_privacy_notice',
        version: 1,
        summary: '',
        body_ar: '',
        body_en: '',
        effective_from: '2026-12-20',
      },
    ]),
    getRetentionStatus: vi.fn(async () => ({ rules: [], as_of: '2026-12-30' })),
    getErasurePreview: vi.fn(async () => ({
      subject_token: 'abc',
      already_erased: false,
      anonymised_at: null,
      will_scrub: [
        { field: 'full_name', present: true },
        { field: 'phone', present: true },
      ],
      will_keep: [
        {
          code: 'dispensing_record',
          data_class: 'فواتير ومرتجعات',
          retention_days: 1826,
          basis: 'tax_law_record_keeping',
          legal_question: null,
          rows: 3,
          retention_until: '2031-12-30',
        },
      ],
      accounts_closed: 1,
      clinical_flags: {
        kept_as_warning: 1,
        detail_cleared: 1,
        marker: { allergy: 'حساسية مسجَّلة — هوية مسحوبة' },
      },
      legal_basis: 'tax_law_record_keeping',
      legal_question: null,
      retention_until: '2031-12-30',
      as_of: '2026-12-30',
    })),
    getErasureHistory: vi.fn(async () => ({ requests: [], events: [] })),
    eraseSubject: vi.fn(async () => ({})),
  };
});

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: unknown) => unknown) =>
    selector({ user: { full_name: 'مصطفى', role: 'pharmacist' }, hasPermission: () => true }),
}));

vi.mock('@/lib/toast-store', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const Privacy = (await import('@/app/(app)/privacy/page')).default;

let container: HTMLDivElement;
let root: Root;

async function settle(): Promise<void> {
  for (let turn = 0; turn < 20; turn += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 25));
    });
  }
}

async function renderPage(): Promise<void> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <Privacy />
      </QueryClientProvider>,
    );
  });
  await settle();
}

function typeInto(input: HTMLInputElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    'value',
  )?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

beforeEach(() => {
  setI18nLocale('ar');
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('the privacy screens', () => {
  it('privacy.no-person-no-form: the page asks for a person before it shows either screen', async () => {
    await renderPage();
    expect(container.textContent).toContain(t('privacy.pick_first_title'));
    // Neither screen's action is on the page yet.
    expect(container.textContent).not.toContain(t('privacy.erase_button'));
    expect(container.textContent).not.toContain(t('privacy.export_csv'));
  });

  it('privacy.preview-before-the-button: the erasure screen says what survives, and the export is a link to the document', async () => {
    await renderPage();

    const search = container.querySelector('input');
    expect(search).not.toBeNull();
    await act(async () => {
      typeInto(search as HTMLInputElement, 'هدى');
    });
    await settle();

    const choose = Array.from(container.querySelectorAll('button')).find(
      (button) => button.textContent === t('privacy.choose'),
    );
    expect(choose, 'the search result had no way to be chosen').toBeDefined();
    await act(async () => {
      choose?.click();
    });
    await settle();

    // The access screen's export is an anchor to the API's document.
    const csvLink = Array.from(container.querySelectorAll('a')).find((a) =>
      a.textContent?.includes(t('privacy.export_csv')),
    );
    expect(csvLink?.getAttribute('href')).toContain('/api/v1/subjects/c-1/access-export');

    // Switch to the erasure screen.
    const erasureTab = Array.from(container.querySelectorAll('button')).find(
      (button) => button.textContent === t('privacy.tab_erasure'),
    );
    await act(async () => {
      erasureTab?.click();
    });
    await settle();

    // The preview: what will be cleared, what stays until when, and the marker sentence.
    expect(container.textContent).toContain(t('privacy.will_scrub'));
    expect(container.textContent).toContain(t('privacy.field.full_name'));
    expect(container.textContent).toContain(t('privacy.will_keep'));
    expect(container.textContent).toContain('2031-12-30'.slice(0, 4));
    expect(container.textContent).toContain('حساسية مسجَّلة — هوية مسحوبة');

    // And the button exists only because the preview said the erasure is possible.
    expect(container.textContent).toContain(t('privacy.erase_button'));
  });
});
