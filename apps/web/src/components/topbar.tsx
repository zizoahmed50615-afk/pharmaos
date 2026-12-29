'use client';

import { ConfirmDialog, Icon } from '@pharmaos/ui';
import { useQueries, useQuery } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useEffect, useRef, useState } from 'react';

import { BrandLockup } from '@/components/brand';
import { StateDot } from '@/components/state-dot';
import { TopMenus } from '@/components/top-menus';
import { renderAlertTemplate } from '@/lib/alert-message';
import {
  getSettings,
  listInventoryBranches,
  listNotifications,
  logout as apiLogout,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { t, tOr } from '@/lib/i18n';
import { readStoredBranchName, writeStoredBranchName } from '@/lib/selected-branch';
import { useDesktopBridge, WindowControls } from '@/components/window-controls';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { useOnline } from '@/lib/use-online';

/** Polls every branch's newest rows and fires an OS toast (Notification API —
 * native on the Electron desktop shell, permission-gated in browsers) for NEW
 * desktop-channel rows. One feed per branch: desktop rows are branch-scoped
 * (the list endpoint requires a branch_id), so watching only one branch would
 * silently drop the others'. The limit rides the endpoint's 100-row cap so a
 * first-evaluation alert burst never outgrows the window between polls. First
 * load only seeds the seen-set: history never replays as toasts. */
function useDesktopToasts(branchIds: string[], enabled: boolean) {
  const seenIds = useRef<Set<string> | null>(null);
  const feeds = useQueries({
    queries: branchIds.map((branchId) => ({
      queryKey: ['notifications-desktop-feed', branchId],
      queryFn: () => listNotifications({ branchId, channel: 'desktop', limit: 100 }),
      enabled,
      refetchInterval: 30_000,
    })),
  });
  // Changed only when a feed fetch actually lands — not on every render.
  const feedStamp = feeds.map((feed) => feed.dataUpdatedAt).join(',');

  useEffect(() => {
    if (!enabled || typeof window === 'undefined' || typeof Notification === 'undefined') return;
    const rows = feeds
      .flatMap((feed) => feed.data?.notifications ?? [])
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    if (seenIds.current === null) {
      seenIds.current = new Set(rows.map((r) => r.id));
      return;
    }
    for (const row of rows) {
      if (seenIds.current.has(row.id) || row.channel !== 'desktop') continue;
      seenIds.current.add(row.id);
      // The same renderer the alert banner uses: an OS toast is the same message on
      // another surface, and a diagnostic param must not be printed here either.
      const body = renderAlertTemplate(t(row.body_key), row.params);
      if (Notification.permission === 'granted') {
        new Notification(t(row.title_key), { body });
      }
    }
    // `feeds` is captured fresh on each render; feedStamp changes only when a fetch lands, so this
    // effect runs per poll rather than per render. `feeds` itself cannot be the dependency:
    // useQueries builds that array on every render, so listing it runs the loop above every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- per poll, not per render
  }, [feedStamp, enabled]);
}

/**
 * The top bar, as he drew it (mock-up of 16 Dec).
 *
 * Right to left: the mark and "PharmaOS", the pharmacy's name in a pill, the ten
 * section menus, and at the far end the account menu. The person's name is NOT
 * here any more - it lives in the floating cluster below the tab strip, which is
 * the only identity in the shell.
 * Nothing else - no online badge, no bell, no sign-out button in the bar. Those
 * three still exist, in the places his drawing puts them: the bell is a rail
 * icon, and the online state and sign-out live in the avatar's menu.
 *
 * The pharmacy name is the branch setting (`pharmacy_name`), because that is the
 * shop the cashier is standing in; the branch is named beside it when the two
 * differ, which is the plan's requirement that the bar says which branch is on
 * screen.
 */
export function Topbar() {
  // The bar is the window's drag region ONLY inside the frameless window: on a framed window the OS
  // owns dragging and a drag region in the page would eat clicks for no benefit.
  const desktop = useDesktopBridge();
  const router = useRouter();
  // THE SHELL NO LONGER RECEDES ON THE SALE SCREEN. ce2e923 collapsed the top bar to
  // one menu on /pos; his decision of 17 Dec 2026 reverses it - «اه رجعهم كاملين» -
  // because the focused workspace made the product feel smaller and hid navigation he
  // uses. The full menu set is visible on every screen, and the drawer trigger is only
  // for the widths that need it. Do not re-add a route condition here: a focused sale
  // workspace is a proposal to him, not a commit.
  const collapsedNav = false;
  const online = useOnline();
  const user = useAuth((s) => s.user);
  const setUser = useAuth((s) => s.setUser);
  const canNotifications = useAuth((s) => s.hasPermission('notifications.view'));
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [userOpen, setUserOpen] = useState(false);
  const userRef = useRef<HTMLDivElement | null>(null);

  const roleLabel = user?.role ? tOr(`role.${user.role}`, t('role.unknown')) : '';

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  const { branchId } = useSelectedBranch(branches);
  const branchName = branches.find((branch) => branch.id === branchId)?.name ?? '';
  const branchIds = branches.map((b) => b.id);

  // A FAILED BRANCH READ MUST NOT DELETE THE BRANCH'S NAME. The bar resolved this name from
  // the branch list on every render, so a 500 from that list left the shell saying nothing
  // about where the till was - the reader could not tell which branch they were selling from,
  // and nothing on the bar said a read had failed. The last name this device read is still
  // the best answer available, so it is remembered on the device and shown marked as stale.
  const [rememberedBranchName, setRememberedBranchName] = useState('');
  useEffect(() => {
    if (branchName) writeStoredBranchName(window.localStorage, branchName);
  }, [branchName]);
  useEffect(() => {
    if (branchesQuery.isError) {
      setRememberedBranchName(readStoredBranchName(window.localStorage) ?? '');
    }
  }, [branchesQuery.isError]);
  const shownBranchName = branchName || (branchesQuery.isError ? rememberedBranchName : '');

  const settingsQuery = useQuery({
    queryKey: ['branch-settings', branchId],
    queryFn: () => getSettings(branchId),
    enabled: branchId.length > 0,
  });
  const pharmacyName = settingsQuery.data?.pharmacy_name || shownBranchName;

  useDesktopToasts(branchIds, canNotifications);

  // A menu left open behind the next click is a menu they did not mean to leave
  // open.
  useEffect(() => {
    if (!userOpen) return;
    const onDown = (event: MouseEvent) => {
      if (userRef.current && !userRef.current.contains(event.target as Node)) setUserOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setUserOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [userOpen]);

  const onLogout = async () => {
    try {
      await apiLogout();
    } finally {
      setUser(null);
      router.replace('/login');
    }
  };

  const displayName = (user?.full_name ?? '').trim();

  return (
    <>
      <header
        className={`flex h-16 shrink-0 items-center gap-3 border-b border-[var(--border)] bg-[var(--panel)] px-4 ${
          desktop ? '[-webkit-app-region:drag]' : ''
        }`}
      >
        {/* Renders null unless the desktop bridge exists, so the framed window - what every pharmacy
          runs today - is unchanged by this mount. */}
        <WindowControls />
        <Link href="/" aria-label={t('app.name')} className="flex min-h-11 shrink-0 items-center">
          <BrandLockup />
        </Link>

        {(pharmacyName || shownBranchName) && (
          <span
            data-topbar-pharmacy=""
            // The pill is the first thing to give up its room when the bar runs out:
            // the ten menus are the destinations, and the pharmacy's name is
            // already on the home hero and in the sale screen's own branch
            // selector. Below 1536 the menus take the space instead.
            className="hidden shrink-0 items-center gap-1 rounded-full border border-[var(--border)] px-3 py-1 text-xs font-medium text-[var(--text)] 2xl:flex"
          >
            {/* The pharmacy's name is the pill; the branch is named beside it
                when the two differ, because the plan requires the bar to say
                which branch is on screen. When the setting is not loaded yet the
                pill is the branch alone, and the branch element is still there. */}
            {pharmacyName && pharmacyName !== shownBranchName && (
              <>
                <span className="max-w-40 truncate">{pharmacyName}</span>
                <span aria-hidden className="text-[var(--text-faint)]">
                  ·
                </span>
              </>
            )}
            {shownBranchName && (
              <span
                data-topbar-branch=""
                className="max-w-40 truncate text-[var(--text-muted)]"
                title={shownBranchName}
              >
                {shownBranchName}
              </span>
            )}
            {/* THE NAME IS NOT THE ONLY FACT. A remembered name is a name from the last read
                that worked, so the bar says so instead of letting a stale name pass for a
                fresh one. Text, not a tooltip: the sentence is the only copy of it. */}
            {branchesQuery.isError && (
              <span role="status" data-topbar-branch-stale="" className="text-warning">
                {t('branch_read.stale')}
              </span>
            )}
          </span>
        )}

        <div className="flex min-w-0 flex-1 items-center justify-end overflow-x-auto [scrollbar-width:none] md:justify-start">
          {/* justify-start, not justify-center: a centred flex row wider than
              its box overflows on BOTH sides, so the start end becomes
              unreachable and the row draws over the account cluster. Anchored
              to the start, it scrolls instead. */}

          <TopMenus role={user?.role ?? null} collapsed={collapsedNav} />
        </div>

        <div ref={userRef} className="relative hidden shrink-0 items-center gap-2 md:flex">
          {/* His second call (16 Dec, later the same night): the identity moves
              out of the bar entirely. It now lives in the floating cluster below
              the tab strip (identity-cluster.tsx), so this button is an account
              control, not a name plate - the name is spoken, not shown. One
              identity in the shell, and it is not in the top bar. */}
          <button
            type="button"
            aria-haspopup="menu"
            aria-expanded={userOpen}
            aria-label={
              displayName
                ? `${displayName}${roleLabel ? `، ${roleLabel}` : ''}`
                : t('topbar.user_menu')
            }
            data-user-menu-button=""
            onClick={() => setUserOpen((was) => !was)}
            data-icon-slot="end"
            className="flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-[var(--radius-sm)] px-2 py-1 text-start hover:bg-surface"
          >
            <Icon name="users" size={18} />
            {/* The set has no chevron, and a dropdown that does not look like
                one is a dropdown nobody opens. */}
            <svg
              aria-hidden
              viewBox="0 0 12 12"
              width={12}
              height={12}
              className="text-[var(--text-faint)]"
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
          </button>

          {userOpen && (
            <div
              data-user-menu=""
              role="menu"
              className="absolute end-0 top-full z-30 mt-1 min-w-56 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--panel)] py-1 shadow-lg"
            >
              <p className="px-3 py-1.5 text-xs text-[var(--text-muted)]">
                {t('topbar.signed_in_as')}: {user?.full_name}
                {roleLabel ? `، ${roleLabel}` : ''}
              </p>
              {/* THE LABEL IS BODY INK, NOT MUTED, and the mark carries a shape as well as a hue:
                a filled disc when online, a hollow ring when the connection is down. Muted ink beside
                a state fill measured 1.06:1 (success) and 1.08:1 (warning) - the two worst pairs in
                the palette - and a greyscale frame could not tell the two dots apart at all. */}
              <p className="flex items-center gap-1.5 px-3 py-1.5 text-xs text-[var(--text)]">
                <StateDot state={online ? 'success' : 'warning'} />
                {online ? t('shell.online') : t('shell.offline')}
              </p>
              <button
                type="button"
                role="menuitem"
                data-user-menu-logout=""
                onClick={() => {
                  setUserOpen(false);
                  setConfirmLogout(true);
                }}
                className="flex w-full items-center gap-2 px-3 py-1.5 text-sm text-[var(--text)] hover:bg-surface"
              >
                <Icon name="logout" size={14} />
                {t('shell.logout')}
              </button>
            </div>
          )}
        </div>
      </header>
      <ConfirmDialog
        open={confirmLogout}
        onClose={() => setConfirmLogout(false)}
        onConfirm={() => {
          setConfirmLogout(false);
          onLogout();
        }}
        title={t('confirm.sign_out.title')}
        message={t('confirm.sign_out.body')}
        confirmLabel={t('shell.logout')}
        cancelLabel={t('users.cancel')}
      />
    </>
  );
}
