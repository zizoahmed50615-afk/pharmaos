'use client';

/**
 * The accent, as ten swatches a person picks between.
 *
 * He decided on 25 Dec, after rejecting the colour wheel and then the free picker: ten named colour
 * sets and nothing else - "اعمل قائمة من 10 مجموعات الوان بدل ما المستخدم يختار الوان تخلي تجربة
 * المستخدم سيئة". So there is no input here that takes a colour. The ten sets are measured in both
 * themes by `lib/accent-sets.test.ts`, and this component can only ever apply one of them.
 *
 * EACH SWATCH PAINTS ITSELF IN ITS OWN SET. `data-accent={set.id}` on the button makes the token block
 * for that set the scope its inline style resolves in, so the swatch shows the real fill with the real
 * ink that will be used on a primary button - not an approximation drawn from the current accent, which
 * would make every swatch look like the one that is already chosen.
 */

import { useEffect, useState } from 'react';

import {
  ACCENT_SETS,
  accentCookie,
  accentName,
  parseAccent,
  readAccent,
  writeAccent,
} from '@/lib/accent-sets';
import { t } from '@/lib/i18n';
import { useLocaleStore } from '@/lib/locale-store';

export function AccentPicker({
  value,
  onChosen,
}: {
  /** The accent the account holds, or undefined before the row loads. */
  value: string | undefined;
  onChosen: (id: string) => void;
}) {
  const language = useLocaleStore((state) => state.locale);
  const [chosen, setChosen] = useState<string>(() => parseAccent(value));

  // The server's answer is the truth once it arrives; the device's copy only covers the first paint.
  useEffect(() => {
    setChosen(parseAccent(value));
  }, [value]);

  const pick = (id: string) => {
    const next = parseAccent(id);
    setChosen(next);
    // Three places, one value: the attribute paints this session, the cookie paints the next first
    // HTML, and storage is the device's copy for a session that has not loaded yet.
    document.documentElement.dataset.accent = next;
    document.cookie = accentCookie(next);
    writeAccent(typeof window === 'undefined' ? null : window.localStorage, next);
    onChosen(next);
  };

  // A device that has never chosen still shows its stored accent on this screen, which is why the
  // initial value falls back to storage rather than to the default.
  useEffect(() => {
    if (value) return;
    const stored = readAccent(typeof window === 'undefined' ? null : window.localStorage);
    if (stored !== chosen) setChosen(stored);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only on the first paint, before the row
  }, []);

  return (
    <div className="mt-4">
      <p className="text-sm text-[var(--text)]">{t('settings.app.accent')}</p>
      <div
        className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-5"
        role="group"
        aria-label={t('settings.app.accent')}
      >
        {ACCENT_SETS.map((set) => {
          const active = set.id === chosen;
          return (
            <button
              key={set.id}
              type="button"
              data-accent={set.id}
              data-accent-choice={set.id}
              aria-pressed={active}
              onClick={() => pick(set.id)}
              className={
                active
                  ? 'flex min-h-11 items-center gap-2 rounded-[var(--radius-sm)] border-2 border-primary-500 px-2 py-1 text-sm font-semibold text-[var(--text)]'
                  : 'flex min-h-11 items-center gap-2 rounded-[var(--radius-sm)] border border-[var(--border)] px-2 py-1 text-sm text-[var(--text)] hover:bg-surface'
              }
            >
              <span
                aria-hidden="true"
                className="inline-block h-6 w-6 shrink-0 rounded-full border border-[var(--border)]"
                style={{ background: 'var(--primary-500)', color: 'var(--on-primary)' }}
              />
              <span className="truncate">{accentName(set, language)}</span>
            </button>
          );
        })}
      </div>
      <p className="mt-1 text-xs text-[var(--text-muted)]">{t('settings.app.accent_hint')}</p>
    </div>
  );
}
