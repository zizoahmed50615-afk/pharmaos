'use client';

/**
 * THE UNREAD COUNT HAS FOUR STATES, AND ALL THREE SURFACES READ THEM FROM HERE.
 *
 * The count is drawn in three places - the rail's bell (768px and up), the phone header's bell
 * (below 768, where the rail is not drawn) and the drawer's «مركز الإشعارات» row. Each of them
 * used to derive the state on its own, and each derived it the same wrong way:
 *
 *     const unread = unreadQuery.data?.unread ?? 0;   // a failed read is a zero
 *     {unread > 0 && <span>{unread}</span>}           // and a zero draws nothing
 *
 * so a read that failed and a read that returned nothing produced the same pixels. `isError` was
 * read, but only into the accessible name - a sighted pharmacist with a dropped network saw a bell
 * with no badge, which is the same thing the screen shows when there is nothing to read.
 *
 * The state is now computed once, in `unreadStateOf`, and drawn once, in `UnreadBadge`. A surface
 * chooses its placement and its data attribute; it does not get to decide what "unknown" looks
 * like. The accessible name still carries the whole sentence (the badge itself is aria-hidden, so
 * a link named by its aria-label is not read twice), and the badge now also carries that sentence
 * as its `title`, so the mark is explained to a sighted user on hover rather than being a riddle.
 */

import { t } from '@/lib/i18n';

export type UnreadState = 'loading' | 'count' | 'zero' | 'unknown';

export interface UnreadView {
  state: UnreadState;
  count: number;
}

/**
 * The one place that decides what a failed read means.
 *
 * `loading` is its own state and draws nothing: a pill that says "unknown" for the half-second
 * before the first answer arrives would teach people to ignore the one that matters. Everything
 * after the first answer is either a number, nothing because the number is zero, or unknown.
 */
export function unreadStateOf(query: {
  isError: boolean;
  data?: { unread: number } | undefined;
}): UnreadView {
  if (query.isError) return { state: 'unknown', count: 0 };
  if (!query.data) return { state: 'loading', count: 0 };
  const count = query.data.unread;
  return count > 0 ? { state: 'count', count } : { state: 'zero', count: 0 };
}

/** The count as the badge prints it: `99+` past ninety-nine. */
export function unreadBadgeText(count: number): string {
  return count > 99 ? '99+' : String(count);
}

/**
 * The sentence a link adds to its own name: `: 3`, `: 99+`, `: <the unknown sentence>`, or nothing.
 * The rail, the phone bell and the drawer row all compose their name with this, so the three
 * surfaces cannot drift apart in what they announce.
 */
export function unreadNameSuffix(view: UnreadView): string {
  if (view.state === 'unknown') return `: ${t('notifications.unread_unknown')}`;
  if (view.state === 'count') return `: ${unreadBadgeText(view.count)}`;
  return '';
}

export type UnreadSurface = 'rail' | 'phone' | 'drawer';

/**
 * The mark itself. Nothing for a zero count and nothing while loading; a number in the badge's own
 * danger tone when there is one; and an explicit unknown pill when the read failed, in the muted
 * tone rather than the alert tone - "I could not ask" is not the same claim as "there are twelve
 * waiting", and the red is reserved for the second.
 */
export function UnreadBadge({
  view,
  surface,
  counts = true,
}: {
  view: UnreadView;
  surface: UnreadSurface;
  /** The drawer row repeats the failure but not the number: a menu row is a destination, not a counter. */
  counts?: boolean;
}) {
  if (view.state === 'loading' || view.state === 'zero') return null;
  if (view.state === 'count' && !counts) return null;

  const unknown = view.state === 'unknown';
  const sentence = t('notifications.unread_unknown');

  // The data attribute each surface's own tests and styles already look for, kept per surface so
  // the rail's badge, the phone's badge and the drawer's mark stay distinguishable in a frame.
  const data =
    surface === 'rail'
      ? { 'data-rail-unread': unknown ? 'unknown' : '' }
      : surface === 'phone'
        ? unknown
          ? { 'data-phone-unread': 'unknown' }
          : { 'data-unread-badge': '', 'data-phone-unread': '' }
        : { 'data-mobile-unread-unknown': '' };

  // THE MARK SITS WHERE THE COUNT SITS, AND THAT IS THE POINT. Both states use this one
  // component, so a badge at the icon's end corner means "state of this icon" whether it
  // carries a number or the unknown mark - the position itself is the thing that teaches
  // the reader what the mark is about. It is pulled in towards the glyph rather than the
  // control's corner, so it overlaps the icon instead of floating in the button's padding.
  const placement =
    surface === 'rail'
      ? 'absolute end-1 top-1 h-4 min-w-4 px-1'
      : surface === 'phone'
        ? 'absolute end-1 bottom-1 px-1 leading-tight'
        : 'ms-2 px-1';

  // AMBER, NOT GREY AND NOT RED. Grey on the panel is a speck a pharmacist walks past; red is
  // the colour of "there are twelve waiting", and a failed read is not that claim. The amber
  // ring survives peripheral vision, and the two states stay distinguishable without reading.
  const tone = unknown
    ? 'border-2 border-[var(--warning)] bg-[var(--panel)] text-[var(--warning-ink)]'
    : 'bg-danger text-on-danger';

  // A QUESTION MARK ASKS A QUESTION; AN EXCLAMATION SAYS SOMETHING IS WRONG, which is what a
  // failed read is. The drawer row has the width for words, so it says them: a menu row is read
  // as a list of destinations, and a word beats a symbol when nobody is looking for a symbol.
  const mark = unknown
    ? surface === 'drawer'
      ? t('notifications.unread_unknown_short')
      : '!'
    : unreadBadgeText(view.count);

  return (
    <span
      {...data}
      aria-hidden
      title={unknown ? sentence : undefined}
      className={`${placement} ${tone} flex items-center justify-center rounded-full text-2xs font-bold tabular-nums`}
    >
      {mark}
    </span>
  );
}
