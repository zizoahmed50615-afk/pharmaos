'use client';

/**
 * The icon rail (plan item 8, redrawn to his mock-up of 16 Dec).
 *
 * His drawing: one narrow column of icons down the inline-start edge, twelve of
 * them, no labels at all. The label is still there for a person and for a screen
 * reader - it is the icon's `title` and its accessible name - but it is not
 * printed, because a column of text is the sidebar he rejected.
 *
 * The list itself is not here: it is lib/rail-items.ts, so the order, the
 * permission rule and the disabled slots are testable without a DOM.
 *
 * Under 768px the rail is not drawn at all. It used to turn into a bottom bar of
 * six icons; his drawing has no bottom bar, and navigation on a narrow screen is
 * the drawer in the top bar. Two navigation surfaces on one small screen is one
 * too many.
 */

import { cn } from '@pharmaos/ui';
import { Icon } from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { usePathname } from 'next/navigation';

import { getUnreadCount } from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';
import { railItemsForRole } from '@/lib/rail-items';
import { useFullscreen } from '@/lib/use-fullscreen';

/** A route is active when the path is it, or sits under it. */
export function railActiveHref(pathname: string | null, hrefs: readonly string[]): string | null {
  const path = (pathname ?? '').split('?')[0]?.replace(/\/+$/, '') || '/';
  let best: string | null = null;
  for (const href of hrefs) {
    const target = href.replace(/\/+$/, '') || '/';
    const matches =
      target === '/' ? path === '/' : path === target || path.startsWith(`${target}/`);
    if (matches && (best === null || target.length > best.length)) best = href;
  }
  return best;
}

/**
 * On the sale screen the rail recedes to the destinations a cashier uses
 * without leaving the counter. The review's finding was two navigation surfaces
 * on a one-page workspace, and his drawing is the shell - so the shell stays
 * whole everywhere except the screen where a sale is in progress, and there it
 * keeps only the till's own three.
 */
export const TILL_HREFS: readonly string[] = ['/pos', '/cashier', '/returns'];

