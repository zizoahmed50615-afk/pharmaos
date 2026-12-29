'use client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Fragment, useEffect, useRef, useState } from 'react';

import { setMoneyFormatter } from '@pharmaos/ui';

import { formatMoney } from '@/lib/format';
import { setI18nLocale } from '@/lib/i18n';
import { useLocaleStore } from '@/lib/locale-store';
import type { ThemeMode } from '@/lib/theme';
import { useTheme } from '@/lib/theme-store';

export function Providers({
  initialLocale,
  initialThemeMode = 'system',
  children,
}: {
  initialLocale: 'ar' | 'en';
  /** The mode the server already painted from the cookie (plan item 12). */
  initialThemeMode?: ThemeMode;
  children: React.ReactNode;
}) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { retry: 1, refetchOnWindowFocus: false },
        },
      }),
  );

  // Re-sync the i18n module + store with the SERVER-resolved locale ONCE per
  // mount (server and client must agree — prevents hydration mismatch).
  // After that first sync the STORE is the source of truth: re-applying
  // initialLocale on every render would fight the user's client-side switch.
  const initializedRef = useRef(false);
  if (!initializedRef.current) {
    initializedRef.current = true;
    const storeLocale = useLocaleStore.getState().locale;
    if (storeLocale !== initialLocale) {
      useLocaleStore.setState({ locale: initialLocale });
    }
    setI18nLocale(initialLocale);
    // THE FORMATTER THE PRIMITIVES REQUIRE, REGISTERED ONCE, HERE. `Stat` throws when a `money`
    // prop arrives with no formatter, and the cashier screen passes `money` at twenty-five sites -
    // so without this line that route threw on render while every gate stayed green, because no
    // test rendered it and every frame of it showed a branch-error state that never reaches a
    // figure. packages/ui/src/stat.money-guard.test.tsx names this file as the place the
    // registration lives; this is the line that makes that sentence true.
    setMoneyFormatter(formatMoney);
  }

  // The theme: adopt the server's value once, then follow the system while the
  // mode is "system" - the plan asks for the default to change with the system
  // without a reload, and for a manual choice to outrank it.
  useEffect(() => {
    useTheme.getState().init(initialThemeMode);
    if (typeof window.matchMedia !== 'function') return;
    const query = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = (event: MediaQueryListEvent) =>
      useTheme.getState().onSystemChange(event.matches);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, [initialThemeMode]);

  // key={locale} remounts the whole client tree on language switch — every
  // t() call re-evaluates without touching its call site. Local state (open
  // forms, the POS cart) is lost by design; the [ع|EN] toggle confirms first.
  const locale = useLocaleStore((s) => s.locale);
  return (
    <QueryClientProvider client={queryClient}>
      <Fragment key={locale}>{children}</Fragment>
    </QueryClientProvider>
  );
}
