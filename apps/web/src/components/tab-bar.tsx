'use client';

import { ConfirmDialog, Icon, cn } from '@pharmaos/ui';
import { usePathname, useRouter } from 'next/navigation';
import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';

import { StripControls } from '@/components/strip-controls';
import { t, textForKey } from '@/lib/i18n';
import { useNavOpenMode, useNavPrefs } from '@/lib/nav-prefs';
import { NAV_ITEMS } from '@/lib/nav';
import { iconOf, sectionOf, toneOf } from '@/lib/nav-groups';
import { matchTabTitleSource } from '@/lib/tab-titles';
import { tabKeyTarget } from '@/lib/tab-keyboard';
import { MAX_TABS, atTabLimit, type TabState, useTabs } from '@/lib/tabs-store';
import { useFullscreen } from '@/lib/use-fullscreen';

export { tabKeyTarget } from '@/lib/tab-keyboard';

/**
 * The tab strip (plan item 3). This is the only consumer of the tab store in
 * the shell: it opens a tab for the route being viewed, draws the strip, and
 * switches between tabs. The rules themselves (one tab per href, one sale tab,
 * never closing a tab that holds work) live in tabs-store.ts; this file wires
 * them to the router and nothing more.
 *
 * TabStrip takes its tabs as props so the markup it produces can be rendered
 * and checked without a DOM; TabBar is the connected wrapper the shell mounts.
 */

/**
 * The dictionary key for a route's tab label, or '' when the route has no
 * navigation label (the tab then shows its path rather than a raw key).
 */
/**
 * The dictionary key naming a route's tab.
 *
 * Every screen in the app has a sidebar entry, so the navigation label IS the
 * page's name and there is nothing to look up a second way. A route added later
 * without an entry returns '' and the strip shows its path: that is the visible
 * signal that the navigation needs the entry, not a name invented here.
 */
export function tabTitleKey(href: string): string {
  // A tab may point at a view inside a screen (/reports?tab=sales); its name is
  // the screen's name, so the query is ignored here too.
  const route = href.split('?')[0] ?? href;
  const exact = NAV_ITEMS.find((item) => item.href === route);
  if (exact) return exact.labelKey;
  // A DETAIL ROUTE BELONGS TO ITS SECTION. /customers/<id> is the Customers screen with one record
  // open, and it used to print the raw path on the strip - truncated mid-uuid at 1440, which is the
  // product showing its own plumbing to a pharmacist. The signal this function exists to give ("a
  // route with no navigation entry shows its path") still holds for a SECTION with no entry; only a
  // route nested under an existing section inherits that section's name.
  const section = NAV_ITEMS.filter(
    (item) => item.href !== '/' && route.startsWith(`${item.href}/`),
  ).sort((a, b) => b.href.length - a.href.length)[0];
  return section?.labelKey ?? '';
}

/**
 * WHAT THE TAB READS, in the order that keeps an id off the strip.
 *
 *   1. the record's own name, published by the page that holds it (`name` here);
 *   2. the KIND of record the route shows, from the per-route registration in tab-titles.ts - what a
 *      tab reads while the page is still fetching, and what it goes back to when the record is gone;
 *   3. the page name, from the tab's own titleKey or the navigation entry for its route;
 *   4. «شاشة» for a route nobody has named.
 *
 * A path segment is not in that list and must never become one: the strip is the shell, and the
 * shell does not show a pharmacist a uuid.
 *
 * IT DOES NOT TRUNCATE. A long name is handed over whole and the chip ellipsises it, because the
 * width a name has is the strip's business (it changes with the tab count) and a name cut here would
 * be cut the same way in a 300px window.
 */
export function tabLabel(
  tab: { href: string; titleKey: string },
  name?: string | null,
  hint?: string | null,
  ambiguous?: boolean,
): string {
  // TWO TABS, ONE NAME. A pharmacy has three customers called «محمد أحمد»; a tab named after the
  // record is then no better than no name at all. The hint is added ONLY when another open tab
  // resolves to the same words, so a lone tab is never cluttered with a phone number it does not
  // need, and the rule lives here rather than in each page.
  if (name) return ambiguous && hint ? `${name} · ${hint}` : name;
  const source = matchTabTitleSource(tab.href);
  if (source) return t(source.kindKey);
  if (tab.titleKey) return t(tab.titleKey);
  const key = tabTitleKey(tab.href);
  // A KEY FROM THE NAVIGATION TABLE IS A KEY ONLY IF THE DICTIONARY HAS IT. `t(key)` answers with the
  // key itself when it has no entry, so a route whose navigation label was renamed would put
  // `nav.purchases_returns` on the strip in Latin - and the strip is the one place in the shell that
  // shows a pharmacist a name. `textForKey` answers null instead, and the unnamed sentence stands.
  return (key ? textForKey(key) : null) ?? t('shell.tab_unnamed');
}

// Fullscreen state lives in lib/use-fullscreen.ts: the strip (item 3) and the
// icon rail (item 8) both hide themselves in fullscreen, and one listener for
// both is one place to be right. The plan's criterion for the strip is that it
// does not show in fullscreen: a fullscreen sale exists to remove chrome, and a
// row of tabs is chrome. It reads the browser's own state rather than a flag of
// ours, because Esc leaves fullscreen without telling the app.

export function openRouteTab(pathname: string): string {
  const store = useTabs.getState();
  const active = store.tabs.find((tab) => tab.id === store.activeId);

  // AN EMPTY LAUNCHER TAB IS FILLED, not left behind. Its id is `/#n` while it is empty and becomes
  // the new href the moment it is filled, so the id is the whole test and it cannot drift - there is
  // no stored `empty` flag to go stale. The check is `id.startsWith('/#')` and NOT `href === '/'`,
  // because '/' is also the ordinary home tab: filling that one would be a no-op that silently
  // swallows the navigation.
  if (active && active.id.startsWith('/#')) {
    return store.replaceActiveTab({ href: pathname, titleKey: tabTitleKey(pathname) });
  }

  // A filled launcher tab that navigates back to '/' becomes the home tab, which is a singleton. If
  // a home tab already exists the store's own rule wins and that tab is activated rather than
  // holding two tabs on one screen.
  return store.openTab({ href: pathname, titleKey: tabTitleKey(pathname) });
}

/** Open the route in place of the active tab (plan item 6, "same tab" mode). */
export function replaceRouteTab(pathname: string): string {
  return useTabs.getState().replaceActiveTab({ href: pathname, titleKey: tabTitleKey(pathname) });
}

/** Switch to a tab and go to its screen. */
export function selectTab(id: string, navigate: (href: string) => void): void {
  useTabs.getState().activateTab(id);
  navigate(id);
}

// THE STRIP'S WIDTHS, one input and the rest derived from it. The browser's three steps run in
// order: shrink to fit, stop at a readable width, then scroll - and which step applies is decided
// from the one measurement the strip takes.
//
// GAP is gap-1 between chips; CHIP_MAX is the widest a chip ever gets.
export const GAP = 4;
// The resting width of a tab, from his fourth screenshot: two tabs at about 265px
// in a 1440 window, before any shrinking. 264 is the nearest whole number that
// keeps two of them plus the + inside the strip.
export const CHIP_MAX = 264;
// MEASURED, NOT GUESSED. A chip spends 70px on everything that is not its label: 12px padding each
// side, the 8px section dot and its 6px margin, the 8px gap, and the 24px close control. The longest
// label in the navigation, "الأدوار والصلاحيات" at 12px Cairo, is 86.9px wide, so the narrowest chip
// that shows a whole name is 157px; 160 keeps every label in the product intact and is the width the
// design already used before CHIP_MAX was raised. The 104 this constant held for one round was a
// guess, and it leaves 34px of text - three glyphs and an ellipsis, the same sliver the fifteen-tab
// frame was rejected for. This is the WHOLE-NAME threshold: below it the name is truncated, down to
// LABEL_TRUNCATE_MIN, rather than hidden.
export const LABEL_MIN = 160;
/**
 * Below this the name stops being a name and the chip falls back to its glyph.
 *
 * Between LABEL_MIN and this, the name is shown TRUNCATED rather than hidden: a browser
 * ellipsises a narrow tab, and hiding the label from seven tabs up turned the strip into a
 * wall of icons - his objection on the delivered frames, 17 Dec.
 *
 * MEASURED ON THE REAL STRIP, NOT ON A RENDER. The app gives the strip 1264px inside a
 * 1440 window - 1440 minus the 56px icon rail, the wrapper's 12px padding each side, and the
 * pinned refresh/text-size controls - so the per-tab width at ten tabs is 119px, not the 134
 * a bare 1440 container suggests. At 120 that meant ten tabs dropped every name while the
 * label box was still 63px and most of the product's screen names are 40-59px wide (home 38,
 * customers 37, inventory 40, shortages 42, purchases 49, returns 49, pos 51, finance 55,
 * catalog/trust 59). Only catalog 68, prescriptions 76, receivables 78 and setup 79 would
 * have been cut.
 *
 * 108 keeps names at ten tabs (119px chip, 63px label) and drops to the glyph at eleven
 * (108px chip), where the label box falls to 51px and a name stops being a word. Ten tabs is
 * the case he actually has open, so the threshold is set where the names run out rather than
 * where a round number looked safe.
 */
