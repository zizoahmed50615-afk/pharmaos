'use client';

/**
 * The two shell controls that live in the tab strip: refresh, and text size.
 *
 * Both are pinned at the strip's visual left, after the +, so a crowded strip cannot scroll them
 * out of reach. The strip decides that placement; this component only owns the behaviour.
 *
 * Refresh revalidates what the page actually reads - every mounted query - and says it is working
 * while it runs. A window reload would throw away the strip and any half-finished screen.
 *
 * Text size is the root font scale in three steps, and the steps CYCLE: 100 -> 112.5 -> 125 -> 100.
 * There is no reset control and no hidden gesture, because the same button returns you to where you
 * started. The accessible name carries the current step, so each press announces where you are now.
 * The choice persists. A step that breaks a layout is a layout defect and gets reported, not capped.
 */
import { Icon } from '@pharmaos/ui';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { formatPercent } from '@/lib/format';
import { t } from '@/lib/i18n';

const ZOOM_STEPS: readonly number[] = [1, 1.125, 1.25];
const ZOOM_KEY = 'pharmaos_text_zoom';
const scaleFor = (i: number) => ZOOM_STEPS[i] ?? 1;

export function StripControls() {
  const qc = useQueryClient();
  const [refreshing, setRefreshing] = useState(false);
  const [step, setStep] = useState(0);

  // Restore the chosen text size before anything paints with the wrong one.
  useEffect(() => {
    const stored = Number(window.localStorage.getItem(ZOOM_KEY));
    if (Number.isFinite(stored) && stored >= 0 && stored < ZOOM_STEPS.length) {
      setStep(stored);
      document.documentElement.style.fontSize = `${16 * scaleFor(stored)}px`;
    }
  }, []);

  const cycleStep = () => {
    const next = (step + 1) % ZOOM_STEPS.length;
    setStep(next);
    document.documentElement.style.fontSize = `${16 * scaleFor(next)}px`;
    window.localStorage.setItem(ZOOM_KEY, String(next));
  };

  const refresh = async () => {
    setRefreshing(true);
    try {
      await qc.invalidateQueries();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div data-strip-controls="" className="flex items-center gap-1">
      <button
        type="button"
        data-strip-refresh=""
        aria-label={t('shell.refresh')}
        aria-busy={refreshing}
        title={t('shell.refresh')}
        onClick={() => void refresh()}
        className="flex min-h-[var(--control-h-md)] min-w-[var(--control-h-md)] items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--panel)] hover:text-[var(--text)] focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
      >
        <Icon name="refresh" size={16} className={refreshing ? 'animate-spin' : ''} />
      </button>
      <button
        type="button"
        data-strip-zoom=""
        aria-label={`${t('shell.text_size')} ${formatPercent(scaleFor(step) * 100, 0)}`}
        title={`${t('shell.text_size')} ${formatPercent(scaleFor(step) * 100, 0)}`}
        onClick={cycleStep}
        className="flex min-h-[var(--control-h-md)] min-w-[var(--control-h-md)] items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--panel)] hover:text-[var(--text)] focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
      >
        <Icon name="text_size" size={16} />
      </button>
    </div>
  );
}
