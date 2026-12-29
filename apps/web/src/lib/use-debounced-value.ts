'use client';

import { useEffect, useState } from 'react';

/**
 * THE PAUSE BETWEEN TYPING AND THE QUERY IT BECOMES, named once.
 *
 * A search field is a control whose act is typing, so the screen has to decide how long a pause
 * is a word and not a letter. 280ms sits between the two speeds a person types at: a fast typist
 * lands a five-letter word in under 250ms and gets one query, and a slow one gets one per word
 * rather than one per key. Every list that searches by typing uses this number, so the pause is
 * the same on the inventory list, the catalogue and the customers list - a pause that differs
 * per screen is a bug the reader experiences as "this screen is slower".
 */
export const SEARCH_PAUSE_MS = 280;

/**
 * Debounce any fast-changing value (search inputs) — wave UX-د: the supplier
 * and customer pickers previously fired a request per keystroke.
 */
export function useDebouncedValue<T>(value: T, delayMs = 300): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(t);
  }, [value, delayMs]);

  return debounced;
}