export const LABEL_TRUNCATE_MIN = 108;
/**
 * THE LABEL'S OWN FLOOR, in pixels, and it is a number rather than a consequence.
 *
 * At 768 with four tabs the chip was 133 and the chrome 78 of it - 59% - while the label absorbed the
 * whole shrink, 186 down to 55. That is the wrong thing shrinking: three characters and an ellipsis is
 * the smallest a name can be and still be a name, about 48px in Cairo at 12px. Past this floor the
 * STRIP scrolls rather than the name squeezing, and below it the chip goes to its icon, which is a
 * different state with its own meaning rather than a name cut to nothing.
 */
export const LABEL_FLOOR = 64;
/**
 * THE CHIP'S FLOOR IS NOT ONE NUMBER. It is the widest open name's own need, clamped.
 *
 * Three seats in a row measured the same thing: a fixed label floor either cuts the family name (48) or
 * guarantees the cut (48 < the 55px row that already cut «الششتاوي» by 7.7px). So the floor is computed
 * from the open set: the widest first-token + ellipsis + family-name among the tabs on the strip, plus
 * the chip's chrome, clamped to the band below. For «أحمد محمد عبد الرحمن عبد الله السيد الششتاوي» that
 * is first 21.1 + ellipsis 8 + family 41.7 = 71 of label, and 149 of chip; four of those at 768 come to
 * 608 against a 592 scroller, so the strip scrolls 16px and the name stays whole.
 *
 * The band is a guard on both ends rather than a guess: 120 is the smallest chip that still holds a
 * readable name at all (chrome 78 + 42, one token and its family name), and past 200 a chip spends more
 * of a 768 tablet on chrome than on the name - the strip scrolls there instead of growing.
 */
export const CHIP_FLOOR_MIN = 120;
export const CHIP_FLOOR_MAX = 200;
/**
 * WHERE THE NAME STOPS BEING A NAME, and the only boundary between the truncated step and the glyph.
 *
 * 118 is chrome 86 plus 32 of label: the first token (21.1) + an ellipsis (8) and three pixels of slack,
 * which is the smallest label that still reads as the start of a name. Under that the chip has nothing to
 * say, so it shows its glyph instead of a sliver. Ten tabs in a 1264 strip sit at 118 and keep their
 * names; fourteen at 84 do not. It is stated rather than derived from the floor, because the floor moves
 * with the open set and this boundary must not: it is about what a chip can say at all.
 */
export const TRUNCATED_MIN_CHIP = 118;
/** One ellipsis in Cairo at 12px, measured on the frame: what a cut part paints on its own edge. */
export const ELLIPSIS_WIDTH = 8;
/**
 * THE PIXELS THE ARITHMETIC DOES NOT SEE. Measured on the 768 four-tab frame: a floor computed to the
 * exact sum (21.1 + 8 + 44) still painted the family name with an ellipsis of its own, because the
 * painted word is a couple of pixels wider than its box arithmetic at an Arabic word boundary. Four
 * pixels is what it took to make the family name whole on the frame; it is stated rather than folded in,
 * so the next person knows the floor carries slack on purpose.
 */
export const SHAPING_SLACK = 4;
/**
 * What a chip spends on everything that is not its label, MEASURED on the 768 four-tab frame rather than
 * added up from the classes: 12 of chip padding + 16 of route glyph + 6 of gap + 8 of gap + 44 of close
 * = 86. It was 78 when the close was 24 wide; the close is 44 at every width now, which is 20 more, and
 * a floor computed against the old number is a floor that misses by exactly the family name it promised.
 * The glyph STAYS at the truncated step - it is the only thing in the strip that says what KIND of tab
 * this is - so the width the name needs comes from the close on the inactive chips instead.
 */
export const CHIP_CHROME = 86;
/** What a collision's reference costs the row, measured on the pair frames: about 45px at text-2xs. */
export const HINT_WIDTH = 45;
export const CHIP_FLOOR = 72;

/**
 * A NAME IS THREE PARTS, and the middle is the one that may be cut.
 *
 * End truncation on an Arabic name keeps the given names and drops the family name - the only token
 * that tells two people apart. So the first token and the last token are drawn unshrinkable and the
 * middle takes the cut: «أحمد … الششتاوي», not «أحمد محمد عبد الرحم...». The last token gives way only
 * when it cannot fit beside the first, because then there is nothing else left to cut.
 */
const partsOf = (name: string): { first: string; middle: string; last: string } => {
  const words = name.trim().split(/\s+/);
  if (words.length === 1) return { first: words[0] ?? '', middle: '', last: '' };
  if (words.length === 2) return { first: words[0] ?? '', middle: '', last: words[1] ?? '' };
  return {
    first: words[0] ?? '',
    middle: words.slice(1, -1).join(' '),
    last: words[words.length - 1] ?? '',
  };
};

