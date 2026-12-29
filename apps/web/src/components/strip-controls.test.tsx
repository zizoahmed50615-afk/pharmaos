// @vitest-environment jsdom
/**
 * The strip's two controls: refresh says it is working, and text size cycles back to 100%.
 *
 * The cycle is the point of this file. There is no reset control, so the same button has to return
 * the pharmacist to the size they started at: 100 -> 112.5 -> 125 -> 100. A step that stopped at
 * 125 would strand anyone who pressed it twice looking for a way back.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// THE ACT ENVIRONMENT IS NOT OPTIONAL, AND ITS ABSENCE IS A WARNING ON EVERY STATE UPDATE. React 19 prints
// "The current testing environment is not configured to support act(...)" for each update made outside it,
// which buries the one warning that matters in a wall of the one that does not. Set per file, because vitest
// gives each file its own module registry.
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

import { StripControls } from '@/components/strip-controls';
import { setI18nLocale } from '@/lib/i18n';

let container: HTMLDivElement;
let root: Root;
let client: QueryClient;

beforeEach(() => {
  setI18nLocale('ar');
  window.localStorage.clear();
  document.documentElement.style.fontSize = '';
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  document.documentElement.style.fontSize = '';
});

const render = () =>
  act(() => {
    root.render(
      <QueryClientProvider client={client}>
        <StripControls />
      </QueryClientProvider>,
    );
  });

const zoom = () => container.querySelector('[data-strip-zoom]') as HTMLButtonElement;
const press = async (el: HTMLButtonElement) => {
  await act(async () => {
    el.dispatchEvent(new MouseEvent('click', { bubbles: true }));
  });
};

describe('StripControls', () => {
  it('steps 100 -> 112.5 -> 125 -> 100 on the same button', async () => {
    render();
    await press(zoom());
    expect(document.documentElement.style.fontSize).toBe('18px');
    expect(zoom().getAttribute('aria-label')).toContain('113%');
    await press(zoom());
    expect(document.documentElement.style.fontSize).toBe('20px');
    expect(zoom().getAttribute('aria-label')).toContain('125%');
    await press(zoom());
    expect(document.documentElement.style.fontSize).toBe('16px');
    expect(zoom().getAttribute('aria-label')).toContain('100%');
  });

  it('persists the chosen step and restores it on the next mount', async () => {
    render();
    await press(zoom());
    expect(window.localStorage.getItem('pharmaos_text_zoom')).toBe('1');
    act(() => root.unmount());
    root = createRoot(container);
    render();
    expect(document.documentElement.style.fontSize).toBe('18px');
  });

  it('revalidates the mounted queries and settles back to not-busy', async () => {
    render();
    const spy = vi.spyOn(client, 'invalidateQueries');
    const refresh = container.querySelector('[data-strip-refresh]') as HTMLButtonElement;
    await press(refresh);
    expect(spy).toHaveBeenCalled();
    expect(refresh.getAttribute('aria-busy')).toBe('false');
  });
});
