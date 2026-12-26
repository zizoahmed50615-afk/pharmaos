'use client';

/**
 * The phone's open screens, as a sheet.
 *
 * WHY THIS EXISTS, and it is a measured reason rather than a preference. The tab strip is
 * `hidden ... md:flex` (components/tab-bar.tsx:737) - fifteen browser-style tabs at 390 would fail the touch
 * floor and the contrast line - so below 768 the shell has no strip. Measured on the rendered bundle at
 * 390x844 on 26 Dec 2026, the phone's only navigation control was a `كل القوائم` button whose menu lists
 * ROUTE LINKS and contains no visible `[data-tab]`, no close of its own and no `+`. The phone could reach
 * every screen and could not show which were open, switch between two, or close one - which is the exact
 * problem the strip exists to solve («المتصفح بيحل مشكلة التابات الكتيرة»).
 *
 * So this is the strip's model, not the strip's layout: the list of open screens, switch by tapping one,
 * close with `×`, and `+` to open a new one. `+` is DISABLED at the limit rather than hidden, the same rule
 * the strip keeps, because a control that disappears leaves the person looking for it.
 *
 * It is a Drawer rather than a new primitive: the shell already has one, it traps Tab, it closes on Escape,
 * and a second overlay drawn to look like the first is how two surfaces drift.
 */

import { Drawer } from '@pharmaos/ui';

import { tabLabel } from '@/components/tab-bar';
import { atTabLimit, useTabs } from '@/lib/tabs-store';
import { t } from '@/lib/i18n';

export function MobileTabSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const tabs = useTabs((state) => state.tabs);
  const activeId = useTabs((state) => state.activeId);
  const activateTab = useTabs((state) => state.activateTab);
  const closeTab = useTabs((state) => state.closeTab);
  const names = useTabs((state) => state.names);

  // THE NAME COMES FROM THE STRIP'S OWN RESOLVER. `tabLabel` already owns the three rules this sheet would
  // otherwise re-invent - the record's name when a screen names one, the navigation label when it does not,
  // and the unnamed sentence when the dictionary has no entry - and it is the one place the shell decides
  // what a tab is called. A second resolver here would drift from it, and the i18n gate said so first: a
  // `t(titleKey as never)` is a key nothing checks.
  const label = (tab: { id: string; href: string; titleKey: string | null }) =>
    tabLabel({ href: tab.href, titleKey: tab.titleKey ?? '' }, names[tab.id] ?? null);

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={t('shell.open_screens')}
      side="start"
      closeLabel={t('common.close')}
      scrimLockedLabel={t('common.close')}
    >
      <div className="space-y-2" data-mobile-tab-sheet="">
        <ul className="space-y-1">
          {tabs.map((tab) => {
            const current = tab.id === activeId;
            return (
              <li key={tab.id} className="flex items-stretch gap-1">
                <button
                  type="button"
                  data-tab={tab.href}
                  data-mobile-tab={tab.id}
                  aria-current={current ? 'page' : undefined}
                  onClick={() => {
                    activateTab(tab.id);
                    onClose();
                  }}
                  className={
                    current
                      ? 'min-h-11 flex-1 rounded-[var(--radius-sm)] bg-primary-50 px-3 text-start text-sm font-semibold text-primary-700'
                      : 'min-h-11 flex-1 rounded-[var(--radius-sm)] px-3 text-start text-sm text-[var(--text)] hover:bg-surface'
                  }
                >
                  {label(tab)}
                </button>
                {/* THE CLOSE IS ITS OWN CONTROL, at the touch floor, and it is never the same target as
                    the switch: a person closing a screen and a person going to it are two decisions. */}
                <button
                  type="button"
                  aria-label={`${t('shell.close_screen')}: ${label(tab)}`}
                  data-mobile-tab-close={tab.id}
                  onClick={() => closeTab(tab.id, { force: true })}
                  className="min-h-11 min-w-11 rounded-[var(--radius-sm)] text-[var(--text-muted)] hover:bg-surface"
                >
                  ×
                </button>
              </li>
            );
          })}
        </ul>
        <button
          type="button"
          data-mobile-tab-new=""
          disabled={atTabLimit(tabs.length)}
          aria-label={t('shell.new_screen')}
          onClick={() => {
            // A NEW TAB NAMED الرئيسية, not "go home": without allowMultiple the store activates the
            // home tab that is already open and the + does nothing visible - measured by the test that
            // clicks it and expects the list to grow.
            useTabs.getState().openTab({ href: '/', titleKey: 'nav.home', allowMultiple: true });
            onClose();
          }}
          className="min-h-11 w-full rounded-[var(--radius-sm)] border border-[var(--border)] text-sm text-[var(--text)] disabled:opacity-50"
        >
          + {t('shell.new_screen')}
        </button>
      </div>
    </Drawer>
  );
}