export function TabStrip({
  tabs,
  names = {},
  hints = {},
  activeId,
  onSelect,
  onClose,
  onNewTab,
  actions,
}: {
  tabs: readonly TabState[];
  /** The record name each href's page has published, if any. See tabLabel. */
  names?: Readonly<Record<string, string | null>>;
  /** The short fact that tells two same-named records apart, used only on a collision. */
  hints?: Readonly<Record<string, string | null>>;
  activeId: string | null;
  onSelect: (id: string) => void;
  onClose: (id: string, force?: boolean) => void;
  onNewTab?: () => void;
  /** Controls pinned at the strip's visual left, after the +. Refresh and text size live here. */
  actions?: React.ReactNode;
}) {
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  // WHAT EACH TAB READS, resolved once per render, and which of them collide. Two tabs with the same
  // name are told apart by their record's hint; one tab with that name is left alone.
  // A COLLISION IS TWO TABS WHOSE RECORDS READ THE SAME, which is a fact about the names, not about the
  // pixels: two records called «أحمد محمد» and «أحمد  محمد» render the same and must be told apart, and
  // one called «Ahmed» beside one called «ahmed» is the same collision in another script. Compared after
  // trimming, collapsing spaces and folding case.
  const labels = new Map<string, string>();
  for (const tab of tabs) labels.set(tab.id, tabLabel(tab, names[tab.href] ?? null));
  /**
   * THE COLLISION KEY IS WHAT THE TAB SHOWS, NOT WHAT THE RECORD HOLDS. Two records differing only in
   * the elided middle - «أحمد محمد الششتاوي» and «أحمد علي الششتاوي» - render the same words once the
   * middle is cut, and detecting on the full name gave neither a hint: two identical tabs with nothing
   * to tell them apart, the exact failure the hint exists to prevent, reintroduced by the truncation.
   * The key is therefore the visible skeleton: first token and family name, which is what a narrow chip
   * actually shows. It is deliberately conservative - a pair that differs only in the middle gets a hint
   * even when a wide chip would have shown the difference, because an unnecessary hint is harmless and
   * an ambiguous tab is not.
   */
  const collisionKey = (name: string) => {
    const { first, last } = partsOf(name);
    const skeleton = last ? `${first} ${last}` : first;
    return skeleton.trim().replace(/\s+/g, ' ').toLocaleLowerCase();
  };
  const collisions = new Set<string>();
  const seen = new Set<string>();
  for (const tab of tabs) {
    const full = names[tab.href];
    if (!full) continue;
    const key = collisionKey(full);
    if (seen.has(key)) collisions.add(collisionKey(full));
    seen.add(key);
  }
  // Re-key the labels map on the same normalized form so hintFor can ask the one question.
  for (const tab of tabs) {
    const full = names[tab.href];
    if (full) labels.set(tab.id, collisionKey(full));
  }
  // THE NAME AND THE DISAMBIGUATOR ARE DRAWN SEPARATELY, and that is the point: the name is the
  // part that may be cut, the hint is the part that must survive the cut. In one span the hint sat
  // after the name and was the first thing the ellipsis ate - at 768 with three tabs the box is 100px
  // and two same-named customers became identical again, which is the defect the hint exists for.
  const nameFor = (tab: TabState): string => tabLabel(tab, names[tab.href] ?? null);
  const hintFor = (tab: TabState): string | null => {
    const base = labels.get(tab.id) ?? '';
    return collisions.has(base) ? (hints[tab.href] ?? null) : null;
  };
  const labelFor = (tab: TabState): string => {
    const hint = hintFor(tab);
    return hint ? `${nameFor(tab)} · ${hint}` : nameFor(tab);
  };

  // THE FULL NAME, WITHOUT HOVER. The cut is an ellipsis now, which says "there is more" - and on a
  // tablet there is no hover to ask what. A press held on the chip for 450ms reveals the whole label
  // in a bubble; a tap (under that) still navigates, which is why the reveal waits rather than firing
  // on the press. It appears ONLY when the label is actually cut, measured at the press, so a chip
  // whose name fits never grows a bubble that says the same thing twice.
  /**
   * WHAT A PART WOULD PAINT, AND THE BOX IT PAINTS IN.
   *
   * The ink is the text's own rects - unclipped by any ancestor's overflow - with scrollWidth as the
   * floor, because a shrunk flex item reports its whole content there. The box is its client box, and a
   * zero-width box with ink in it counts as cut rather than as absent: that is the case a two-token name
   * produced, and the one that left the bubble unable to open for exactly the names that need it.
   */
  const partInk = (part: Element): number => {
    let ink = part.scrollWidth;
    const doc = part.ownerDocument;
    const range = doc?.createRange?.();
    // jsdom has a Range with no rects; a real browser has both. Either way the answer is the wider of
    // the two, so a missing measurement can only ever make the signal quieter, never louder - and the
    // row's own scrollWidth backstop is still behind it.
    if (range && typeof range.getClientRects === 'function') {
      range.selectNodeContents(part);
      for (const rect of Array.from(range.getClientRects())) ink = Math.max(ink, rect.width);
    }
    return ink;
  };
  /**
   * THE TEXT'S OWN WIDTH, WITHOUT THE BOX. scrollWidth is the right answer for "is this cut" and the
   * wrong one for "how wide does this need to be": a part that GROWS to fill its row - a one-token name
   * is one span with flex-1 - reports its box, so a floor computed from it chases its own layout. The
   * first version of this floor read 178 at 1440, which was simply the label's own width. The rects of
   * the text are the text, wherever the box has been stretched to.
   */
  const partTextInk = (part: Element): number => {
    const doc = part.ownerDocument;
    const range = doc?.createRange?.();
    if (!range || typeof range.getClientRects !== 'function') return 0;
    range.selectNodeContents(part);
    let ink = 0;
    for (const rect of Array.from(range.getClientRects())) ink = Math.max(ink, rect.width);
    return ink;
  };
  const partBox = (part: Element): number =>
    Math.max(part.clientWidth, part.getBoundingClientRect().width);

  /**
   * THE TOOLTIP IS ANCHORED ON THE INLINE-START EDGE, NOT ON THE LEFT ONE.
   *
   * It used to be positioned with `left` from the chip's `getBoundingClientRect().left`. That is a
   * physical edge, and this screen runs in Arabic: the chip's start edge is its RIGHT edge, so the
   * physical reading anchored the tooltip to the wrong side of the chip in the one direction the
   * pharmacy uses. `check:direction` refused it for the same reason, at ratchet 0.
   *
   * `inlineStartOf` converts a measured rect into a distance from the inline-start edge, which is
   * what `insetInlineStart` means: the left edge in LTR, the right edge in RTL. In LTR the number is
   * identical to before; in RTL the tooltip now starts where the chip starts instead of where it
   * ends.
   */
  const inlineStartOf = (rect: { left: number; right: number }): number =>
    typeof document !== 'undefined' && document.documentElement.dir === 'rtl'
      ? window.innerWidth - rect.right
      : rect.left;

  const [revealed, setRevealed] = useState<{
    id: string;
    text: string;
    inlineStart: number;
    blockStart: number;
  } | null>(null);
  const press = useRef<number | null>(null);
  /**
   * IS THE LABEL ACTUALLY CUT? The row itself never overflows now - the middle part absorbs the space -
   * so `scrollWidth > clientWidth` on the label answers no forever. The part that is cut is the part
   * that says so: a name part wider than its own box. That is the fact both routes hang off, so it is
   * measured once, here.
   */
  const labelIsCut = (label: Element | null): boolean => {
    if (!label) return false;
    // EVERY PART, AND ITS INK AGAINST ITS OWN BOX. Two earlier forms of this were silent for real
    // cuts: the row's own scrollWidth (the middle absorbs the overflow, so the row never overflows),
    // and then the middle part alone (a two-token name has no middle at all, so the family name could
    // run to the box edge with nothing firing). A part is cut when what it would paint is wider than
    // the box it paints in - including a part squeezed to zero, where any ink at all is a cut.
    const parts = label.querySelectorAll(
      '[data-tab-name-first], [data-tab-name-middle], [data-tab-name-last]',
    );
    for (const part of Array.from(parts)) {
      if (partInk(part) > partBox(part) + 1) return true;
    }
    // The row is the backstop for the case where no single part is the thing that clipped.
    return label.scrollWidth > label.clientWidth + 1;
  };
  const cancelPress = () => {
    if (press.current !== null) {
      window.clearTimeout(press.current);
      press.current = null;
    }
  };
  const startPress = (tab: TabState, el: HTMLElement) => {
    cancelPress();
    press.current = window.setTimeout(() => {
      press.current = null;
      const label = el.querySelector('[data-tab-label]');
      if (!labelIsCut(label)) return;
      const box = el.getBoundingClientRect();
      setRevealed({
        id: tab.id,
        text: labelFor(tab),
        inlineStart: Math.max(8, Math.min(inlineStartOf(box), window.innerWidth - 280)),
        blockStart: box.bottom + 6,
      });
    }, 450);
  };
  useEffect(() => () => cancelPress(), []);
  /**
   * HOW WIDE THE WIDEST OPEN NAME NEEDS TO BE.
   *
   * Measured off the parts themselves rather than guessed from the font: a part's scrollWidth is its
   * content width even when its box has been squeezed, so the number does not move with the chip's
   * width and the floor does not chase its own layout. Re-measured when the open set or a name
   * changes - a rename, a new record, a tab closed - so the floor follows the strip.
   */
  /**
   * WHICH PARTS ARE ACTUALLY CUT - one measurement, used by the mark and by the signal.
   *
   * The ellipsis used to be a class on every part that COULD be cut, and that made a part which merely
   * came within a sub-pixel of its box paint a mark over a word that fitted: the 768 four-tab frame
   * showed the family name with an ellipsis of its own while the row was right. So the mark is driven by
   * the same ink-against-box measurement the reveal hangs off, and a part with no cut is clipped flat.
   * One instrument, so the mark and the signal cannot disagree about the same part.
   */
  const [cutParts, setCutParts] = useState('');
  const cutKey = (tabId: string, part: string) => `|${tabId}:${part}|`;
  const isCutPart = (tabId: string, part: string) => cutParts.includes(cutKey(tabId, part));
  useLayoutEffect(() => {
    const next: string[] = [];
    for (const tab of tabs) {
      const label = tabRefs.current[tab.id]?.querySelector('[data-tab-label]');
      if (!label) continue;
      for (const part of Array.from(
        label.querySelectorAll(
          '[data-tab-name-first], [data-tab-name-middle], [data-tab-name-last]',
        ),
      ) as HTMLElement[]) {
        const key =
          part.dataset.tabNameFirst !== undefined
            ? 'first'
            : part.dataset.tabNameMiddle !== undefined
              ? 'middle'
              : 'last';
        if (partInk(part) > partBox(part) + 1) next.push(cutKey(tab.id, key));
      }
    }
    const joined = next.join('');
    setCutParts((current) => (current === joined ? current : joined));
  }, [tabs, names, hints, cutParts]);

  const [labelNeed, setLabelNeed] = useState(0);
  useLayoutEffect(() => {
    let widest = 0;
    for (const tab of tabs) {
      const label = tabRefs.current[tab.id]?.querySelector(
        '[data-tab-label]',
      ) as HTMLElement | null;
      if (!label) continue;
      const first = label.querySelector('[data-tab-name-first]') as HTMLElement | null;
      const middle = label.querySelector('[data-tab-name-middle]') as HTMLElement | null;
      const last = label.querySelector('[data-tab-name-last]') as HTMLElement | null;
      if (!first) continue;
      // The family name is the token that must survive; the middle is what gives way, so it is not
      // part of the need. A one-token name has nothing else to keep, so its first token is the need.
      const family = last ?? middle;
      // The family name's own CONTENT width - its leading nbsp included - is what has to fit; the first
      // token's TEXT width is what it costs. A one-token name has no family name to keep, so its own
      // text is the whole need.
      // TEXT, NOT BOX, ON BOTH ENDS: a part that grows reports its box in scrollWidth, so measuring the
      // family name that way made the floor chase the layout - it read 142 at 768 for a name that needs
      // 73, and the chip clamped to the top of the band for no reason.
      // THE REFERENCE IS MEASURED, NOT ASSUMED. It was the constant 45, and on the pair frame that was
      // half a pixel short: the family name came out 0.5px under its ink and painted a mark over a word
      // that fitted. The hint's own box is the number.
      // The hint is a SIBLING of the label inside the button, not a child of it - asking the label for
      // it returned null on every pair, so the pair floor came out at the plain need and the family name
      // was cut under a label the strip called full. Ask the chip.
      const hintEl = tabRefs.current[tab.id]?.querySelector(
        '[data-tab-hint]',
      ) as HTMLElement | null;
      const hintWidth = hintEl ? Math.ceil(hintEl.getBoundingClientRect().width) + 6 : 0;
      const need = family
        ? partTextInk(first) + ELLIPSIS_WIDTH + partTextInk(family) + SHAPING_SLACK + hintWidth
        : partTextInk(first) + hintWidth;
      if (need <= 0) continue;
      widest = Math.max(widest, need);
    }
    setLabelNeed((current) => (Math.abs(current - widest) < 1 ? current : widest));
  }, [tabs, names, hints]);

  // Where focus goes after a tab is closed. Closing the tab that has focus
  // unmounts the focused button, and the browser drops focus to the body — a
  // keyboard user then has to tab in from the top of the page to get back to the
  // strip. The neighbour is remembered before the close and focused after it.
  const focusAfterClose = useRef<string | null>(null);
  const fullscreen = useFullscreen();
  // Closing a tab that holds an unfinished sale asks first, in a dialog. His
  // decision of 17 Dec, after the resting frames - «التابات كويس بس مفيش علامة ×
  // الإغلاق التابة» - is that every chip carries a close, the active one
  // included, so the control that could discard a half-rung-up basket is one
  // click away on the tab being worked in. The question buys back the safety that
  // 0008 got by removing the control: a tab with items asks, a tab with nothing in
  // it closes on the first click because there is nothing to lose.
  const [pendingCloseId, setPendingCloseId] = useState<string | null>(null);
  useEffect(() => {
    // A question armed on one tab is never inherited by another: switching tabs
    // (or closing one) drops it. The dialog is modal, so this is the belt to its
    // braces - it keeps the state from outliving the thing it is about.
    setPendingCloseId(null);
  }, [activeId]);

  // HOW WIDE A CHIP MAY BE IS A FUNCTION OF THE SPACE IT HAS, not of how many chips there are.
  // Opening a tab and narrowing the window are the same event to this layout, so both go through
  // one measurement: the scrolling strip's own client width. A ResizeObserver on the strip rather
  // than a window listener, because the strip also changes width when the icon rail collapses, a
  // panel opens, or the text-size control changes every font on the page - none of which move the
  // window.
  const navRef = useRef<HTMLDivElement | null>(null);
  const plusRef = useRef<HTMLButtonElement | null>(null);
  const [navWidth, setNavWidth] = useState(0);
  useEffect(() => {
    const el = navRef.current;
    if (!el) return;
    const measure = () => setNavWidth(el.clientWidth);
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [tabs.length]);

  useEffect(() => {
    const target = focusAfterClose.current;
    if (!target) return;
    const node = tabRefs.current[target];
    if (node) {
      focusAfterClose.current = null;
      node.focus();
    }
  });

  // THE ACTIVE CHIP IS ALWAYS IN VIEW. scrollIntoView is not used: it scrolls ancestors too, and
  // this strip lives inside a shell that must not move. The arithmetic runs on the strip's own
  // scrollLeft, and RTL is the trap - in Chrome and Firefox scrollLeft runs 0 -> NEGATIVE in a
  // right-to-left scroller, so an LTR-written correction scrolls the wrong way in the only
  // language this product speaks. Convention assumed and asserted here: negative.
  useEffect(() => {
    const nav = navRef.current;
    const node = activeId ? tabRefs.current[activeId] : null;
    if (!nav || !node) return;
    // Two passes, because the first can run before the fonts and the + have settled: the strip's own
    // width is measured once, but a label that reflows after a font swap changes the chip's rect. The
    // second pass is on the next frame and is idempotent - a strip already in place does not move.
    const place = () => {
      const navRect = nav.getBoundingClientRect();
      // The CHIP, not the button inside it: the button sits 12px in from the chip's edge, so measuring
      // it left the chip's own border and padding underneath the sticky + (measured at 1440 with
      // fifteen tabs: chip 20..180, + over 84..116).
      const chipRect = (node.closest('[data-tab-chip]') ?? node).getBoundingClientRect();
      // The + is sticky at the reading end, so it covers the last 32px of the scrollport. The visible
      // window for a CHIP therefore stops where the + begins, or the chip scrolled into view ends up
      // underneath the button - measured at 1440 with fifteen tabs before this: the last chip sat at
      // -12..148 with the + painted over 84..116 of it.
      const plusInset = plusRef.current?.offsetWidth ?? 0;
      // Clipped at the reading start (the right edge in RTL): the chip's right is past the strip's.
      const clippedAtStart = chipRect.right - navRect.right;
      // Clipped at the reading end (the left edge in RTL), measured against the + rather than the edge.
      const clippedAtEnd = navRect.left + plusInset - chipRect.left;
      if (clippedAtStart > 0) nav.scrollLeft += clippedAtStart;
      else if (clippedAtEnd > 0) nav.scrollLeft -= clippedAtEnd;
    };
    place();
    const frame = requestAnimationFrame(place);
    return () => cancelAnimationFrame(frame);
  }, [activeId, navWidth, tabs.length]);

  if (tabs.length === 0) return null;
  if (fullscreen) return null;

  // Moving focus is not activating a tab. Every tab here is a route, so
  // activating on an arrow key would push a route on every keypress and remount
  // the screen under the cashier, with an open sale on it. The arrow keys only
  // move focus; Enter or Space on the focused tab activates it through the
  // button's own click, which is the same path a mouse click takes.
  const onTabKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>, id: string) => {
    const dir =
      (event.currentTarget.closest('[dir]')?.getAttribute('dir') as 'rtl' | 'ltr' | null) ?? 'rtl';
    const target = tabKeyTarget(tabs, id, event.key, dir);
    if (!target) return;
    event.preventDefault();
    const next = tabRefs.current[target];
    next?.focus();
    // A crowded strip scrolls, and focus that lands off-screen is focus the
    // operator cannot see. Keep the newly focused control in view; no layout
    // change, and nothing happens when the strip already fits.
    next?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
  };

  const plusWidth = plusRef.current?.offsetWidth || 36;
  const usable = Math.max(0, navWidth - plusWidth - GAP * tabs.length);
  const perTab = tabs.length > 0 ? Math.floor(usable / tabs.length) : CHIP_MAX;
  // Before the first measurement navWidth is 0, and 0 is not "no room" - it is "not measured yet".
  // Treating it as no room collapsed every chip to its dot on the first paint and left it there
  // wherever ResizeObserver does not exist (jsdom, an old webview). Unknown renders the widest chip.
  const measured = navWidth > 0;
  // Chrome's rule, which is what he asked for: tabs shrink as the count grows,
  // down to a floor where only the section dot and the close control remain, and
  // then the strip scrolls.
  // THREE STEPS, decided from the same perTab the width comes from:
  //   full      - the whole name, as it always was
  //   truncated - the name with an ellipsis on the trailing side, which is what a browser
  //               does to a narrow tab and what he asked for after the wall of icons
  //   icon      - the glyph and the close only
  // THE FLOOR IS THE CHROME PLUS A READABLE LABEL, not the chrome alone: a chip whose label cannot hold
  // three characters should have gone to its icon, and the strip scrolls before it gets there. CHIP_FLOOR
  // stays as the absolute floor for the icon state.
  // TWO FLOORS, BOTH STATED. A chip alone needs chrome 56 + a 64px label: 64 is the first token (21)
  // plus a whole family name (42), so the promise that the family name survives is kept by the floor
  // rather than only by the typical case. A chip in a COLLISION carries the reference inside its row,
  // so its floor is the same plus the hint's own ~45px: 165. Below either, the strip scrolls.
  //
  // THE FLOOR IS COMPUTED PER OPEN SET, not picked as a constant. `labelNeed` is the widest open
  // name's own first-token + ellipsis + family-name (+ the reference when that tab carries one),
  // measured off the rendered parts, so the floor is the width THIS strip needs to keep every family
  // name whole rather than the width a guess thought was enough. It is clamped to the band and the
  // strip scrolls past the top of it; below the bottom of it a family name that still does not fit
  // takes its own ellipsis, which is the next best thing to keeping it.
  // THE NEED WINS UP TO THE CHIP'S OWN MAXIMUM, and the 200 is where the strip starts scrolling rather
  // than where the promise is abandoned. A cap at 200 made the promise unkeepable for a name whose need
  // plus chrome is 209: the label came out 114 against a need of 123, the middle was squeezed to a zero
  // box, and a four-token name read as a two-token one with no mark on it. The need is a measurement, so
  // it sets the width; CHIP_MAX is the only ceiling, and past it a pathological name gets its ellipsis
  // like any other cut. 200 stays as the point past which the strip scrolls instead of the chip growing
  // to the per-tab share.
  const setFloor = Math.min(
    CHIP_MAX,
    Math.max(CHIP_FLOOR_MIN, labelNeed > 0 ? Math.ceil(labelNeed) + CHIP_CHROME : 0),
  );
  const fullMin = Math.max(LABEL_MIN, setFloor);
  const labelMode: 'full' | 'truncated' | 'icon' = !measured
    ? 'full'
    : perTab >= fullMin
      ? 'full'
      : perTab >= TRUNCATED_MIN_CHIP
        ? 'truncated'
        : 'icon';
  const labelHidden = labelMode === 'icon';
  /**
   * AT THE TRUNCATED STEP THE WIDTH COMES FROM THE CLOSE, NOT FROM THE GLYPH.
   *
   * The first version of the floor took the 22px from the route glyph. That was wrong: the glyph is the
   * only thing in the strip that says what KIND of tab this is - the dot marks active, not record - so a
   * customer chip and a fixed destination chip became the same shape, a cut word, a dot and a close, and
   * the strip stopped doing the one job it has at that width. The width comes from the always-on close
   * instead: at the truncated step an INACTIVE chip drops its x, which costs one activation to close a
   * tab you are not on and saves a misclick that is neither.
   */
  const labelTruncated = labelMode === 'truncated';
  // THE ICON STEP KEEPS ITS OWN SMALLER FLOOR. A glyph-and-close chip has no name to keep whole, so
  // charging it the whole set's label need would buy nothing but scrolling; it is the dot, the glyph
  // and the close, 72, and the strip scrolls from there.
  const chipWidth = !measured
    ? CHIP_MAX
    : labelMode === 'icon'
      ? CHIP_FLOOR
      : Math.min(CHIP_MAX, Math.max(setFloor, perTab));
  // The dot is our favicon: a chip collapsed to its section dot is still identifiable, one
  // collapsed to nothing is not. So the minimum IS the dot, and at the minimum the close control
  // shows on every chip - a row of dots with no visible × would leave no way to close anything.
  const atLimit = atTabLimit(tabs.length);

  return (
    // Route navigation, not an ARIA tablist: every item here is a URL, and the
    // shell renders no tabpanel for any of them, so the tabs pattern would be
    // half a pattern. A nav with aria-current="page" is what this actually is.
    //
    // These stay buttons, deliberately. A real anchor would let a modifier-click
    // open the route in another browser tab, where this window's in-memory sale
    // does not exist, and the cashier would land on an empty sale with no sign
    // that one was left behind. A button keeps activation in this window and in
    // this store. Every route control stays in the tab order; the arrow keys are
    // an enhancement on top of that, not the only way through.
    //
    // The box model is the one the strip already had: padding and text size on
    // the row, so the close control keeps its size and the strip its height.
    // The strip is two parts, and which one scrolls is a decision, not a side effect: the chips
    // scroll, the controls at the visual left do NOT. They are the two things an operator needs
    // most when the strip is crowded - revalidate, and make the labels readable - so they cannot
    // be the first thing that scrolls out of reach. The border and the height stay on this frame
    // so the active chip's -mb-px still merges into it.
    <>
      {/* Below md there is NO STRIP ROW. There used to be a compact chip here: the open
        document's name plus a +, in a 41px row of its own between the top bar and the
        page. Measured on the real catalogue at 390, that row pushed the page's own title
        and its first control 41px down the screen, and it repeated the name the page
        states again immediately below it - the same words twice in 40px. On a phone the
        hamburger is the way between screens and the page's H1 is the identity of the open
        document, so the row was chrome that bought a duplicate.

        The + went with it, deliberately: a control that opens a tab on a screen with no
        strip and no way to see or reach the other tabs is worse than no control. His own
        decision of 16 Dec is that the strip is a desktop control, and this restores it
        rather than departing from it. */}
      <div className="hidden shrink-0 items-end gap-1 border-b border-[var(--border)] bg-surface-2 px-3 pt-0 md:flex print:hidden">
        <nav
          aria-label={t('shell.tabs')}
          ref={navRef}
          data-tab-scroll=""
          data-tab-need={Math.round(labelNeed)}
          data-tab-floor={setFloor}
          // flex-1 stays, and so does the hole in the middle: his words of 17 Dec are
          // «اترك التكبير والتحديث أقصي اليسار» - leave the text-zoom and refresh controls
          // at the far left - so the strip is still two clusters and only the vertical
          // space above the chips changes in this patch.
          className="flex min-w-0 flex-1 items-end gap-0 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {tabs.map((tab, index) => {
            const selected = tab.id === activeId;
            // THE CLOSE AT THE TRUNCATED STEP: the active chip keeps it, an inactive one gives it up so
            // the width goes to the label and to the type glyph. Closing a tab you are not on costs one
            // activation first - a visible, learnable step against a misclick that is neither.
            const closeShown = !labelTruncated || selected;
            // The glyph the rail already uses to reach this route. Null for a route
            // no nav group claims.
            const routeIcon = iconOf(tab.href);
            // THE ICON WEARS ITS SECTION'S TONE - the same vocabulary the rail and the fallback
            // dot already teach, not a second palette for the strip. His words, 17 Dec: «خلي
            // الايقونات ملونة».
            //
            // One exception, measured rather than assumed: the tone no section claims is #cbd5e1
            // in the light theme, which is 1.42:1 on the strip's surface - fine for an 8px dot
            // that sits beside a letter, invisible for a 16px glyph. Those routes keep the muted
            // ink the strip already used. Every claimed tone clears 3:1 on both the strip and the
            // active chip's panel, in both themes, which is what a 16px graphic needs.
            const tone = toneOf(tab.href);
            const iconColor = tone === '--tab-tone-none' ? 'var(--text-muted)' : `var(${tone})`;
            // A browser draws the hairline between two INACTIVE tabs and never against
            // the active one. Both sides are decided here, once, rather than by a CSS
            // neighbour selector that cannot see the active flag.
            const previous = tabs[index - 1];
            const divider = index > 0 && !selected && previous?.id !== activeId;
            return (
              // A FRAGMENT IN A MAP CANNOT CARRY A KEY, SO THE KEY GOES ON A KEYED FRAGMENT. React printed
              // "Each child in a list should have a unique 'key' prop ... Check the render method of `TabStrip`"
              // in two test files, because this map returned a bare <> with the key on an inner div. The strip
              // reorders by design - that is what a tab strip is for - so a missing key is a reconciliation
              // defect, not a warning. Measured 25 Dec 2026 in the register's log, where it sat in stderr.
              <Fragment key={tab.id}>
                {divider && (
                  <span
                    aria-hidden="true"
                    data-tab-divider=""
                    className="my-1 w-px shrink-0 self-stretch bg-[var(--border)]"
                  />
                )}
                <div
                  data-tab-chip=""
                  // THE SOURCE STRING THE LABEL MUST COMPOSE, on the chip itself. A gate that compares
                  // the rendered label against the record's name needs both in one place, and the
                  // harness shoots frames without knowing which store a page published into.
                  data-tab-name={names[tab.href] ?? ''}
                  // gap-2, not gap-1: the close control is under 24px, and WCAG 2.2
                  // 2.5.8's spacing exception needs a 24px circle centred on it to
                  // clear its neighbour. 8px here keeps that true with the product's
                  // real fonts and with fallback fonts alike, at the same 37px height.
                  // His call: the tab is wider. It had no minimum, so it sized to its
                  // label and read as a chip - 105px for الرئيسية. 160px fits the
                  // section dot, the label up to 13 Arabic characters at 12px and the
                  // close control without truncating, and three of them still fit
                  // inside 768px. The label keeps its own 12rem ceiling for anything
                  // longer.
                  // The floor is inline, not a utility: min-w-[12rem] did not reach the
                  // built CSS even after a clean rebuild, and a width that can vanish
                  // from a scan is worse than no floor. 192px is 32px above the 160 he
                  // complained about twice.
                  title={labelFor(tab)}
                  data-tab-dot-only={labelHidden ? 'true' : undefined}
                  data-tab-label-mode={labelMode}
                  data-tab-active={selected ? 'true' : undefined}
                  style={{ width: chipWidth, flex: '0 0 auto', minWidth: 0 }}
                  className={cn(
                    // His screenshots, taken from Chrome: tabs sit ADJACENT with no gap,
                    // not as pills with margins, and an inactive tab is separated from
                    // its neighbour by a hairline rather than by space.
                    // `group` is the hover subject for an inactive chip's close: his rule of
                    // 17 Dec is that only the ACTIVE tab shows its x all the time, and the
                    // rest reveal it when the pointer moves over them.
                    // A BROWSER TAB, in his words of 17 Dec: «عايز تابات زي المتصفح».
                    // Contiguous - no gap, no margin, no border of its own - so the chips are
                    // segments of one band rather than pills with air around them. The
                    // separation is the divider above, never a border on the chip.
                    'group flex min-h-11 items-center overflow-hidden whitespace-nowrap text-xs md:h-[var(--strip-control-h)] md:min-h-0 md:py-0',
                    labelHidden ? 'justify-center gap-0.5 px-1' : 'gap-2 px-1.5',
                    // THE ACTIVE TAB IS CUT OUT OF THE PAGE: the content's own surface, its top
                    // corners rounded, and no bottom edge at all - it covers the strip's bottom
                    // rule with -mb-px instead of painting a border over it, which is what makes
                    // it read as part of the page below rather than a button sitting on top.
                    //
                    // ITS FILL AND ITS EDGE ARE TOKENS OF THEIR OWN, not --panel. --panel is the
                    // page's surface, and in the dark theme the page's surface against the strip was
                    // 1.02:1 - a selected tab you could only find by looking for it. --tab-active-surface
                    // is the step that reads as a surface on the strip, --tab-active-edge the boundary
                    // that clears 3:1 when the fill step is deliberately quiet. border-b-0 keeps the merge:
                    // the chip has no bottom edge, so the page below it still reads as the same surface.
                    selected
                      ? '-mb-px rounded-t-[8px] border border-b-0 border-[var(--tab-active-edge)] bg-[var(--tab-active-surface)] text-[var(--text)]'
                      : // An inactive tab recedes: the strip's own surface, no outline, no
                        // radius, no shadow. Only its label is quieter.
                        'text-[var(--text-muted)] hover:bg-[var(--panel)]/60',
                  )}
                >
                  <button
                    type="button"
                    data-tab={tab.href}
                    data-section={sectionOf(tab.href) ?? 'none'}
                    data-dirty={tab.dirty ? 'true' : undefined}
                    aria-current={selected ? 'page' : undefined}
                    ref={(node) => {
                      tabRefs.current[tab.id] = node;
                    }}
                    onClick={(event) => {
                      // A TAP ON THE ACTIVE TAB IS THE ROUTE A PHARMACIST WILL FIND. It used to be a
                      // no-op - the screen is already open - so nothing is taken away by giving it this
                      // job: tapping the chip you are already on opens the full label when it is cut,
                      // and taps it shut again. The held press stays as the second route, and neither
                      // is the long-press context menu that gesture already means elsewhere.
                      if (selected) {
                        const label = event.currentTarget.querySelector('[data-tab-label]');
                        if (labelIsCut(label)) {
                          setRevealed((current) =>
                            current?.id === tab.id
                              ? null
                              : {
                                  id: tab.id,
                                  text: labelFor(tab),
                                  inlineStart: Math.max(
                                    8,
                                    Math.min(
                                      inlineStartOf(event.currentTarget.getBoundingClientRect()),
                                      window.innerWidth - 280,
                                    ),
                                  ),
                                  blockStart:
                                    event.currentTarget.getBoundingClientRect().bottom + 6,
                                },
                          );
                          return;
                        }
                      }
                      onSelect(tab.id);
                    }}
                    onKeyDown={(event) => onTabKeyDown(event, tab.id)}
                    aria-label={labelFor(tab)}
                    onPointerDown={(event) => startPress(tab, event.currentTarget)}
                    onPointerUp={cancelPress}
                    onPointerLeave={cancelPress}
                    onPointerCancel={cancelPress}
                    onBlur={cancelPress}
                    // flex-1 min-w-0: the button takes whatever the chip has left after the
                    // close, so the label's own flex-1 has space to distribute and the close sits
                    // on the chip's TRAILING EDGE. Without it the button sized to its content and
                    // the x stayed glued to the name with the chip's trailing half dead - his
                    // words of 17 Dec, asking for the x to start from the other end.
                    // The old 13rem ceiling went with it: the chip's width is set inline, the label
                    // truncates, so a cap on the button only left dead space - measured at 8px of it
                    // on every chip wide enough to hit the cap, which is the same complaint in
                    // miniature.
                    //
                    // THE LABEL'S ARITHMETIC, measured at ten tabs on the app's 1264px strip: a
                    // 119px chip spends 16 on its own padding, 16 on the icon, 6 on the icon's gap,
                    // 8 on the gap to the close and 24 on the close, which left the label 49px -
                    // and the names it cut were cut by 1 to 8px: نقطة البيع needs 50, المرتجعات 52,
                    // المشتريات 53. The chip's padding is now 6 a side, so the label gets 53 and
                    // those three fit. The close stays 24 and its 8px separation stays 8: those are
                    // the touch contract, and reclaiming them would trade a cut name for a control
                    // a thumb cannot hit.
                    //
                    // gap-1.5, and the number behind it: with no gap inside this button the painted
                    // distance between the icon and the first glyph was 0.5px - the boxes touched
                    // and the two inks nearly overlapped, which is what he saw as «ايقونة لازقة في
                    // اسم التابة». The 8px gap-2 on the chip is between the button and the close,
                    // not between the icon and the name. 6px of box gap paints as 6.5px of ink at
                    // 16px and 12px, measured off the rendered pixels, and it costs the label 6px
                    // at the truncated step where the label box is 70px.
                    // THE FLOOR IS NOT DROPPED AT md ANY MORE. This button measured 220x19 at 768 and at
                    // 1440 - the widest control in the shell and the one a person presses to change
                    // screen - because md:min-h-0 cancelled min-h-11 the moment the strip appeared.
                    // The chip around it is --strip-control-h tall (the design system's control height),
                    // so the button fills it instead of shrinking to its own text.
                    className="flex min-h-11 min-w-0 flex-1 items-center gap-1.5 truncate rounded-[var(--radius-sm)] focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none"
                  >
                    {/* At the floor the tab carries the ROUTE'S OWN ICON - the same glyph
                  the rail uses to reach that screen - so the strip is readable in
                  the vocabulary the product already taught the cashier, and two
                  screens in one section stop looking identical. The section dot is
                  the fallback for a route with no icon, with the label's first
                  letter beside it. */}
                    {routeIcon ? (
                      // The screen's own glyph, 16px, on the leading side of the label - the
                      // browser's favicon slot. It used to appear only at the floor; a browser
                      // shows it at every width, and it is what lets two screens in one section
                      // be told apart by eye.
                      // The slot is declared, not inferred: this glyph is the tab's leading
                      // affordance, and the label is a SIBLING rendered by the button below rather
                      // than a child here - so the declaration is the attribute the IconSlot
                      // primitive sets, with the reason it is not the primitive itself.
                      <span
                        data-tab-icon={routeIcon}
                        data-icon-slot="start"
                        style={{ color: iconColor }}
                        className="inline-flex shrink-0"
                      >
                        <Icon name={routeIcon} size={16} />
                      </span>
                    ) : (
                      <>
                        <span
                          aria-hidden="true"
                          data-tab-tone={sectionOf(tab.href) ?? 'none'}
                          className="inline-block h-2 w-2 shrink-0 rounded-full align-middle"
                          style={{ backgroundColor: `var(${toneOf(tab.href)})` }}
                        />
                        {labelHidden && (
                          <span data-tab-initial="" aria-hidden className="text-2xs font-semibold">
                            {labelFor(tab).slice(0, 1)}
                          </span>
                        )}
                      </>
                    )}
                    {/* The label is a span so the dot state can collapse it without unmounting the
                  chip: the dot stays, the words go, and the title attribute still carries the
                  full name on hover. */}
                    <span
                      data-tab-label=""
                      // Start-aligned, not centred: the name begins at the glyph and stays there
                      // while the close travels to the far edge, and a truncated name puts its
                      // ellipsis on the trailing side, next to the close.
                      // THE ROW TAKES ITS DIRECTION FROM THE NAME, NOT FROM THE PAGE. An Arabic name in
                      // an RTL row lays out first-token-right, which is right; a Latin name in the same
                      // row laid out «MohamedAhmed» - both tokens reversed, and the space between two
                      // spans at an RTL boundary not painted. `dir="auto"` gives each name the direction
                      // its own first strong character asks for, and the parts are isolated so a mixed
                      // name does not reorder across them. The tab and the page must never disagree
                      // about a person's name.
                      dir="auto"
                      className={
                        labelHidden
                          ? 'sr-only'
                          : 'flex min-w-0 flex-1 items-baseline overflow-hidden whitespace-nowrap text-start'
                      }
                    >
                      {(() => {
                        const parts = partsOf(nameFor(tab));
                        // ONE TOKEN: it is the only thing to cut, so it carries the ellipsis itself.
                        if (!parts.middle && !parts.last) {
                          return (
                            <span
                              data-tab-name-first=""
                              className="min-w-0 flex-1 overflow-hidden text-ellipsis"
                            >
                              {parts.first}
                            </span>
                          );
                        }
                        // TWO OR MORE: the first token stays whole, the middle takes the cut, and the
                        // last gives way only once the middle is gone.
                        return (
                          <>
                            <span
                              data-tab-name-first=""
                              className="shrink-0"
                              style={{ unicodeBidi: 'isolate' }}
                            >
                              {parts.first}
                            </span>
                            {parts.middle && (
                              <span
                                data-tab-name-middle=""
                                // THE MIDDLE GIVES WAY FIRST, AND IT PAINTS ITS OWN CUT. flexShrink 999
                                // against the family name's 1 means the middle is spent before the
                                // family name loses a pixel, so the two marks are never both on screen
                                // side by side reading as one: the middle's ellipsis is alone while it
                                // is being cut, and the family name's own mark appears only once the
                                // middle is gone and the family name is the thing that no longer fits.
                                className="min-w-0 overflow-hidden"
                                style={{
                                  flex: '0 999 auto',
                                  unicodeBidi: 'isolate',
                                  // THE MARK HAS A RESERVED WIDTH, so the part that must show it cannot
                                  // be squeezed to a box too small to paint one. The floor measures this
                                  // 8px as part of the need, so the reservation and the arithmetic are
                                  // the same number: a cut row always has room for its mark.
                                  minWidth: ELLIPSIS_WIDTH,
                                  textOverflow: isCutPart(tab.id, 'middle') ? 'ellipsis' : 'clip',
                                }}
                              >
                                {'\u00a0'}
                                {parts.middle}
                              </span>
                            )}
                            {parts.last && (
                              <span
                                data-tab-name-last=""
                                // The family name is the last thing to give way and the only part
                                // besides the middle that may be cut - so it carries its own box and
                                // its own ellipsis. Without that box the row clipped it instead and
                                // «الششت» read as a whole surname with no mark saying otherwise.
                                className="min-w-0 shrink overflow-hidden"
                                // GROW, DO NOT SHRINK FIRST: the spare width goes to the family name, so
                                // its box is never exactly its content.
                                style={{
                                  flex: '1 1 auto',
                                  unicodeBidi: 'isolate',
                                  textOverflow: isCutPart(tab.id, 'last') ? 'ellipsis' : 'clip',
                                }}
                              >
                                {'\u00a0'}
                                {parts.last}
                              </span>
                            )}
                          </>
                        );
                      })()}
                    </span>
                    {hintFor(tab) && !labelHidden && (
                      <span
                        data-tab-hint=""
                        // shrink-0 and outside the truncating span: the one part of a collided label
                        // that is useless when cut is the part that tells the two apart. In brackets,
                        // because a bare separator beside a number in RTL lands on the wrong side of it
                        // and separates nothing - which is what the first version did.
                        className="shrink-0 text-2xs text-[var(--text-muted)] tabular-nums"
                      >
                        #{hintFor(tab)}
                      </span>
                    )}
                  </button>
                  {closeShown &&
                    (() => {
                      // EVERY chip carries a close, the active one included, at every width
                      // and on every pointer: no opacity classes, no hover gate, no
                      // `pointer-coarse` fallback to cover a hover gate. That reverses two
                      // earlier rules - 0008's "the strip never closes the tab you are
                      // working in", and the hover gating that replaced the always-visible
                      // control - on his word after he saw the resting frames. The safety
                      // those rules bought is bought back by the dialog below instead of by
                      // hiding the control.
                      const pending = pendingCloseId === tab.id;
                      return (
                        <button
                          type="button"
                          aria-label={t('shell.close_tab')}
                          // Kept for the harness probe that reads it: a tab awaiting its
                          // confirmation says so here, whether the question is drawn on the
                          // chip or in a dialog.
                          data-confirming={pending ? 'true' : undefined}
                          onClick={() => {
                            // The next tab, or the previous one when this is the last.
                            const index = tabs.findIndex((candidate) => candidate.id === tab.id);
                            const neighbour = tabs[index + 1] ?? tabs[index - 1] ?? null;
                            focusAfterClose.current = neighbour ? neighbour.id : null;
                            // A tab holding an unfinished sale asks first; an empty one closes
                            // on the first click, because there is nothing to lose.
                            if (tab.dirty) {
                              setPendingCloseId(tab.id);
                              return;
                            }
                            onClose(tab.id, false);
                          }}
                          data-tab-close=""
                          className={cn(
                            // 44px at the floor and 24 from md, which is the target it had
                            // before and never under the 24px minimum. A visible control on
                            // every chip does not change its size: the floor chip is 56px,
                            // the glyph is 16 and the target is 44, so both fit at the floor.
                            // 44px at the floor and 24 from md, which is the target it had
                            // before and never under the 24px minimum. A visible control on
                            // every chip does not change its size: the floor chip is 56px, the
                            // glyph is 16 and the target is 44, so both fit at the floor.
                            //
                            // THE GAP TO KNOW ABOUT: at md and up the control is 24px
                            // (`md:min-w-6`), and a 768px touch tablet draws the strip, so on
                            // that device the close is under the 44px touch minimum. It is not
                            // new and it is not this rule's doing - the 44px floor below md
                            // exists where the strip is hidden - but if the pilot runs on a
                            // touch panel at 768 this is the control that will feel wrong, and
                            // it is the first place to look.
                            // 44 AT EVERY WIDTH. It used to keep the floor below md only, so from md up it
                            // measured 24x16 - the comment that used to sit above this line even predicted
                            // it ("if the pilot runs on a touch panel at 768 this is the control that will
                            // feel wrong"), and a scorer confirmed it at both 768 and 1440. The strip's row
                            // is now --strip-control-h tall, so the 44 fits without growing the chip.
                            'min-h-11 min-w-11 px-1 text-[var(--text-faint)] hover:text-[var(--text)] focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none',
                            // THE ACTIVE TAB'S x IS ALWAYS VISIBLE, THE REST ON HOVER. His
                            // correction of 17 Dec, after the resting frames: «خليه ظاهر دايمة
                            // للتابة النشطة أما الباقي بلما يتحرك بالتابة بتاعته» - always for the
                            // active tab, the others when the pointer moves over them. That is
                            // Chrome's behaviour, and it is what replaces 0008's rule that no chip
                            // carried one. The pointer-coarse fallback stays for the inactive
                            // ones: `group-hover` compiles inside `@media (hover: hover)`, so
                            // without it a counter touchscreen would have no close on any tab it
                            // is not working in.
                            selected
                              ? ''
                              : 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100',
                            pending && 'font-semibold text-danger',
                          )}
                        >
                          <Icon name="close" size={16} />
                        </button>
                      );
                    })()}
                </div>
              </Fragment>
            );
          })}
          {/* THE + SITS BESIDE THE LAST CHIP AND STAYS ON SCREEN, and it takes both properties to say
          that. It is the scroller's own last child, so with one tab it is next to the chip instead of
          a thousand pixels away at the far edge; and it is sticky to the reading end of the
          scrollport, so at fifteen tabs it is still visible instead of pushed off with the chips.
          A sibling pinned outside the scroller satisfied the second and broke the first, which is the
          frame he looked at. Sticky is the only shape that is both.
          It carries the strip's own background because the chips scroll underneath it: a transparent
          sticky button would show a tab's text through its own face. */}
          {/* A new tab, in the strip's own component and its own tab order. It activates a new empty
          tab and shows the launcher there. The screen the operator was on stays open as an
          INACTIVE tab - nothing is closed - which is what keeps their place while the new tab
          takes the next screen. It does navigate; the reason that is safe is that the screen is
          still in the strip, not that they never left it. */}
          {/* The gallery's measurements, kept because the chain is the useful part: a '+' character sat
          -5.4px off centre; line-height alone made it -10.4px, because the taller line box made the
          button the tallest child of an items-end strip, so the STRIP grew and the glyph did not
          move; a 29px box brought it to -1.4px; and the last 0.4px was the button's own mb-px. An
          SVG's box is its ink, so centring the box centres the glyph at every size and every
          text-zoom step. The + and the chip's close come from the same icon set at the same size so
          the strip has one visual weight for its controls. */}
          {onNewTab && (
            <button
              type="button"
              ref={plusRef}
              data-tab-new=""
              data-tab-new-disabled={atLimit ? 'true' : undefined}
              // Disabled, not hidden: a vanished control makes people look for it, and a disabled one
              // says the limit was reached. It carries the reason, because a disabled control with no
              // reason is its own kind of lie.
              disabled={atLimit}
              aria-label={atLimit ? `${t('shell.new_tab')} (${MAX_TABS})` : t('shell.new_tab')}
              title={atLimit ? `${t('shell.tab_limit_reached')} (${MAX_TABS})` : t('shell.new_tab')}
              onClick={onNewTab}
              // The target is the design system's own control height at every width -
              // the md overrides dropped it to 32x29, under the minimum on the control
              // a cashier presses most. The token, not a literal, so the touch minimum
              // exists in one place. Sticky is untouched.
              // A browser's new-tab control: a flat square immediately after the last tab, no
              // border and no fill until the pointer is on it. It was a 44px boxed control,
              // which is a button; this is a tab-strip affordance.
              // BOTH SIDES READ THE TOKEN. It was 32 wide against the token's height, so the one
              // control that opens a tab measured 32x32 while the two beside it measured less -
              // three shapes for three controls that do the same job at the same size.
              className="sticky end-0 z-10 ms-0.5 flex h-[var(--strip-control-h)] w-[var(--strip-control-h)] shrink-0 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-[var(--panel)]/70 hover:text-[var(--text)] focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent"
            >
              <Icon name="plus" size={16} />
            </button>
          )}
        </nav>
        {/* Pinned OUTSIDE the scroller: refresh and text size at the visual left, where his 12:52am
          correction puts them. They never needed to sit beside the chips, and unlike the + they do
          not have to survive a crowded strip. */}
        <div
          className="flex h-[var(--strip-control-h)] shrink-0 items-center gap-1"
          data-tab-actions=""
        >
          {actions}
        </div>
      </div>
      {/* The question a tab with work in it gets before it closes. The app's own
        ConfirmDialog, not a second one: one dialog component, one dismiss rule.
        The message says what closing actually does - the basket is kept under the
        tab's key and comes back when the screen is opened again - because a
        warning that claimed the sale would be destroyed would be false, and a
        false warning teaches people to dismiss warnings. */}
      {revealed && (
        <span
          role="tooltip"
          data-tab-full-name=""
          style={{
            position: 'fixed',
            insetBlockStart: revealed.blockStart,
            insetInlineStart: revealed.inlineStart,
          }}
          className="z-50 max-w-xs rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--panel)] px-2 py-1 text-xs text-[var(--text)] shadow-lg"
        >
          {revealed.text}
        </span>
      )}
      <ConfirmDialog
        open={pendingCloseId !== null}
        onClose={() => setPendingCloseId(null)}
        onConfirm={() => {
          const id = pendingCloseId;
          setPendingCloseId(null);
          if (id) onClose(id, true);
        }}
        title={t('shell.close_tab_title')}
        message={t('shell.close_tab_holds_sale')}
        confirmLabel={t('shell.close_tab')}
        cancelLabel={t('common.cancel')}
      />
    </>
  );
}

