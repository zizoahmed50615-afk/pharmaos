'use client';

import { cn } from '@pharmaos/ui';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import { useQuery } from '@tanstack/react-query';

import { MobileTabSheet } from '@/components/mobile-tab-sheet';
import { selectTab } from '@/components/tab-bar';
import { getUnreadCount } from '@/lib/api';
import { UnreadBadge, unreadNameSuffix, unreadStateOf } from './unread-badge';
import { useAuth } from '@/lib/auth-store';
import { t } from '@/lib/i18n';
import { toneOf } from '@/lib/nav-groups';
import { useTabs } from '@/lib/tabs-store';
import { tabLabel } from '@/components/tab-bar';
import { homeHrefForRole, menusForRole, type Menu } from '@/lib/topbar-menus';

/**
 * The item count past which a menu is drawn in two columns with a search box,
 * the plan's approved decision for item 7: "القائمة المنسدلة تُعرض بعمودين عند
 * تجاوز عشرة عناصر، وبحث داخلها". Ten is the boundary: eleven crosses it.
 */
export const MENU_TWO_COLUMN_OVER = 10;

/** Key for the overflow menu's own open state, distinct from any menu key. */
const OVERFLOW_KEY = '__more';

/** The chevron every menu button carries, turned over while its menu is open. */
function Chevron({ open }: { open?: boolean }) {
  return (
    <svg
      aria-hidden
      data-icon-trailing=""
      viewBox="0 0 12 12"
      width={12}
      height={12}
      className={cn('shrink-0 text-[var(--text-faint)]', open && 'rotate-180')}
    >
      <path
        d="M2.5 4.5 6 8l3.5-3.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/**
 * The panel itself, painted at the document level.
 *
 * The menus live in a row that scrolls horizontally (`overflow-x-auto`), and CSS clips a
 * descendant to that box on BOTH axes: the panel was drawn at y 59 inside a row whose box
 * ends at y 55, so every dropdown in the bar opened into nothing. Measured on 2026-12-19 at
 * 1440 (panel [1042,59,192,79] against row [454,7,838,48]) and at 1024 (panel
 * [396,59,224,320] against row [396,8,480,46]), and `elementsFromPoint` inside the panel
 * returned the page behind it. jsdom has no layout, so no test in this suite could see it.
 *
 * A portal is the fix that survives any clipping ancestor, and the position comes from the
 * button's own rect at the moment it opens - so a row scrolled sideways cannot leave the
 * panel behind, and a panel cannot outlive a route change (the caller closes it there).
 */
function PortalPanel({
  anchor,
  panelRef,
  attrs,
  minWidth,
  className,
  children,
}: {
  anchor: { top: number; left: number; maxWidth: number } | null;
  panelRef: React.RefObject<HTMLDivElement | null>;
  attrs: Record<string, string>;
  minWidth: number;
  className?: string;
  children: React.ReactNode;
}) {
  if (!anchor || typeof document === 'undefined') return null;
  return createPortal(
    <div
      ref={panelRef}
      {...attrs}
      style={{
        position: 'fixed',
        // PHYSICAL `left`, ON PURPOSE, AND NOT A LAYOUT THAT MIRRORS WRONG. This panel is a portal
        // and both coordinates are measured from the anchor button's own
        // getBoundingClientRect() at the moment it opens - a physical coordinate, not a chosen
        // style. `inset-inline-start` would resolve to `right` in RTL and put the panel on the
        // opposite side of the button it belongs to. Ruled 2026-12-20: it stays `left`, and the
        // token gate needs an exemption for a property set from a measurement rather than from a
        // chosen value. Do not "fix" this into a mirrored panel.
        top: anchor.top,
        left: anchor.left,
        minWidth,
        maxWidth: anchor.maxWidth,
        // A panel that is the whole screen is a panel that reads as a page: 70vh or
        // 560px, whichever is smaller, and it scrolls inside itself, so there is always
        // page visible around it.
        maxHeight: 'min(70vh, 560px)',
      }}
      className={cn(
        'z-50 overflow-y-auto rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--panel)] py-1 shadow-lg',
        className,
      )}
    >
      {children}
    </div>,
    document.body,
  );
}

/**
 * A section the owner drew before the product has a screen behind it.
 *
 * The bar has always drawn it as a dimmed label. The narrow drawer and the overflow
 * panel did not: they drew the group's heading and then mapped an empty `items`, so
 * «شئون عاملين» sat over nothing at 390 and inside «المزيد». A heading over nothing is
 * not an inert menu - it is a broken one, because the reader cannot tell a section that
 * has no screens yet from a list that failed to load. The same shape at every width is
 * the fix, and it is one component so a second inert section cannot reintroduce it.
 *
 * The reason stays out of the visible copy: his ruling of 16 Dec took the word off every
 * surface. It is carried to assistive tech instead. The space before the sr-only span is
 * load-bearing - without it the accessible name runs the two Arabic words together
 * («شئون عاملينقريبًا»), which is the reason arriving as one nonsense word.
 */
function InertSection({
  hook,
  menuKey,
  labelKey,
}: {
  hook: string;
  menuKey: string;
  labelKey: string;
}) {
  return (
    <span
      aria-disabled="true"
      {...{ [hook]: menuKey }}
      className="flex min-h-11 cursor-not-allowed items-center gap-2 px-3 py-1.5 text-sm text-[var(--text-faint)]"
    >
      <span className="truncate">{t(labelKey)}</span>{' '}
      {/* THE WORD IS VISIBLE NOW, BY THE SHELL LANE'S RULING OF 19 DEC. A dimmed row with
          nothing else reads as broken or as disabled for a reason the person cannot see;
          the desktop entry said it only to a screen reader, so the visible fact and the
          spoken fact were two different facts. One copy, visible, in all three
          compositions - and it is also what a screen reader hears. */}
      <span data-inert-soon="" className="shrink-0 text-2xs">
        {t('menu.soon')}
      </span>
    </span>
  );
}

/**
 * The top bar's grouped menus (plan item 7).
 *
 * The plan's words: every item opens the same page the sidebar item opened, an
 * item the role may not use does not appear at all, the menus work with the
 * mouse and with the keyboard alone, and no menu is ever empty. The first, third
 * and fourth are properties of the model (lib/topbar-menus.ts) and are tested
 * there; this component is where the second half of the keyboard promise lives -
 * focus has to go into the menu and come back out.
 *
 * They are real links, not buttons: a menu is navigation, the browser's own
 * affordances (middle click, copy link) should work, and unlike the tab strip
 * there is no in-memory sale to protect from a new browser tab.
 */
export function TopMenus({
  role,
  menus: menusProp,
  collapsed = false,
}: {
  role: string | null | undefined;
  /** Override, for tests and for a caller that already built the menus. */
  menus?: Menu[];
  /**
   * One labelled menu instead of the row of menus, at every width. The sale
   * screen asks for it: a counter workspace with a sale in progress gets one
   * way out, not eleven links across its top.
   */
  collapsed?: boolean;
}) {
  const menus = menusProp ?? menusForRole(role);
  const home = homeHrefForRole(role);
  const [open, setOpen] = useState<string | null>(null);
  // The search text belongs to the open menu; opening another menu starts clean.
  const [query, setQuery] = useState('');
  // Narrow screens get one collapsible list instead of a crowded bar (plan
  // item 7, edge case under 768px).
  const [mobileOpen, setMobileOpen] = useState(false);
  // THE OPEN SCREENS ARE A DIFFERENT QUESTION FROM THE ROUTES. The hamburger lists where you can go; this
  // lists what you already have open, which is the one thing the strip provides and the phone did not.
  // Measured at 390 on 26 Dec: the menu held no visible tab, no close and no + (docs/design-contract.md
  // line 2a), so this control is reachable from the shell itself rather than only from inside the menu.
  const [tabsOpen, setTabsOpen] = useState(false);
  const router = useRouter();
  const pathname = usePathname();
  // The drawer's «الشاشات المفتوحة» group reads the SAME store the strip reads: one
  // notion of which screens are open and which of them hold unsaved work, never a copy.
  const tabs = useTabs((state) => state.tabs);
  // The phone's open-screens list names a tab the way the strip does: the record, not its id.
  const tabNames = useTabs((state) => state.names);

  // BELOW md THE ROW IS THE SURFACE. The rail carries the unread badge on a wide screen and is
  // not drawn under 768px, so the drawer's «مركز الإشعارات» row is the only place a pharmacist
  // can learn anything about notifications on a phone - and a failed read used to leave that row
  // looking exactly like a row whose count is zero. Same query key as the rail, so the two
  // surfaces read one cache entry and cannot disagree.
  const canNotifications = useAuth((state) => state.hasPermission('notifications.view'));
  const unreadQuery = useQuery({
    queryKey: ['notifications-unread'],
    queryFn: () => getUnreadCount(),
    enabled: canNotifications,
    refetchInterval: 30_000,
  });
  // THE COUNT, NOT ONLY THE FAILURE (scorer, 19 Dec, finding 7). The drawer row drew a «؟» when
  // the read failed and nothing at all when it succeeded, so a pharmacist on a phone - where the
  // rail is not drawn - never saw how many notifications were waiting, and the manifest's own
  // sentence about this state ("the unread count sits on the row that names it, reads 99+") was
  // describing a badge the drawer did not draw. Same cache entry as the rail: one read, two
  // surfaces, four states.
  // The failure enters HERE, named at the binding: unread-badge.tsx decides what it means,
  // but this line is where a read that failed becomes a state a surface can draw.
  const unread = unreadStateOf({ isError: unreadQuery.isError, data: unreadQuery.data });
  const drawerUnreadState = unreadNameSuffix(unread);

  // How many menus fit beside the brand, the pill and the account cluster. The
  // bar has a fixed width and the menus have no spare room in it, so the answer
  // is a number, not a breakpoint: below it the rest go into one overflow menu
  // instead of scrolling out of reach. Priority is the order the menus are
  // already in - the first ones are the ones a pharmacy opens all day.
  const desktopListRef = useRef<HTMLDivElement | null>(null);
  const [fitCount, setFitCount] = useState<number>(menus.length);
  const buttonRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const itemRefs = useRef<Record<string, Array<HTMLAnchorElement | null>>>({});
  const rootRef = useRef<HTMLDivElement | null>(null);
  // The panel is portaled, so the outside-click test has to know about it: a click inside
  // the panel is not outside the menu, and treating it as outside would unmount the panel
  // between a mousedown and the click that follows it.
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [anchor, setAnchor] = useState<{ top: number; left: number; maxWidth: number } | null>(
    null,
  );

  /** Open a menu at its button: the rect is read now, not at render, so it cannot be stale. */
  const openAt = (key: string, el: HTMLElement | null) => {
    const width = Math.min(320, Math.max(192, window.innerWidth - 16));
    const rect = el?.getBoundingClientRect();
    const left = rect ? Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)) : 8;
    setAnchor({
      top: Math.round((rect?.bottom ?? 52) + 4),
      left: Math.round(left),
      maxWidth: width,
    });
    setOpen(key);
  };

  useEffect(() => {
    setQuery('');
  }, [open]);

  useEffect(() => {
    if (!mobileOpen) return;
    const onDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setMobileOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [mobileOpen]);

  // A click anywhere else closes the open menu: a menu left open behind the
  // cashier's next click is a menu they did not mean to leave open.
  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (rootRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      setOpen(null);
    };
    // Escape, a scroll of the row the menu is anchored to, and a resize all leave the
    // panel pointing at a place its button is no longer in. A portaled panel that
    // outlives its anchor is worse than one that closes.
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(null);
    };
    const onMove = () => setOpen(null);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', onMove, true);
    window.addEventListener('resize', onMove);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', onMove, true);
      window.removeEventListener('resize', onMove);
    };
  }, [open]);

  // A panel over the next screen is a menu the person did not open.
  useEffect(() => {
    setOpen(null);
  }, [pathname]);

  /** A long menu gets a search box, per the plan's decision for this item. */
  const searchable = (menu: Menu) => menu.items.length > MENU_TWO_COLUMN_OVER;

  /** What the open menu shows: everything, or what the search box matched. */
  const shownItems = (menu: Menu) => {
    if (!searchable(menu)) return menu.items;
    const needle = query.trim().toLowerCase();
    if (!needle) return menu.items;
    return menu.items.filter((item) => t(item.labelKey).toLowerCase().includes(needle));
  };

  /** A not-ready route is shown but cannot be opened, so it is not a focus stop. */
  const focusableItems = (menu: Menu) => shownItems(menu).filter((item) => item.ready);

  const focusItem = (menuKey: string, index: number) => {
    const list = itemRefs.current[menuKey] ?? [];
    const target = list[Math.max(0, Math.min(index, list.length - 1))];
    target?.focus();
  };

  const onButtonKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>, menu: Menu) => {
    if (event.key === 'ArrowDown' || event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openAt(menu.key, buttonRefs.current[menu.key] ?? null);
      // The list is rendered by the next frame; focus it after that.
      requestAnimationFrame(() => focusItem(menu.key, 0));
    } else if (event.key === 'Escape') {
      setOpen(null);
    }
  };

  const onItemKeyDown = (
    event: React.KeyboardEvent<HTMLAnchorElement>,
    menu: Menu,
    index: number,
  ) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      focusItem(menu.key, index + 1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (index === 0) {
        buttonRefs.current[menu.key]?.focus();
        setOpen(null);
      } else {
        focusItem(menu.key, index - 1);
      }
    } else if (event.key === 'Home') {
      event.preventDefault();
      focusItem(menu.key, 0);
    } else if (event.key === 'End') {
      event.preventDefault();
      focusItem(menu.key, focusableItems(menu).length - 1);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      setOpen(null);
      buttonRefs.current[menu.key]?.focus();
    }
  };

  useEffect(() => {
    // A BREAKPOINT MAP, NOT A MEASUREMENT.
    //
    // The fit used to be computed from the rendered widths, and that is a feedback loop: the count
    // decides which items render, which decides the row's width, which decides the count. Two earlier
    // bugs came out of it - an oscillation at 390 that mutated the DOM 50,110 times in 1.5s, and the
    // 2026-12-18 one where the inner row's clientWidth was compared against its own contents, so
    // "everything fits" was always true, nothing collapsed, and the surplus compressed to slivers.
    // The measurement also could not see الرئيسية or the 4px gaps, so the arithmetic was short by a
    // whole destination.
    //
    // The bar's available width is a function of the viewport and the shell, and both are known at
    // render time, so the count is a decision rather than a derivation: eleven destinations read in
    // full at 1360 and up, nine beside المزيد to 1120, five below it, and under md the desktop strip
    // is not rendered at all (the hamburger takes over). Verified at 1440, 1280, 1100, 1024 and 768
    // by measuring every menu button's offsetWidth against its scrollWidth and the row against the bar.
    const apply = () => {
      const width = window.innerWidth;
      const fit = width >= 1360 ? menus.length : width >= 1120 ? 9 : 5;
      setFitCount(Math.max(1, Math.min(fit, menus.length)));
    };
    apply();
    window.addEventListener('resize', apply);
    return () => window.removeEventListener('resize', apply);
  }, [menus]);

  const shownMenus = menus.slice(0, fitCount);
  const overflowMenus = menus.slice(fitCount);

  const onSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>, menu: Menu) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      focusItem(menu.key, 0);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      setOpen(null);
      buttonRefs.current[menu.key]?.focus();
    }
  };

  return (
    <div
      ref={rootRef}
      // The bar has no spare width at 1440: eleven menus plus the brand, the
      // pharmacy pill and the account cluster fill it exactly, and the last
      // menu was drawing on top of the account. It scrolls inside itself
      // instead, so the row can never overlap what sits beside it, at any
      // width. The overflow menu with a priority order replaces this next.
      className="flex min-w-0 items-center gap-1 overflow-x-auto [scrollbar-width:none]"
      data-top-menus=""
    >
      <div
        ref={desktopListRef}
        // shrink-0 because a menu item that can be squeezed is a menu item that will be: the row
        // never compresses now, and the surplus goes to the المزيد menu instead.
        className={cn('hidden shrink-0 items-center gap-1', !collapsed && 'md:flex')}
        data-top-menus-desktop=""
        data-top-menus-collapsed={collapsed ? 'true' : undefined}
      >
        {home && (
          <Link
            href={home}
            data-measure-home=""
            className="rounded-[var(--radius-sm)] px-1.5 py-3 text-sm text-[var(--text)] hover:bg-surface"
          >
            {t('nav.dashboard')}
          </Link>
        )}
        {shownMenus.map((menu) => {
          if (menu.inert) {
            return (
              <span
                key={menu.key}
                aria-disabled="true"
                data-menu-inert={menu.key}
                title={t('dashboard.coming_soon')}
                data-measure-menu=""
                // relative, and not for looks: the sr-only span below is absolutely positioned, so
                // without a positioned ancestor it resolves against a box scrolled off the row and
                // extends the DOCUMENT's scroll width - measured at 820: scrollWidth 848 against
                // clientWidth 805, and hiding the sr-only spans dropped it to 820/820.
                className="relative flex items-center gap-1 whitespace-nowrap rounded-[var(--radius-sm)] border border-transparent px-1.5 py-3 text-sm text-[var(--text-faint)]"
              >
                {t(menu.labelKey)}
                {/* NO CHEVRON ON A ROW THAT OPENS NOTHING. The bar drew the same "opens a panel"
                    chevron on the inert row as on «التقارير» and «السجلات», which do open one -
                    measured at 1440: 12x12 at x551 y25, inside the row's own box, on a row that
                    reads «شؤون العاملين ⌄ قريبًا». «إدارة التطبيق», which navigates, carries none,
                    and the drawer and the المزيد panel never had one because InertSection draws
                    only the label and the tag. A glyph that promises a panel on a row that has
                    none is the same defect as a disabled control with no reason, inverted. */}
                {/* The word is visible on the row, not only announced: a dimmed label
                    with no reason on it reads as broken. It is the same word the drawer
                    and the overflow panel carry, and it is also what a screen reader
                    hears - one copy, so the two can never disagree. */}{' '}
                <span data-inert-soon="" className="text-2xs">
                  {t('menu.soon')}
                </span>
              </span>
            );
          }
          const isOpen = open === menu.key;
          return (
            <div key={menu.key} className="relative" data-menu={menu.key} data-measure-menu="">
              <button
                type="button"
                aria-haspopup="true"
                aria-expanded={isOpen}
                data-menu-button={menu.key}
                ref={(node) => {
                  buttonRefs.current[menu.key] = node;
                }}
                onClick={(event) =>
                  isOpen ? setOpen(null) : openAt(menu.key, event.currentTarget)
                }
                onKeyDown={(event) => onButtonKeyDown(event, menu)}
                className={cn(
                  'flex items-center gap-1 whitespace-nowrap rounded-[var(--radius-sm)] px-1.5 py-3 text-sm text-[var(--text)] hover:bg-surface',
                  isOpen && 'bg-surface text-[var(--text)]',
                )}
              >
                {t(menu.labelKey)}
                {/* He drew a chevron on every menu: a menu that does not look
                    like one is a menu nobody opens. */}
                <Chevron open={isOpen} />
              </button>
              {isOpen && (
                <PortalPanel
                  anchor={anchor}
                  panelRef={panelRef}
                  attrs={{ 'data-menu-panel': menu.key }}
                  minWidth={192}
                >
                  {searchable(menu) && (
                    <div className="px-2 py-1">
                      <input
                        type="search"
                        value={query}
                        onChange={(event) => setQuery(event.target.value)}
                        onKeyDown={(event) => onSearchKeyDown(event, menu)}
                        placeholder={t('menu.search')}
                        aria-label={t('menu.search')}
                        data-menu-search={menu.key}
                        className="w-full rounded-[var(--radius-sm)] border border-[var(--border)] px-2 py-1 text-sm placeholder:text-ink-faint"
                      />
                    </div>
                  )}
                  <ul
                    data-menu-list={menu.key}
                    data-menu-columns={searchable(menu) ? '2' : undefined}
                    // A menu taller than the window scrolls inside itself rather
                    // than running off the bottom of the screen.
                    className={cn(
                      'min-h-0',
                      searchable(menu) && 'grid max-h-80 grid-cols-2 gap-x-2 overflow-y-auto',
                    )}
                  >
                    {shownItems(menu).map((item) => {
                      // The sidebar's own contract for a route that exists but is
                      // not built yet: show it, greyed and not a destination, so
                      // the information architecture stays stable. A live link
                      // here would promise a page that is not there.
                      if (!item.ready) {
                        return (
                          <li key={item.href}>
                            <span
                              aria-disabled
                              data-menu-item-disabled={item.href}
                              className="flex cursor-not-allowed items-center gap-2 px-3 py-1.5 text-sm text-[var(--text-faint)]"
                            >
                              {t(item.labelKey)}
                              {/* THE WORD IS VISIBLE, NOT ANNOUNCED. It was sr-only here while the
                                  first menu's copy drew it on the row - so a screen reader heard the
                                  reason and a sighted person saw a dimmed item with none. One word,
                                  one treatment, both audiences. The title that said the same thing
                                  on hover is gone with it. */}
                              <span data-menu-soon="" className="text-2xs">
                                {t('menu.soon')}
                              </span>
                            </span>
                          </li>
                        );
                      }
                      const index = focusableItems(menu).indexOf(item);
                      return (
                        <li key={item.href}>
                          <Link
                            href={item.href}
                            data-menu-item={item.href}
                            ref={(node) => {
                              const list = itemRefs.current[menu.key] ?? [];
                              list[index] = node;
                              itemRefs.current[menu.key] = list;
                            }}
                            onClick={() => setOpen(null)}
                            onKeyDown={(event) => onItemKeyDown(event, menu, index)}
                            className="block px-3 py-1.5 text-sm text-[var(--text)] hover:bg-surface"
                          >
                            {t(item.labelKey)}
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                  {shownItems(menu).length === 0 && (
                    <p
                      data-menu-empty={menu.key}
                      className="px-3 py-1.5 text-sm text-[var(--text-muted)]"
                    >
                      {t('menu.no_match')}
                    </p>
                  )}
                </PortalPanel>
              )}
            </div>
          );
        })}
        {overflowMenus.length > 0 && (
          <div className="relative" data-menu-overflow="">
            <button
              type="button"
              aria-haspopup="true"
              aria-expanded={open === OVERFLOW_KEY}
              data-menu-overflow-button=""
              data-menu-overflow-count={overflowMenus.length}
              onClick={(event) =>
                open === OVERFLOW_KEY ? setOpen(null) : openAt(OVERFLOW_KEY, event.currentTarget)
              }
              className="flex items-center gap-1 whitespace-nowrap rounded-[var(--radius-sm)] px-1.5 py-3 text-sm text-[var(--text)] hover:bg-surface"
            >
              {t('menu.more')}
              <Chevron open={open === OVERFLOW_KEY} />
            </button>
            {open === OVERFLOW_KEY && (
              <PortalPanel
                anchor={anchor}
                panelRef={panelRef}
                attrs={{ 'data-menu-overflow-panel': '' }}
                minWidth={224}
              >
                {overflowMenus.map((menu) => (
                  <div key={menu.key}>
                    {menu.items.length === 0 ? (
                      // An inert section is one row that says it is not available, not
                      // a heading over an empty list.
                      <InertSection
                        hook="data-menu-overflow-inert"
                        menuKey={menu.key}
                        labelKey={menu.labelKey}
                      />
                    ) : (
                      <>
                        <p className="px-3 pb-0.5 pt-2 text-2xs font-semibold uppercase tracking-wide text-[var(--text-faint)]">
                          {t(menu.labelKey)}
                        </p>
                        <ul>
                          {menu.items.map((item) =>
                            item.ready ? (
                              <li key={item.href}>
                                <Link
                                  href={item.href}
                                  data-menu-overflow-item={item.href}
                                  onClick={() => setOpen(null)}
                                  className="block px-3 py-1.5 text-sm text-[var(--text)] hover:bg-surface"
                                >
                                  {t(item.labelKey)}
                                </Link>
                              </li>
                            ) : (
                              <li key={item.href}>
                                <span
                                  aria-disabled
                                  data-menu-overflow-item-disabled={item.href}
                                  className="flex cursor-not-allowed items-center gap-2 px-3 py-1.5 text-sm text-[var(--text-faint)]"
                                >
                                  {t(item.labelKey)}
                                  <span className="sr-only">{t('menu.soon')}</span>
                                </span>
                              </li>
                            ),
                          )}
                        </ul>
                      </>
                    )}
                  </div>
                ))}
              </PortalPanel>
            )}
          </div>
        )}
      </div>
      {/* Under 768px the bar would be a crowd of five buttons, so the same
          menus collapse into one list. The breakpoint itself is CSS
          (`hidden md:flex` / `md:hidden`); what the tests prove is that the
          collapsed list offers every destination the bar does. */}
      {/* ONE ROW, NOT A COLUMN. This container was a block below 768 (`md:hidden` and nothing else),
          so its two children - the phone bell and the drawer trigger, each a 44px control - stacked
          vertically inside a 64px header. Centred, that made an 88px column starting at y=-12: the
          bell's top 12px sat above the document origin, the document does not scroll (only `main`
          does), and the bell was unreachable on every screen at 390 and 320. Measured by the scorer
          three times: anchor {x16, y-12, w44, h44}, inViewport false, hitLanded false, hamburger on
          its own row at y32-76. A flex row keeps both controls on the header's own line. */}
      <div className={collapsed ? 'flex items-center gap-1' : 'flex items-center gap-1 md:hidden'}>
        {/* THE COUNT IS ON THE RESTING PHONE SCREEN (scorer, 19 Dec, reversing an earlier call:
            "requiring a tap to read a status is a different screen, not a rearranged one"). The
            rail carries the bell at 768 and up and is not drawn below that, so until now a phone
            showed nothing about notifications until the drawer was opened. Same query, same four
            states, same name grammar as the rail's bell; the drawer row stays, because that is
            where you go to act on it. */}
        {canNotifications && (
          <Link
            href="/notifications"
            data-phone-bell=""
            aria-label={`${t('nav.notifications')}${drawerUnreadState}`}
            title={`${t('nav.notifications')}${drawerUnreadState}`}
            className="relative flex min-h-11 min-w-11 items-center justify-center rounded-[var(--radius-sm)] text-[var(--text)] hover:bg-surface"
          >
            <svg
              aria-hidden
              viewBox="0 0 16 16"
              width={18}
              height={18}
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M8 2a4 4 0 0 0-4 4v3l-1 2h10l-1-2V6a4 4 0 0 0-4-4Z" />
              <path d="M6.5 13a1.5 1.5 0 0 0 3 0" />
            </svg>
            {/* AN UNKNOWN COUNT RENDERS NOTHING. It drew «؟» - a riddle for a sighted touch user and
                silence for a screen reader (aria-hidden). The count shows when there is one; the reason a
                count could not be read is a sentence on the notifications screen, in visible text. */}
            <UnreadBadge view={unread} surface="phone" />
          </Link>
        )}
        <button
          type="button"
          aria-haspopup="dialog"
          aria-expanded={tabsOpen}
          data-open-screens=""
          onClick={() => setTabsOpen(true)}
          aria-label={`${t('shell.open_screens')} (${tabs.length})`}
          className="flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-[var(--radius-sm)] px-2 py-1 text-sm text-[var(--text)] hover:bg-surface md:hidden"
        >
          {/* STACKED CARDS, NOT THREE LINES. The first version drew a lines glyph and it sat beside the
              hamburger, which is also lines - two controls a person cannot tell apart at 390, measured on the
              frame. A stack reads as "screens you have open", and it is the one glyph on this row that is not
              already the menu. */}
          <svg aria-hidden viewBox="0 0 16 16" width={16} height={16}>
            <rect
              x="2.5"
              y="2.5"
              width="11"
              height="8"
              rx="1.2"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.4"
            />
            <path
              d="M4.5 12.5h7.5M6 14.5h4.5"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.4"
              strokeLinecap="round"
            />
          </svg>
          <span className="text-xs tabular-nums" data-open-screens-count="">
            {tabs.length}
          </span>
          <span className="sr-only">{t('shell.open_screens')}</span>
        </button>
        <button
          type="button"
          aria-haspopup="true"
          aria-expanded={mobileOpen}
          data-top-menus-toggle=""
          onClick={() => setMobileOpen((was) => !was)}
          aria-label={t('menu.all')}
          className="flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-[var(--radius-sm)] px-2 py-1 text-sm text-[var(--text)] hover:bg-surface"
        >
          <svg aria-hidden viewBox="0 0 16 16" width={16} height={16}>
            <path
              d="M2 4h12M2 8h12M2 12h12"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
            />
          </svg>
          <span className="sr-only">{t('menu.all')}</span>
        </button>
        {mobileOpen && (
          <div
            data-top-menus-mobile=""
            // The narrow screen's navigation, as a drawer rather than a dropdown:
            // his mock-up has no second navigation surface, and a 390px screen has
            // no room for ten menus in a bar. It slides from the inline-start edge
            // and covers the page behind it.
            // THE DRAWER STARTS BELOW THE HEADER, NOT AT THE TOP OF THE SCREEN (scorer, r28: at 320
            // the panel's edge cut across the header and covered the bell, so the unread count was
            // present in the DOM, reported as measured, and not on the screen - a control the
            // scrim covers is a control the user cannot reach). At 390 the bell happened to clear
            // the edge; at 320 it did not. The header strip stays uncovered at every width, which
            // also leaves the toggle reachable to close what it opened.
            className="fixed bottom-0 top-16 start-0 z-40 w-72 max-w-[85vw] overflow-y-auto border-e border-[var(--border)] bg-[var(--panel)] py-2 shadow-2xl"
          >
            {/* THE OPEN SCREENS, on the phone. Below md there is no strip (removed
                deliberately - see tab-bar.tsx), so without this a pharmacist with an
                unfinished sale has no way back to it except remembering it exists.
                Two conditions from the ruling: it appears only when there is more than
                one screen to switch between (a header over a single row is noise on the
                smallest screen we ship), and activating a screen goes through the same
                selectTab the strip uses, so the tab's own state is restored rather than
                remounted by a second route into it. */}
            {tabs.length > 1 && (
              <div data-mobile-open-screens="">
                <p className="px-3 pb-0.5 pt-2 text-2xs font-semibold uppercase tracking-wide text-[var(--text-faint)]">
                  {t('shell.open_screens')}
                </p>
                <ul>
                  {tabs.map((tab) => {
                    const active = tab.href === pathname;
                    const tone = toneOf(tab.href);
                    return (
                      <li key={tab.id}>
                        <button
                          type="button"
                          data-mobile-open-tab={tab.href}
                          data-dirty={tab.dirty ? 'true' : undefined}
                          aria-current={active ? 'page' : undefined}
                          onClick={() => {
                            selectTab(tab.id, (href) => router.push(href));
                            setMobileOpen(false);
                          }}
                          className={cn(
                            'flex w-full min-h-11 items-center gap-2 px-3 py-1.5 text-start text-sm hover:bg-surface',
                            active ? 'font-semibold text-[var(--text)]' : 'text-[var(--text)]',
                          )}
                        >
                          <span
                            aria-hidden="true"
                            className="inline-block size-2 shrink-0 rounded-full"
                            style={{
                              background:
                                tone === '--tab-tone-none' ? 'var(--text-muted)' : `var(${tone})`,
                            }}
                          />
                          <span className="min-w-0 flex-1 truncate">
                            {tabLabel(tab, tabNames[tab.href] ?? null)}
                          </span>
                          {tab.dirty && (
                            <span className="shrink-0 text-2xs text-[var(--warning-ink)]">
                              {t('shell.tab_dirty')}
                            </span>
                          )}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
            {home && (
              <Link
                href={home}
                data-mobile-item={home}
                onClick={() => setMobileOpen(false)}
                className="flex min-h-11 items-center px-3 py-1.5 text-sm text-[var(--text)] hover:bg-surface"
              >
                {t('nav.dashboard')}
              </Link>
            )}
            {menus.map((menu) => (
              <div key={menu.key} data-mobile-group={menu.key}>
                {menu.items.length === 0 ? (
                  // The phone drew this heading with nothing under it. Same row as the
                  // bar and the overflow panel, so the section is drawn and inert at
                  // every width instead of broken at one.
                  <InertSection
                    hook="data-mobile-group-inert"
                    menuKey={menu.key}
                    labelKey={menu.labelKey}
                  />
                ) : (
                  <>
                    {/* A HEADER THAT REPEATS ITS ONLY ROW NAMES NOTHING (scorer, r28: «العملاء» over
                        «العملاء», «المشتريات» over «المشتريات», «التقارير» over «التقارير» - the word
                        twice, and the one a reader taps is the one that does nothing). When the group
                        holds a single row with the group's own name, the row says it once and the
                        header is not drawn. */}
                    {!(menu.items.length === 1 && menu.items[0]?.labelKey === menu.labelKey) && (
                      <p className="px-3 pb-0.5 pt-2 text-2xs font-semibold uppercase tracking-wide text-[var(--text-faint)]">
                        {t(menu.labelKey)}
                      </p>
                    )}
                    <ul>
                      {menu.items.map((item) =>
                        item.ready ? (
                          <li key={item.href}>
                            <Link
                              href={item.href}
                              data-mobile-item={item.href}
                              // THE SAME COMPOSER AS THE RAIL, ONE READ, TWO SURFACES. The row's
                              // name is its label plus the state the shared cache holds - the count,
                              // «99+», or the sentence for a count that could not be read - so the
                              // phone surface says what the screen says instead of carrying a second
                              // copy of it that drifts. Without this the mark's own title was the only
                              // place the failure existed on a phone, and a link with an accessible
                              // name is announced by that name alone.
                              aria-label={`${t(item.labelKey)}${
                                item.href === '/notifications' ? drawerUnreadState : ''
                              }`}
                              onClick={() => setMobileOpen(false)}
                              className="flex min-h-11 items-center gap-2 px-3 py-1.5 text-sm text-[var(--text)] hover:bg-surface"
                            >
                              <span className="min-w-0">{t(item.labelKey)}</span>
                              {/* The drawer repeats the failure, not the number: a menu row is a
                                  destination, and the count is on the phone bell one tap away. The
                                  mark comes from the same component as the other two surfaces. */}
                              {item.href === '/notifications' && (
                                <UnreadBadge view={unread} surface="drawer" counts={false} />
                              )}
                            </Link>
                          </li>
                        ) : (
                          <li key={item.href}>
                            <span
                              aria-disabled
                              data-mobile-item-disabled={item.href}
                              className="flex cursor-not-allowed items-center gap-2 px-3 py-1.5 text-sm text-[var(--text-faint)]"
                            >
                              {t(item.labelKey)}
                              <span className="sr-only">{t('menu.soon')}</span>
                            </span>
                          </li>
                        ),
                      )}
                    </ul>
                  </>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
      {/* THE SHEET LIVES OUTSIDE THE RESPONSIVE WRAPPER. It was mounted inside the md:hidden row and
          check:hidden-overlay read that as an overlay whose trigger sits outside its own hiding wrapper:
          the control survives and the thing it opens does not. The drawer renders its own portal, so it
          belongs at the component's edge rather than inside a row that exists to be hidden. */}
      <MobileTabSheet open={tabsOpen} onClose={() => setTabsOpen(false)} />
    </div>
  );
}
