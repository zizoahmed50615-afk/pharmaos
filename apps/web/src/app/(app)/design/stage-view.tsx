'use client';

import * as React from 'react';

import { Drawer, Popover } from '@pharmaos/ui';

import { t } from '@/lib/i18n';

import { ThemePanel } from './page';

/**
 * One theme, one document: the stage every overlay state is captured and judged on.
 *
 * The gallery at `/design` shows both themes side by side, which is right for a person looking at
 * tokens and wrong for anything that has to be measured. An overlay is fixed to the viewport, so on
 * a page carrying two themes it sits over whichever panel happens to be beneath it and the frame
 * shows two designs at once. A screen has one theme, so the instrument does too.
 */
const JUSTIFY_END = 'justify-end';
const JUSTIFY_START = 'justify-start';

export function DesignStageView({ theme }: { theme: 'light' | 'dark' }) {
  // Three overlay states, each a criterion that needs a frame rather than an assertion:
  // `drawer=long` for R1.4 (content taller than the panel), `drawer=destructive` for R1.7 (a scrim
  // that refuses), and `dir=ltr` for R1.8's other direction, which the first round left unverified.
  const params = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : null;
  const state = params?.get('drawer') ?? '';
  const [open, setOpen] = React.useState(
    state === 'long' || state === 'destructive' || state === 'inside',
  );
  const dir = params?.get('dir') === 'ltr' ? 'ltr' : 'rtl';
  // The whole DOCUMENT takes the direction, not just this subtree. A frame whose drawer is LTR while
  // the shell behind it is RTL proves the primitive responds to direction and leaves a judge unable
  // to say whose direction it read - so the stage sets it on the root element as well.
  React.useEffect(() => {
    document.documentElement.setAttribute('dir', dir);
  }, [dir]);
  const destructive = state === 'destructive';
  const popoverState = params?.get('popover') ?? '';

  const alignEnd = popoverState === 'end';

  // The tall capture has to show the END of the list, where the bottom padding is what clears the
  // fade. Scrolled to the top it would show a row under the fade, which is true of every fade and not
  // the thing being judged.
  React.useEffect(() => {
    if (popoverState !== 'tall') return undefined;
    // The panel mounts on the harness's click, which happens after this effect runs: poll briefly
    // rather than guess a delay.
    const timer = setInterval(() => {
      const scroller = document.querySelector<HTMLElement>('[role="dialog"] .overflow-y-auto');
      if (scroller && scroller.scrollHeight > scroller.clientHeight) {
        // The middle, so BOTH conditional edges are visible in one frame.
        scroller.scrollTop = Math.round((scroller.scrollHeight - scroller.clientHeight) / 2);
      }
    }, 150);
    return () => clearInterval(timer);
  }, [popoverState]);
  // R1.4 needs a drawer whose content is taller than the panel, and a four-item sheet never is:
  // a criterion whose frame cannot show the condition is a criterion nobody has tested. The long
  // state is forty items, which overflows at both widths.
  const longItems = Array.from({ length: 40 }, (_, i) => ({
    href: `#item-${i}`,
    label: `شاشة رقم ${i + 1}`,
    current: i === 0,
  }));
  return (
    <div
      dir={dir}
      data-theme={theme}
      className="min-h-screen bg-[var(--page-bg)] p-3 text-[var(--text)]"
    >
      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        // A navigation sheet is 448 and a confirm is 320 in every set: the long-list example uses the
        // navigation's own width, so the difference is on screen whichever example gets shot rather
        // than only in the frames where the real navigation happened to be the subject.
        width={destructive ? 'md:w-80' : 'md:w-[28rem]'}
        title={destructive ? 'حذف الصنف' : 'التنقل'}
        closeLabel={t('common.close')}
        scrimLockedLabel={t('drawer.scrim_locked')}
        dismissOnScrim={!destructive}
        showClose={!destructive}
        items={state === 'long' ? longItems : destructive ? undefined : undefined}
      >
        {state === 'inside' ? (
          <div className="flex min-h-72 flex-col justify-end p-4">
            <Popover label="بدائل داخل الدرج" trigger={<span data-popover-trigger="">بدائل</span>}>
              <p className="p-1 text-sm text-ink">بديل متوفر في الرف المقابل</p>
            </Popover>
          </div>
        ) : null}
        {destructive ? (
          <div className="space-y-3 p-4">
            {/* R1.7's visible half: the scrim refuses a click, and the panel SAYS so. A
                screen-reader label does not reach the person whose palm is about to hit the glass. */}
            <p className="text-sm text-ink">سيُحذف الصنف من الفهرس نهائياً. لا يمكن التراجع.</p>
            <p className="text-sm text-ink-muted">الضغط خارج النافذة لا يغلقها؛ استخدم إلغاء.</p>
            {/* Cancel first in the DOM, which in RTL is the inline-start: the confirming action
                belongs at the END of the reading order, not the beginning. */}
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="inline-flex min-h-11 items-center rounded-md border border-border px-3 py-2 text-sm text-ink"
              >
                إلغاء
              </button>
              <button
                type="button"
                className="rounded-md bg-danger px-3 py-2 text-sm text-on-danger"
              >
                حذف
              </button>
            </div>
          </div>
        ) : null}
      </Drawer>
      {/* R1.7: a trigger at the inline-start edge, where a panel anchored to it has nowhere to go.
          The popover flips or caps rather than leaving the viewport. */}
      {/* R1.7 needs the trigger at an edge where a panel anchored to it has nowhere to go, and R1.6
          needs both edges. `popover=edge` puts it at the inline-start, `popover=end` at the
          inline-end; `popover=tall` gives it more content than the cap allows, so the scroll-inside
          clause is exercised rather than asserted. */}
      {popoverState === 'under-scrim' || popoverState === 'under-scrim-forced' ? (
        // At the inline-END, so the drawer's panel (inline-start in RTL) does not hide it: the frame
        // has to show a page popover DIMMED by the scrim, not absent behind the panel.
        <div className="flex justify-end pb-3">
          <Popover
            // Opened by a REAL click on its own trigger - a panel opened on mount is anchored to a
            // rect rather than opened by its trigger, and painted over it. `under-scrim-forced`
            // suppresses the layer rule for this capture only; the shipped rule is that it closes.
            ignoreLayer={popoverState === 'under-scrim-forced'}
            label="البدائل"
            trigger={<span data-popover-trigger="">البدائل</span>}
          >
            <p className="p-1 text-sm text-ink">بديل أول متوفر في الرف المقابل</p>
          </Popover>
        </div>
      ) : null}
      {popoverState === 'edge' || popoverState === 'end' || popoverState === 'tall' ? (
        // The class is chosen before the template rather than inside it: a quoted state
        // name inside a className template is read by the class-token gate as a class
        // called "end", which is a false red on a correct file.
        <div className={`flex pb-3 ${alignEnd ? JUSTIFY_END : JUSTIFY_START}`}>
          <Popover
            label="البدائل"
            trigger={<span data-popover-trigger="">البدائل</span>}
            align={popoverState === 'end' ? 'end' : 'start'}
          >
            {popoverState === 'tall'
              ? Array.from({ length: 24 }, (_, i) => (
                  <p key={i} className="p-1 text-sm text-ink">
                    بديل رقم {i + 1} متوفر في الرف المقابل
                  </p>
                ))
              : [
                  <p key="a" className="p-1 text-sm text-ink">
                    بديل أول متوفر في الرف المقابل
                  </p>,
                  <p key="b" className="p-1 text-sm text-ink">
                    بديل ثانٍ بنفس المادة الفعالة
                  </p>,
                ]}
          </Popover>
        </div>
      ) : null}
      <ThemePanel theme={theme} label={theme} />
    </div>
  );
}