export function TabBar() {
  const tabs = useTabs((s) => s.tabs);
  // Subscribed, not read once: a page publishes its record's name after its first read lands, and
  // the tab has to change in place when it does.
  const names = useTabs((s) => s.names);
  const hints = useTabs((s) => s.hints);
  const activeId = useTabs((s) => s.activeId);
  const closeTab = useTabs((s) => s.closeTab);
  const openTab = useTabs((s) => s.openTab);
  const pathname = usePathname();
  const router = useRouter();
  const navMode = useNavOpenMode();
  const hydrateNavPrefs = useNavPrefs((state) => state.hydrate);

  // The device's stored choice is read after mount, never during render: the
  // server has no localStorage, and reading it there would mismatch hydration.
  useEffect(() => {
    hydrateNavPrefs();
  }, [hydrateNavPrefs]);

  useEffect(() => {
    if (!pathname) return;
    // Plan item 6: the device chooses whether a navigation click opens a new
    // tab or takes over the current one. The mode is a dependency, so flipping
    // the setting applies to the next click without a reload.
    if (navMode === 'same-tab') replaceRouteTab(pathname);
    else openRouteTab(pathname);
  }, [pathname, navMode]);

  return (
    <TabStrip
      actions={<StripControls />}
      tabs={tabs}
      names={names}
      hints={hints}
      activeId={activeId}
      onSelect={(id) => selectTab(id, (href) => router.push(href))}
      onClose={(id, force) => {
        // Closing the ACTIVE tab now exists, so the route has to move with it:
        // otherwise the screen keeps showing a tab that is no longer in the strip,
        // and the route effect would open it again on the next navigation. The
        // neighbour the store will activate is the one to land on; with none left,
        // home.
        const before = useTabs.getState();
        const index = before.tabs.findIndex((tab) => tab.id === id);
        const wasActive = before.activeId === id;
        const remaining = before.tabs.filter((tab) => tab.id !== id);
        const neighbour = remaining[Math.max(0, index - 1)] ?? remaining[0] ?? null;
        closeTab(id, { force });
        if (wasActive) router.push(neighbour ? neighbour.href : '/');
      }}
      onNewTab={() => {
        // An EMPTY launcher tab, and it is named الرئيسية - his call at 12:41am, which reversed
        // the تبويب جديد label this was built with. allowMultiple is still what makes it a second
        // tab: the id is /#<n>, so the one-tab-per-screen rule does not swallow it. It activates
        // the new tab and pushes the launcher route - the operator leaves the screen they were on,
        // which is safe because that screen stays open as an inactive tab. Navigating from here
        // fills THIS tab, because its id starts with /#.
        //
        // The trade-off, written down because it will read as a bug to whoever meets it next: two
        // tabs with the same name and the same content cannot be told apart by eye, which is why
        // browsers label this New Tab. He chose الرئيسية knowing that; it is his word, not an
        // oversight here.
        openTab({ href: '/', titleKey: 'nav.home', allowMultiple: true });
        router.push('/');
      }}
    />
  );
}
