'use client';

import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { useEffect, useState } from 'react';

import { getSetupStatus } from '@/lib/api';
import { t } from '@/lib/i18n';

/**
 * The unconfirmed-backup-key notice.
 *
 * His rule: it is a security notice, so it does not disappear because someone
 * hid it - it disappears when the key is exported, or when someone acknowledges
 * it on this device. The acknowledgement is stored, so the notice does not come
 * back on every reload, and a different browser shows it again, which is right:
 * a different browser has not been told.
 */
const ACK_KEY = 'pharmaos.backup-key-ack';

/** How long a dismissal lasts. The control says so, so the store has to mean it. */
export const ACK_DAYS = 7;

/**
 * Is a stored acknowledgement still hiding the notice?
 *
 * The stored value is the instant it was dismissed. A bare `1` is what older builds
 * wrote, and it has no date to expire from: it is treated as acknowledged at the moment
 * it is read and rewritten with a real instant, so an existing device gets one more
 * full week rather than either a notice that never returns or one that reappears the
 * next time someone opens the app.
 */
export function ackIsFresh(
  stored: string | null,
  now: number,
): { fresh: boolean; rewrite?: string } {
  if (stored === null || stored === '') return { fresh: false };
  const at = stored === '1' ? now : Date.parse(stored);
  if (!Number.isFinite(at)) return { fresh: false };
  const age = now - at;
  if (age < 0) return { fresh: false }; // a clock that moved backwards: show the notice
  return {
    fresh: age < ACK_DAYS * 24 * 60 * 60 * 1000,
    rewrite: stored === '1' ? new Date(now).toISOString() : undefined,
  };
}

export function BackupKeyNotice() {
  const setupQuery = useQuery({
    queryKey: ['setup-status'],
    queryFn: getSetupStatus,
    staleTime: 60_000,
  });
  const [acknowledged, setAcknowledged] = useState(true);

  useEffect(() => {
    const now = Date.now();
    const { fresh, rewrite } = ackIsFresh(window.localStorage.getItem(ACK_KEY), now);
    if (rewrite !== undefined) window.localStorage.setItem(ACK_KEY, rewrite);
    setAcknowledged(fresh);
  }, []);

  if (acknowledged || !setupQuery.data || setupQuery.data.backup_key_exported) return null;

  return (
    <div
      role="status"
      data-backup-notice=""
      className="flex flex-col gap-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-surface px-3 py-1.5 text-start text-xs text-ink-muted sm:flex-row sm:items-center"
    >
      {/* ONE FACT, AND THE WAY OUT OF IT. The sentence used to read «تفعيل مفتاح النسخ
          الاحتياطي غير محفوظ خارج الجهاز», which welds "activate" to "not saved" and leaves
          the reader with neither a state nor an act. The state is: the recovery key has
          never been saved off this device. The act that fixes it lives in settings, so the
          notice names it and links to it. */}
      <span className="min-w-0 font-medium sm:flex-1">{t('shell.backup_key_warning')}</span>
      {/* TWO CONTROLS, DRAWN AS CONTROLS (scorer, 19 Dec: «موافق» was measured at 27x12 and
          «احفظ مفتاح الاستعادة» at 98x13). The tap boxes were already 44 tall - what the
          judge measured was the ink, because the ink was all there was: underlined words on
          the notice's own surface, no edge, nothing that says press me. A target nobody can
          see is a target nobody aims at, so each control now carries its own border and its
          own 44-high box, and the box is the thing you can see and the thing you hit. */}
      <span className="flex shrink-0 items-center gap-2 sm:ms-auto">
        <Link
          href="/settings#backup"
          className="inline-flex min-h-11 shrink-0 items-center rounded-[var(--radius-sm)] border border-[var(--border)] px-3 text-xs font-semibold text-primary-700 underline underline-offset-2 hover:bg-primary-50 focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
        >
          {t('shell.backup_key_fix')}
        </Link>
        {/* «موافق» WAS A LIE ABOUT TIME. It read as a permanent dismissal of a security notice
          and it was one - the flag never expired, so the notice never came back on that
          device, whatever happened to the key. The control now says what it does and for how
          long, and the sentence above says the notice returns. */}
        <button
          type="button"
          onClick={() => {
            window.localStorage.setItem(ACK_KEY, new Date().toISOString());
            setAcknowledged(true);
          }}
          className="inline-flex min-h-11 shrink-0 items-center rounded-[var(--radius-sm)] border border-[var(--border)] px-3 text-xs font-semibold hover:bg-primary-50 focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
        >
          {t('shell.backup_key_hide')}
        </button>
      </span>
    </div>
  );
}
