'use client';

/**
 * F-09 — the short-dated batch, said out loud above the cart.
 *
 * A badge on the cart row is easy to miss on a busy counter, and the person who
 * needs to hear it is standing in front of the cashier. This is the one line that
 * carries the decision: this batch has N days left, tell the customer before the
 * money is taken.
 *
 * It warns and never blocks. Selling a short-dated box is the owner's call once
 * the customer has been told; turning it into a block would move a stock problem
 * into a queue at the counter.
 */

import type { ExpiryWarning } from '@/lib/api';
import { counted, DAYS } from '@/lib/arabic-count';
import { formatDate } from '@/lib/format';
import { t } from '@/lib/i18n';

export function ExpiryWarningBanner({ name, warning }: { name: string; warning: ExpiryWarning }) {
  const critical = warning.level === 'critical';
  return (
    <div
      role="alert"
      className={`mb-3 rounded-[var(--radius-md)] border p-3 text-sm ${
        critical
          ? 'border-danger-border bg-danger-soft text-danger-ink'
          : 'border-warning-border bg-warning-soft text-ink-muted'
      }`}
    >
      <span className="font-medium">{name}</span>
      {' - '}
      {/* Spelled out with the month's name: "06-01-2027" is read as 6 June by
          half the people who see it, and this line is read under pressure. */}
      {t('pos.expiry_warning_banner', {
        // «بعد {days} يوم» was right at eleven and wrong at two to ten - بعد 3 يوم
        // should be بعد 3 أيام. The template takes the counted phrase now.
        days: counted(warning.days_left, DAYS),
        date: formatDate(warning.expiry_date),
      })}
    </div>
  );
}
