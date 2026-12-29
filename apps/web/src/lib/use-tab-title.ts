'use client';

import { usePathname } from 'next/navigation';
import { useEffect } from 'react';

import { useTabs } from './tabs-store';

/**
 * Publish the name of the record this page is showing, to the tab that holds it.
 *
 * The page is the only thing that knows the record's name, so the page is what publishes it - and it
 * publishes the truth of its own last read, not a one-off:
 *
 *  - while the read is in flight it passes `null`, so the tab reads the KIND of record («عميل») rather
 *    than an id or a blank;
 *  - when the read lands it passes the name, and the tab updates IN PLACE (the strip subscribes to the
 *    store, so no re-navigation is needed);
 *  - when a rename lands, the new name is published the same way, so the tab follows the record;
 *  - when the record is erased, deleted or the read fails as not-found, it passes `null` again and the
 *    tab stops naming something that is no longer there, falling back to the kind.
 *
 * It is a separate hook from the tab store on purpose: the tab is created by the strip from the route,
 * and a page must never be able to create one. Publishing only ever names a tab that exists.
 */
/** What the browser tab says for a record page: the record's name, then the product. A page with no
 * name yet (a read in flight, a record that is gone) says the product alone rather than an id. */
export function documentTitle(name: string | null | undefined): string {
  const brand = 'PharmaOS';
  return name ? `${name} — ${brand}` : brand;
}

export function useTabTitle(
  name: string | null | undefined,
  hint?: string | null,
): void {
  const pathname = usePathname();
  const setTabName = useTabs((state) => state.setTabName);

  useEffect(() => {
    if (!pathname) return;
    setTabName(pathname, name ?? null, hint ?? null);
  }, [pathname, name, hint, setTabName]);

  // THE BROWSER TAB IS PART OF THE SAME CLAIM. The strip above the page has carried the record's name
  // since the tab-title work; document.title did not, so the two disagreed on every record page -
  // measured in the 27 Dec /staff/[id] frames, where the app tab read «صاحب الصيدلية» and the browser
  // tab read the product's name. A person looking at five windows sees the browser tabs, not ours.
  // The product name stays as the suffix, so the window is still identifiable as PharmaOS.
  useEffect(() => {
    document.title = documentTitle(name);
    return () => {
      document.title = documentTitle(null);
    };
  }, [name]);
}
