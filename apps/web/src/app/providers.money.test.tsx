// @vitest-environment jsdom
/**
 * The app root registers the money formatter the primitives require.
 *
 * THE DEFECT THIS EXISTS FOR: `Stat` throws when a `money` prop arrives with no formatter
 * registered, and apps/web/src/app/providers.tsx never called `setMoneyFormatter` - so the
 * cashier route, which passes `money` at twenty-five sites, threw on render. Nothing caught it:
 * there was no cashier test, every harness frame of that screen showed a branch-error state that
 * never reaches a figure, and packages/ui/src/stat.money-guard.test.tsx asserted the throw and
 * then registered a formatter of its own, so its own header sentence - "src/app/providers.tsx
 * registers the app's formatter once" - was never checked.
 *
 * TWO ASSERTIONS, and the second is the one that keeps the first from drifting: the app root
 * renders a money figure through its own registration, and the file that registers it still
 * contains the call. A test that registers its own formatter proves the primitive works; it does
 * not prove the app registered anything.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { Stat } from '@pharmaos/ui';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { Providers } from './providers';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

describe('the app root and the money formatter', () => {
  it('renders a money figure through the registration the app makes', () => {
    act(() => {
      root.render(
        <Providers initialLocale="ar">
          <Stat label="الإجمالي" money={{ amount: '1234.50', currency: 'EGP' }} />
        </Providers>,
      );
    });
    // formatMoney's Egyptian pound rendering, through the app's own registration. If the
    // registration is removed this throws rather than rendering a bare number, which is the
    // contract the primitive documents.
    expect(container.textContent).toContain('1,234.50');
    expect(container.textContent).toContain('ج.م');
  });

  it('registers it in the file the primitive names', () => {
    const source = readFileSync(join(__dirname, 'providers.tsx'), 'utf8');
    expect(source).toContain('setMoneyFormatter(formatMoney)');
    expect(source).toContain("from '@pharmaos/ui'");
  });
});
