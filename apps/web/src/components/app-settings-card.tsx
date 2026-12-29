'use client';

/**
 * Your settings: the theme, the text size, the language - and the tab mode, which is still the
 * device's.
 *
 * WHAT CHANGED AND WHY. These three used to be device-local, and the card said so on its face: "not
 * sent to the server". On a shared counter that promise is wrong for the person: the pharmacist read
 * at whatever text size the cashier left, and the language was whoever signed in last. They are now
 * per user (GET/PUT /api/v1/me/preferences), which is the other half of the settings split - the
 * pharmacy's settings are the owner's, and these are yours, on any machine you sign in to.
 *
 * THE DEVICE STILL KEEPS ITS COPY, for the first paint only. The shell reads localStorage before the
 * session exists, so the screen is drawn in the right theme and size immediately; the server value
 * then wins. That is also the migration: a user who has no row yet (`stored: false`) seeds it from
 * the device's values on first load, so nobody's text size resets on the update.
 *
 * THE TAB MODE IS NOT PART OF IT. Whether a nav click opens a new tab is about this machine and the
 * work done on it, not about the person, so it stays where it was.
 */

import { Card, CardContent, CardHeader, CardTitle } from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';

import { Checkbox } from '@/components/checkbox-field';
import { AccentPicker } from '@/components/accent-picker';
import { LocaleToggle } from '@/components/locale-toggle';
import { getMyPreferences, putMyPreferences, type MyPreferences } from '@/lib/api';
import { FONT_SIZES, useFontSize, type FontSize } from '@/lib/font-size-prefs';
import { t, type Locale } from '@/lib/i18n';
import { useLocaleStore } from '@/lib/locale-store';
import { useNavPrefs } from '@/lib/nav-prefs';
import { type ThemeMode } from '@/lib/theme';
import { useTheme } from '@/lib/theme-store';

