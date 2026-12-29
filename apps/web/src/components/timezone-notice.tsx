'use client';

import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { getSetupStatus } from '@/lib/api';
import { t } from '@/lib/i18n';

/**
 * The device-clock notice.
 *
 * Printing in the device's own zone is the right default: the business date, the daily
 * invoice sequence and the Z report all resolve through the same setting, so a receipt
 * that disagreed with the day's takings would be the worse defect. But a till whose
 * Windows clock was set to UTC prints a legally wrong time on every receipt, and the
 * cashier cannot see that from the screen they are looking at.
 *
 * So the product reports it and never corrects it. One line, once per session: an
 * acknowledgement in sessionStorage, not localStorage, because the next session should
 * be told again - a device whose clock is wrong is still wrong tomorrow, and the notice
 * is cheap while it is rare. It is not a modal and not a block: a pharmacy that has
 * genuinely moved markets can work on its own zone.
 */
const ACK_KEY = 'pharmaos.timezone-notice-ack';

/** The line itself, split out so a test can render it without a query client. */
export function TimezoneNoticeLine({
  device,
  market,
  onDismiss,
}: {
  device: string;
  market: string;
  onDismiss: () => void;
}) {
  return (
    <div
      role="status"
      data-timezone-notice=""
      className="mx-6 mt-3 flex items-center gap-3 rounded-[var(--radius-md)] border border-[var(--border)] bg-warning-soft px-4 py-2.5 text-start text-sm text-warning-ink"
    >
      <span className="min-w-0 flex-1 font-medium">
        {t('shell.timezone_mismatch', { device, market })}
      </span>
      <button
        type="button"
        onClick={onDismiss}
        className="min-h-11 min-w-11 shrink-0 rounded-[var(--radius-sm)] px-2 py-1 text-xs font-semibold underline focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
      >
        {t('common.ok')}
      </button>
    </div>
  );
}

export function TimezoneNotice() {
  const setupQuery = useQuery({
    queryKey: ['setup-status'],
    queryFn: getSetupStatus,
    staleTime: 60_000,
  });
  // Starts acknowledged so the first paint never flashes a notice the user already
  // dismissed earlier in this session.
  const [acknowledged, setAcknowledged] = useState(true);

  useEffect(() => {
    try {
      setAcknowledged(window.sessionStorage.getItem(ACK_KEY) === '1');
    } catch {
      // Storage disabled: showing it again is the safer failure.
      setAcknowledged(false);
    }
  }, []);

  const status = setupQuery.data;
  if (acknowledged || !status || !status.timezone_mismatch) return null;

  return (
    <TimezoneNoticeLine
      device={status.device_timezone}
      market={status.market_timezone}
      onDismiss={() => {
        try {
          window.sessionStorage.setItem(ACK_KEY, '1');
        } catch {
          // Nothing to remember it with; the line simply stays.
        }
        setAcknowledged(true);
      }}
    />
  );
}
