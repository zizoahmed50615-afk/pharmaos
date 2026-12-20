'use client';

/**
 * Does the viewport reach a breakpoint? A hook, because a placeholder attribute
 * cannot be responsive: CSS can hide a span, but a placeholder is one string.
 *
 * The first render is always the narrow answer, on the server and on the client,
 * so hydration matches. A wide screen therefore shows the short placeholder for
 * one frame and then the long one - the reverse would flash a cut sentence on
 * the phone, which is the case this exists to fix.
 */
import { useEffect, useState } from 'react';

export function useMinWidth(query = '(min-width: 48rem)'): boolean {
  const [matches, setMatches] = useState(false);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const list = window.matchMedia(query);
    const sync = () => setMatches(list.matches);
    sync();
    list.addEventListener('change', sync);
    return () => list.removeEventListener('change', sync);
  }, [query]);

  return matches;
}