export function AppSettingsCard() {
  const qc = useQueryClient();

  const mode = useNavPrefs((state) => state.mode);
  const setMode = useNavPrefs((state) => state.setMode);
  const hydrate = useNavPrefs((state) => state.hydrate);

  const themeMode = useTheme((state) => state.mode);
  const setThemeMode = useTheme((state) => state.setMode);

  const fontSize = useFontSize((state) => state.size);
  const setFontSize = useFontSize((state) => state.setSize);
  const hydrateFontSize = useFontSize((state) => state.hydrate);

  const locale = useLocaleStore((state) => state.locale);
  const setLocale = useLocaleStore((state) => state.setLocale);

  const prefs = useQuery({ queryKey: ['my-preferences'], queryFn: getMyPreferences });

  const save = useMutation({
    mutationFn: (
      next: Pick<MyPreferences, 'theme' | 'font_size' | 'locale'> & { accent?: string },
    ) => putMyPreferences(next),
    onSuccess: (saved) => {
      qc.setQueryData(['my-preferences'], saved);
    },
  });

  useEffect(() => {
    hydrate();
    hydrateFontSize();
  }, [hydrate, hydrateFontSize]);

  // The row exists: it is the answer, and it is applied here rather than trusted to the next paint.
  // The device's copy is only the first paint, so a value that came from the server has to reach the
  // stores too, or the screen would show the local value until the next reload.
  const seeded = useRef(false);
  useEffect(() => {
    const data = prefs.data;
    if (!data || seeded.current) return;
    seeded.current = true;
    if (data.stored) {
      if (data.theme !== themeMode) setThemeMode(data.theme as ThemeMode);
      if (data.font_size !== fontSize) setFontSize(data.font_size as FontSize);
      if (data.locale !== locale) setLocale(data.locale as Locale);
      return;
    }
    // Nobody has chosen yet: this device's values are what the person has been reading at, so they
    // become the row. Doing nothing here would reset every existing user's text size on the update.
    save.mutate({ theme: themeMode, font_size: fontSize, locale });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once per loaded answer, not per store change
  }, [prefs.data]);

  const persist = (
    next: Partial<Pick<MyPreferences, 'theme' | 'font_size' | 'locale' | 'accent'>>,
  ) => {
    save.mutate({
      theme: (next.theme ?? themeMode) as MyPreferences['theme'],
      font_size: (next.font_size ?? fontSize) as MyPreferences['font_size'],
      locale: (next.locale ?? locale) as MyPreferences['locale'],
      // Sent only when it changed: the field is optional on the wire precisely so a screen that is
      // changing the text size cannot reset an accent it never mentioned.
      ...(next.accent ? { accent: next.accent } : {}),
    });
  };

  return (
    <Card data-app-settings="">
      <CardHeader>
        <CardTitle className="text-base">{t('settings.app.title')}</CardTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <Checkbox
          label={t('settings.app.open_new_tab')}
          checked={mode === 'new-tab'}
          onChange={(value: boolean) => setMode(value ? 'new-tab' : 'same-tab')}
        />
        <p className="mt-1 text-xs text-[var(--text-muted)]">
          {t('settings.app.open_new_tab_hint')}
        </p>
        <p className="mt-1 text-xs text-[var(--text-faint)]">{t('settings.app.note')}</p>

        {/* Language: the same switcher the top bar uses, so there is one path and one confirmation.
            A second control here that skipped the warning about losing an open sale would be worse
            than no control. */}
        <div className="mt-4">
          <p className="text-sm text-[var(--text)]">{t('settings.app.locale')}</p>
          <div className="mt-1 inline-flex">
            <LocaleToggle onChanged={(next) => persist({ locale: next })} />
          </div>
        </div>

        {/* Text size. Three steps, applied to the root, remembered on the person. Named by what they
            do, not by a number: "large" is a size a pharmacist can choose without knowing 18px. */}
        <div className="mt-4">
          <p className="text-sm text-[var(--text)]">{t('settings.app.font_size')}</p>
          <div
            className="mt-1 flex flex-wrap gap-2"
            role="group"
            aria-label={t('settings.app.font_size')}
          >
            {FONT_SIZES.map((size) => (
              <button
                key={size}
                type="button"
                data-font-size={size}
                aria-pressed={fontSize === size}
                onClick={() => {
                  setFontSize(size);
                  persist({ font_size: size });
                }}
                className={
                  fontSize === size
                    ? 'rounded-[var(--radius-sm)] border border-primary-600 bg-primary-50 min-h-11 px-3 py-1 text-sm font-semibold text-primary-700'
                    : 'rounded-[var(--radius-sm)] border border-border min-h-11 px-3 py-1 text-sm text-ink hover:bg-primary-50'
                }
              >
                {t(`settings.app.font_${size}`)}
              </button>
            ))}
          </div>
          <p className="mt-1 text-xs text-[var(--text-muted)]">{t('settings.app.font_hint')}</p>
        </div>

        {/* Light, dark, or follow the system. */}
        <div className="mt-4">
          <p className="text-sm text-[var(--text)]">{t('settings.app.theme')}</p>
          <div
            className="mt-1 flex flex-wrap gap-2"
            role="group"
            aria-label={t('settings.app.theme')}
          >
            {(['light', 'dark', 'system'] as const).map((choice) => (
              <button
                key={choice}
                type="button"
                data-theme-choice={choice}
                aria-pressed={themeMode === choice}
                onClick={() => {
                  setThemeMode(choice as ThemeMode);
                  persist({ theme: choice });
                }}
                className={
                  themeMode === choice
                    ? 'rounded-[var(--radius-sm)] bg-primary-50 min-h-11 px-3 py-1 text-sm font-semibold text-primary-700'
                    : 'rounded-[var(--radius-sm)] min-h-11 px-3 py-1 text-sm text-[var(--text-muted)] hover:bg-surface'
                }
              >
                {t(`settings.app.theme_${choice}`)}
              </button>
            ))}
          </div>
          <p className="mt-1 text-xs text-[var(--text-muted)]">{t('settings.app.theme_hint')}</p>
        </div>

        {/* The ten measured sets. There is no colour input: the only values a person can reach are
            the ones the gate has measured in both themes. */}
        <AccentPicker value={prefs.data?.accent} onChosen={(id) => persist({ accent: id })} />

        {save.isError && (
          <p className="mt-3 text-xs text-danger" role="status">
            {t('settings.app.save_failed')}
          </p>
        )}
        {save.isSuccess && !save.isPending && (
          <p className="mt-3 text-xs text-[var(--text-muted)]" role="status">
            {t('settings.app.saved_to_account')}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
