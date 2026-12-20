'use client';

/**
 * Caption buttons for the frameless desktop window - and nothing at all anywhere else.
 *
 * The window is framed by default, and in a browser there is no `window.desktopControls` bridge,
 * so this component renders null: a web page must never show minimise/maximise/close that do
 * nothing. The bridge is exposed by apps/desktop/src/preload.ts and its channels are registered in
 * main.ts only when the window is actually frameless, so presence of the bridge is the same fact as
 * presence of the window mode.
 *
 * `no-drag` on every button: the bar they sit in is the window's drag region, and a drag region
 * that swallows clicks makes the controls unusable - the classic frameless bug.
 */
import { useEffect, useState } from 'react';

import { t } from '@/lib/i18n';

interface DesktopControls {
  minimise: () => Promise<void>;
  maximiseToggle: () => Promise<boolean>;
  close: () => Promise<void>;
}

function controls(): DesktopControls | null {
  if (typeof window === 'undefined') return null;
  const bridge = (window as unknown as { desktopControls?: DesktopControls }).desktopControls;
  return bridge ?? null;
}

/** True only when the desktop bridge exists, i.e. only inside the frameless window. The top bar
 * uses it to decide whether it is the window's drag region: on a framed window the OS owns dragging
 * and a drag region in the page would eat clicks for no benefit. */
export function useDesktopBridge(): boolean {
  const [present, setPresent] = useState(false);
  useEffect(() => {
    setPresent(controls() !== null);
  }, []);
  return present;
}

export function WindowControls() {
  const [bridge, setBridge] = useState<DesktopControls | null>(null);
  const [maximised, setMaximised] = useState(false);

  // Read after mount: the bridge is installed by the preload before the page script runs, but
  // reading it during render would make the first paint differ between server and client.
  useEffect(() => {
    setBridge(controls());
  }, []);

  if (!bridge) return null;

  return (
    <div
      className="flex shrink-0 items-center gap-1 [-webkit-app-region:no-drag]"
      data-window-controls=""
    >
      <button
        type="button"
        aria-label={t('window.minimise')}
        onClick={() => void bridge.minimise()}
        className="flex size-8 items-center justify-center rounded-[var(--radius-sm)] text-ink-muted hover:bg-surface focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none [-webkit-app-region:no-drag]"
      >
        <span aria-hidden className="block h-px w-3 bg-current" />
      </button>
      <button
        type="button"
        aria-label={maximised ? t('window.restore') : t('window.maximise')}
        onClick={() => void bridge.maximiseToggle().then(setMaximised)}
        className="flex size-8 items-center justify-center rounded-[var(--radius-sm)] text-ink-muted hover:bg-surface focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none [-webkit-app-region:no-drag]"
      >
        <span aria-hidden className="block size-3 border border-current" />
      </button>
      <button
        type="button"
        aria-label={t('window.close')}
        onClick={() => void bridge.close()}
        className="flex size-8 items-center justify-center rounded-[var(--radius-sm)] text-ink-muted hover:bg-danger hover:text-on-danger focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none [-webkit-app-region:no-drag]"
      >
        <span aria-hidden>×</span>
      </button>
    </div>
  );
}
