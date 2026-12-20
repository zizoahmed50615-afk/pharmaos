/**
 * Headless render of /settings/branches with a mocked API.
 *
 * Not a substitute for a screenshot of the real app: this proves the DOM the
 * screen produces (Arabic dictionary active, Latin data isolated inside RTL,
 * focus order, visible focus ring), not how it paints. It exists because the
 * screen's acceptance criteria are structural — the browser can only confirm
 * them after the fact, and a regression here is silent.
 *
 * The query cache is hydrated before rendering, so `useQuery` returns the
 * mocked rows synchronously and the markup is the loaded state, not a spinner.
 */

import { writeFileSync } from 'node:fs';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

import type { BranchInfo } from '@/lib/api';

const mocks = vi.hoisted(() => ({
  selectBranch: vi.fn(),
  canEdit: true,
}));

vi.mock('@/lib/api', () => ({
  listBranches: vi.fn(async () => []),
  createBranch: vi.fn(async () => {
    throw new Error('not used');
  }),
}));

vi.mock('@/lib/auth-store', () => ({
  useAuth: (selector: (state: { hasPermission: (p: string) => boolean }) => unknown) =>
    selector({
      hasPermission: (permission: string) => mocks.canEdit && permission === 'settings.edit',
    }),
}));

vi.mock('@/lib/toast-store', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

vi.mock('@/lib/use-selected-branch', () => ({
  useSelectedBranch: () => ({ branchId: 'b1', selectBranch: mocks.selectBranch }),
}));

const BranchesPage = (await import('@/app/(app)/settings/branches/page')).default;

const BRANCHES: BranchInfo[] = [
  {
    id: 'b1',
    name: 'العاشر من رمضان',
    country_code: 'EG',
    currency_code: 'EGP',
    is_active: true,
  },
  {
    id: 'b2',
    name: 'الزقازيق',
    country_code: 'EG',
    currency_code: 'EGP',
    is_active: false,
  },
];

function render(branches: BranchInfo[] = BRANCHES): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(['branches'], branches);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <BranchesPage />
    </QueryClientProvider>,
  );
}

interface Focusable {
  tag: string;
  attrs: string;
  text: string;
  disabled: boolean;
}

/** Focusable elements in DOM order — the browser's tab order. */
function focusables(markup: string): Focusable[] {
  const out: Focusable[] = [];
  const pattern = /<(button|input|select|textarea|a)\b([^>]*)>/g;
  for (const match of markup.matchAll(pattern)) {
    const tag = match[1] ?? '';
    const attrs = match[2] ?? '';
    if (tag === 'a' && !/\bhref=/.test(attrs)) continue;
    const rest = markup.slice((match.index ?? 0) + match[0].length);
    const text = /^[^<]*/.exec(rest)?.[0]?.trim() ?? '';
    out.push({ tag, attrs, text, disabled: /\bdisabled(=|\s|$)/.test(attrs) });
  }
  return out;
}

// Optional artifact for the manual visual check (a Chrome screenshot of the
// markup with the app's compiled CSS): PHARMAOS_RENDER_OUT=<path> vitest run.
afterAll(() => {
  const out = process.env.PHARMAOS_RENDER_OUT;
  if (!out) return;
  // The last test flips the permission off; the artifact is the editable
  // screen a pharmacist with settings.edit sees.
  setI18nLocale('ar');
  mocks.canEdit = true;
  writeFileSync(out, render());
});

describe('branches screen, rendered headless', () => {
  beforeEach(() => {
    setI18nLocale('ar');
    mocks.canEdit = true;
  });

  it('renders the Arabic dictionary, with no raw i18n keys left in the DOM', () => {
    const markup = render();

    expect(markup).toContain(t('branches.title'));
    expect(markup).toContain(t('branches.list_title'));
    expect(markup).toContain(t('branches.current'));
    expect(markup).toContain(t('branches.work_here'));
    expect(markup).not.toMatch(/branches\.[a-z_]+/);
  });

  it('keeps every Latin data island out of the RTL flow', () => {
    const markup = render();

    // One isolated island per row: the currency and country codes.
    const islands = markup.match(/<[^>]*\bdir="ltr"[^>]*>EGP · EG</g) ?? [];
    expect(islands).toHaveLength(BRANCHES.length);

    // Nothing else on the screen may carry Latin text outside an island.
    const latinOutside = [...markup.matchAll(/>([^<]*[A-Za-z][^<]*)</g)]
      .map((m) => m[1] ?? '')
      .filter((text) => !/^EGP · EG$/.test(text.trim()));
    expect(latinOutside.join('|')).not.toMatch(/[A-Za-z]{2,}/);
  });

  it('marks the branch this device works in, and offers a switch only for the others', () => {
    const markup = render();

    const current = markup.split(t('branches.current')).length - 1;
    const switchable = markup.split(t('branches.work_here')).length - 1;
    expect(current).toBe(1);
    expect(switchable).toBe(BRANCHES.length - 1);

    // An inactive branch says so; the active one does not.
    const inactive = markup.split(t('branches.inactive')).length - 1;
    expect(inactive).toBe(1);
  });

  it('reaches the switch and the create form in one keyboard pass, with a visible ring', () => {
    const items = focusables(render());
    const enabled = items.filter((item) => !item.disabled);

    expect(enabled.map((item) => item.text)).toEqual([t('branches.work_here'), '']);

    const [switchButton, nameInput] = enabled;
    expect(switchButton?.attrs).toContain('type="button"');
    expect(nameInput?.attrs).toContain('id="branch-name"');

    // Every focusable target paints a focus ring — keyboard use is visible.
    //
    // The property is a ring on focus, not one spelling of it: a button wants `:focus-visible`, because a
    // tapped button need not ring, while a text field wants `:focus`, because the browser's heuristic is the
    // thing a dialog's own .focus() cannot be trusted to satisfy. Asserting the literal `focus-visible:ring-2`
    // made this test a snapshot of one primitive's class list and failed the moment the field's ring moved.
    for (const item of items) {
      expect(item.attrs).toMatch(/focus(-visible)?:(?:outline-2|ring-2)/);
    }
  });

  it('keeps the submit button out of the tab order until there is a name to submit', () => {
    const submit = focusables(render()).find((item) => item.text === t('branches.create'));

    expect(submit).toBeDefined();
    expect(submit?.disabled).toBe(true);
  });

  it('shows the empty state instead of an empty list', () => {
    const markup = render([]);

    expect(markup).toContain(t('branches.empty'));
    expect(markup).not.toContain(t('branches.work_here'));
  });

  it('hides the create form from a user without settings.edit', () => {
    mocks.canEdit = false;
    const markup = render();

    expect(markup).toContain(t('branches.list_title'));
    expect(markup).not.toContain(t('branches.create_title'));
    expect(markup).not.toContain('id="branch-name"');
  });
});
