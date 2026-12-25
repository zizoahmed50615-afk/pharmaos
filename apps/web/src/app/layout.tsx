import type { Metadata } from 'next';
import { cookies } from 'next/headers';

// Self-hosted fonts (offline-first — no Google Fonts dependency at build OR
// runtime, per CLAUDE.md). Cairo = Arabic UI (ships the Arabic subset),
// Cairo is GONE, not switched: @fontsource-variable/cairo@5.2.7 ships Arabic faces whose cmap maps
// an isolated waw to a Latin `g` and drops an initial beh, and both subsets in the package do it.
// See docs/design-rounds/font-defect.md. --font-arabic is a named system stack now.

import { ACCENT_COOKIE, parseAccent } from '@/lib/accent-sets';
import { themeModeFromCookieHeader, resolveTheme, type ThemeMode } from '@/lib/theme';

import { Providers } from './providers';
import './globals.css';

async function requestLocale(): Promise<'ar' | 'en'> {
  return (await cookies()).get('pharmaos_locale')?.value === 'en' ? 'en' : 'ar';
}

/**
 * The theme the very first HTML is painted with (plan item 12).
 *
 * Read from the cookie on the server, so a reload never flashes the wrong theme:
 * the attribute is on <html> before any JavaScript runs. A device that has never
 * chosen gets "system", and the store keeps it in step afterwards.
 */
async function requestThemeMode(): Promise<ThemeMode> {
  const jar = await cookies();
  const header = jar
    .getAll()
    .map((cookie) => `${cookie.name}=${cookie.value}`)
    .join('; ');
  return themeModeFromCookieHeader(header);
}

/**
 * The accent the very first HTML is painted with, read from the same cookie jar.
 *
 * An unknown value resolves to the default here as well as in the client: the attribute must never be
 * something no stylesheet block answers, because that would silently paint the product's own colour
 * while the settings screen claimed a different one.
 */
async function requestAccent(): Promise<string> {
  const jar = await cookies();
  const header = jar
    .getAll()
    .map((cookie) => `${cookie.name}=${cookie.value}`)
    .join('; ');
  const match = new RegExp(`(?:^|;\\s*)${ACCENT_COOKIE}=([a-z]+)`).exec(header);
  return parseAccent(match?.[1] ?? null);
}

export async function generateMetadata(): Promise<Metadata> {
  const locale = await requestLocale();
  return locale === 'en'
    ? {
        title: 'PharmaOS — Pharmacy Management System',
        description: 'Offline-first pharmacy management with cloud sync',
        icons: {
          icon: '/brand/pharmaos-icon.svg',
          shortcut: '/brand/pharmaos-icon.svg',
          apple: '/brand/pharmaos-icon.svg',
        },
      }
    : {
        title: 'PharmaOS — نظام إدارة الصيدلية',
        description: 'نظام إدارة صيدلية يعمل offline مع مزامنة سحابية',
        icons: {
          icon: '/brand/pharmaos-icon.svg',
          shortcut: '/brand/pharmaos-icon.svg',
          apple: '/brand/pharmaos-icon.svg',
        },
      };
}

/**
 * Root layout — FULL RTL (CLAUDE.md UX rules: no mixed RTL/LTR in a page).
 * Default locale is Arabic; the i18n config also supports 'en'.
 */
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const locale = await requestLocale();
  const themeMode = await requestThemeMode();
  // The server cannot know the system preference, so a device on "system" is
  // painted light here and corrected by the store on the client. That is the one
  // case this cannot settle without JavaScript; the cookie cases cannot flash.
  const theme = resolveTheme(themeMode, false);
  // THE ACCENT IS READ HERE FOR THE SAME REASON THE THEME IS: the cookie is on the request, so the
  // first HTML carries the right `data-accent` and a reload does not flash the default colour. An
  // unknown or missing value resolves to the default, never to an attribute nothing styles.
  const accent = await requestAccent();
  return (
    <html
      lang={locale}
      dir={locale === 'ar' ? 'rtl' : 'ltr'}
      data-theme={theme}
      data-accent={accent}
    >
      <body className="min-h-screen bg-surface antialiased">
        <Providers initialLocale={locale} initialThemeMode={themeMode}>
          {children}
        </Providers>
      </body>
    </html>
  );
}
