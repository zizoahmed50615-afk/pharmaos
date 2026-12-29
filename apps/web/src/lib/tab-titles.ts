/**
 * WHAT A TAB IS CALLED, AND WHERE THAT NAME COMES FROM.
 *
 * A tab belongs to the shell, not to the page: the strip draws it, closes it and has to name it
 * before the page inside it has fetched anything. So the name cannot be read off the page's data at
 * draw time, and it must never be read off the URL - a record's id is plumbing, and a pharmacist
 * reading `1-4976-4920-b2b0-69752673c3a8` on a tab has been shown the database.
 *
 * Three tiers, in the order a tab resolves them:
 *
 *   1. THE RECORD'S OWN NAME, published by the page that holds it (useTabTitle). Only this tier knows
 *      "أحمد محمود" from "عميل", and it is the one that changes when a record is renamed - or falls
 *      back when it is erased, because the page publishes what it is showing and nothing when it is
 *      showing no record any more.
 *   2. THE KIND OF THING THE ROUTE SHOWS, from the registration below - «عميل», «موظف». This is what a
 *      tab reads between its creation and the page's first answer: a word a person can use, not an id.
 *   3. THE PAGE NAME, from the navigation entry the route belongs to (tabTitleKey). This is the
 *      fallback for every route that shows no record: the strip keeps the name the sidebar taught.
 *
 * A route with no registration and no navigation entry reads «شاشة», never a path segment.
 *
 * THE REGISTRATION IS THE MECHANISM, not a customers special case. A route that shows one record
 * declares itself here once, in one line, and gets the kind, the published name, the in-place update
 * and the erased fallback without touching the strip. The next route with an id in its path is the
 * same one line.
 */

export interface TabTitleSource {
  /** Route pattern. A segment written `:name` matches any single segment. */
  pattern: string;
  /** Dictionary key naming the KIND of record the route shows, shown until its name arrives. */
  kindKey: string;
}

/**
 * The routes that show ONE RECORD, and the word for what that record is.
 *
 * Everything else in the app is a screen whose navigation entry already names it, and belongs in no
 * list: registering a screen here would override the page name it already has.
 */
export const TAB_TITLE_SOURCES: readonly TabTitleSource[] = [
  { pattern: '/customers/:id', kindKey: 'tabs.kind.customer' },
  { pattern: '/staff/:id', kindKey: 'tabs.kind.employee' },
];

/** The route part of an href: a tab may point at a view inside a screen (/reports?tab=sales). */
export function routeOf(href: string): string {
  return href.split('?')[0] ?? href;
}

/**
 * The registration a route belongs to, or null when it shows no single record.
 *
 * Matched segment by segment rather than by prefix, because `/customers/:id` must not claim
 * `/customers` (the list) or `/customers/<id>/anything`, and `/catalog/:id` must not claim a
 * two-segment sibling.
 */
export function matchTabTitleSource(href: string): TabTitleSource | null {
  const segments = routeOf(href).split('/').filter(Boolean);
  for (const source of TAB_TITLE_SOURCES) {
    const pattern = source.pattern.split('/').filter(Boolean);
    if (pattern.length !== segments.length) continue;
    let matches = true;
    for (let i = 0; i < pattern.length; i += 1) {
      const part = pattern[i] ?? '';
      if (part.startsWith(':')) continue;
      if (part !== segments[i]) {
        matches = false;
        break;
      }
    }
    if (matches) return source;
  }
  return null;
}