export function IconRail({ role }: { role: string | null | undefined }) {
  // The route still decides which icon is HIGHLIGHTED; it no longer decides which icons
  // exist.
  const pathname = usePathname();
  const fullscreen = useFullscreen();
  const canNotifications = useAuth((s) => s.hasPermission('notifications.view'));
  // THE RAIL NO LONGER RECEDES ON THE SALE SCREEN. ce2e923 cut it to the till's three
  // destinations on /pos; his decision of 17 Dec 2026 - «اه رجعهم كاملين» - puts
  // every item the role allows back on every screen. TILL_HREFS stays exported because
  // it is still the answer to "which destinations are the till's own", and the guard
  // below keeps testing allItems rather than the drawn set: a rail with nothing in it
  // must not render, and that was a fix, not part of the receding.
  const allItems = railItemsForRole(role);
  const items = allItems;

  // The unread count moved here when the bell left the top bar: his drawing puts
  // the bell in the rail, with the count on it.
  const unreadQuery = useQuery({
    queryKey: ['notifications-unread'],
    queryFn: () => getUnreadCount(),
    enabled: canNotifications,
    refetchInterval: 30_000,
  });
  const unread = unreadQuery.data?.unread ?? 0;
  // A FAILED READ IS NOT A ZERO. The badge used to be drawn only when the count was above
  // zero, so a read that failed took the badge away and the bell said "nothing unread" - the
  // same lie the home screen's counters were fixed for, and it survived here because a bell
  // with no number looks like a bell with nothing to say. The count now has four states: a
  // number, nothing when it is zero, and an explicit unknown when the read failed.
  const unreadUnknown = unreadQuery.isError;

  // Fullscreen exists to remove chrome, and a rail is chrome. No session means
  // no rail: the route-less slots are drawn for every signed-in role, so an
  // empty list is no longer the test for "not signed in".
  if (fullscreen || !role || allItems.length === 0) return null;

  const active = railActiveHref(
    pathname,
    items.map((item) => item.href).filter((href): href is string => href !== null),
  );

  return (
    <nav
      aria-label={t('rail.label')}
      data-icon-rail=""
      // start/end rather than left/right, so the rail sits on the right in
      // Arabic and the left in English without a second rule. Narrow screens get
      // the drawer instead of a bottom bar.
      className="hidden w-14 shrink-0 flex-col items-center gap-1 overflow-y-auto border-e border-[var(--border)] bg-[var(--panel)] pt-0 pb-2 md:flex"
    >
      {/* The first target is 44px and the strip is 35px, so centring the icon on
          the strip means the target overflows the band by 4.5px at each edge.
          The hit area is invisible; the icon's centre is what is seen, and it
          now sits on the strip's centre line rather than 4.5px below it. */}
      <ul className="flex flex-col items-center gap-1" style={{ marginTop: '-4.5px' }}>
        {items.map((item) => {
          // A slot with no screen behind it: drawn, greyed, not a focus stop.
          // THE FOUR SLOTS WITH NO SCREEN STAY, AND THEY STAY VISIBLY INERT. This branch was removed once
          // tonight on the general principle that a nav item nobody can use does not belong in nav, and it
          // was put back the same evening because the owner had already ruled on it in this module's header:
          // he drew TWELVE, and a rail that silently drops the four without routes reads as the shell
          // ignoring his design. A recorded owner decision outranks a principle that sounds right.
          //
          // The item is drawn dimmed (text-faint and opacity-60), aria-disabled, cursor-not-allowed and not a
          // focus stop, so the STATE is visible to a sighted thumb - which is what makes the title acceptable
          // here: only the reason is hidden, and «قريباً» reaches a screen reader through the accessible name
          // and an sr-only copy rather than through the title alone.
          if (item.soon || item.href === null) {
            const soonName = `${t(item.labelKey)} — ${t('menu.soon')}`;
            return (
              <li key={item.labelKey}>
                <span
                  aria-disabled="true"
                  aria-label={soonName}
                  data-rail-soon={item.labelKey}
                  title={soonName}
                  className="relative flex size-11 cursor-not-allowed items-center justify-center rounded-[var(--radius-md)] text-[var(--text-faint)] opacity-60"
                >
                  <Icon name={item.icon} size={20} />
                  <span className="sr-only">{soonName}</span>
                </span>
              </li>
            );
          }
          const isActive = active === item.href;
          const showUnread = item.href === '/notifications' && unread > 0;
          const showUnreadUnknown = item.href === '/notifications' && unreadUnknown;
          // THE STATE IS IN THE NAME (scorer, 19 Dec, finding 7: an unknown mark with no
          // accessible name is a glyph a screen reader announces as nothing). The badge sits
          // INSIDE the link, and a link with an aria-label is named by that label alone - so the
          // mark's own label never reached anyone, and a screen reader heard "الإشعارات" whether
          // there were 26 unread, none, or a read that failed. The count and the failure are now
          // in the link's own name, which is also its title, so the two cannot drift apart.
          const unreadState = showUnreadUnknown
            ? `: ${t('notifications.unread_unknown')}`
            : showUnread
              ? `: ${unread > 99 ? '99+' : unread}`
              : '';
          return (
            <li key={item.href}>
              <Link
                href={item.href}
                data-rail-item={item.href}
                aria-current={isActive ? 'page' : undefined}
                aria-label={`${t(item.labelKey)}${unreadState}`}
                title={`${t(item.labelKey)}${unreadState}`}
                style={isActive ? { color: `var(${item.tone})` } : undefined}
                className={cn(
                  'relative flex size-11 items-center justify-center rounded-[var(--radius-md)]',
                  // A rail that can only be used with a mouse is a regression
                  // against the shell's own standard: focus must be visible.
                  'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-500',
                  isActive
                    ? 'bg-primary-50'
                    : 'text-[var(--text-muted)] hover:bg-surface hover:text-[var(--text)]',
                )}
              >
                <Icon name={item.icon} size={20} />
                {showUnread && (
                  <span
                    aria-hidden
                    data-rail-unread=""
                    className="absolute end-0.5 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger px-1 text-2xs font-bold text-on-danger tabular-nums"
                  >
                    {unread > 99 ? '99+' : unread}
                  </span>
                )}
                {/* A QUESTION MARK IN A BADGE IS A RIDDLE. The pill shows a count when there is a
                    count and renders nothing when there is not: «؟» told a sighted touch user nothing,
                    and aria-hidden meant a screen reader got nothing either. The state is still in the
                    link's own name above (unreadState), so assistive tech hears that the read failed; the
                    explanation a person can read lives on the notifications screen, in visible text at
                    every width. */}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
