'use client';

/**
 * Fullscreen state, and the way in (plan items 3, 8 and 12).
 *
 * Three surfaces care: the tab strip and the icon rail hide themselves when the
 * app is in fullscreen, and the sale screen switches to its large-button layout.
 * The predicate is a pure function so it can be tested without a browser, and
 * the hook is the one place that listens.
 *
 * The way IN was missing until item 12: the hook only observed the browser's
 * fullscreen state, so nothing in the product could enter it. A counter running
 * on a touch screen has no F11, and the desktop shell hides the browser chrome
 * the key would act on.
 */

import { useCallback, useEffect, useState } from 'react';

/** Is this document in fullscreen? A null document is "no". */
export function isFullscreen(doc: Pick<Document, 'fullscreenElement'> | null): boolean {
  return Boolean(doc && doc.fullscreenElement);
}

export function useFullscreen(): boolean {
  const [full, setFull] = useState(() =>
    typeof document === 'undefined' ? false : isFullscreen(document),
  );

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const onChange = () => setFull(isFullscreen(document));
    onChange();
    document.addEventListener('fullscreenchange', onChange);
    return () => document.removeEventListener('fullscreenchange', onChange);
  }, []);

  return full;
}

/**
 * Ask the document for fullscreen, or give it back.
 *
 * Both calls are promises the browser may reject - it requires a user gesture,
 * and a kiosk may refuse - so a refusal is swallowed rather than thrown into a
 * click handler. The state still comes from `fullscreenchange`, so a refused
 * request leaves the UI exactly where it was instead of claiming a mode the
 * browser did not enter.
 */
export async function setFullscreen(on: boolean): Promise<void> {
  if (typeof document === 'undefined') return;
  try {
    if (on) {
      if (!document.fullscreenElement) await document.documentElement.requestFullscreen();
    } else if (document.fullscreenElement) {
      await document.exitFullscreen();
    }
  } catch {
    // No gesture, no permission, no fullscreen. Nothing to say to the user: the
    // screen did not change, which is the honest outcome.
  }
}

/** The state and the switch, for a control that has to draw both. */
export function useFullscreenToggle(): { fullscreen: boolean; toggle: () => void } {
  const fullscreen = useFullscreen();
  const toggle = useCallback(() => {
    void setFullscreen(!isFullscreen(document));
  }, []);
  return { fullscreen, toggle };
}
