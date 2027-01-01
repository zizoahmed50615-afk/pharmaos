'use client';

import { Icon, type IconName } from '@pharmaos/ui';
import { cn } from '@pharmaos/ui';

import { t } from '@/lib/i18n';
import { useEffect, useRef } from 'react';

import { useToasts } from '@/lib/toast-store';

const TONE_CLASSES: Record<string, string> = {
  success: 'border-success-border bg-success-soft text-success-ink',
  error: 'border-danger-border bg-danger-soft text-danger-ink',
  info: 'border-primary-500/30 bg-primary-50 text-primary-700',
};

const TONE_ICONS: Record<string, IconName> = {
  success: 'tone_success',
  error: 'tone_error',
  info: 'tone_info',
};

/** Fixed toast stack (bottom-start under RTL). Rendered once in the app shell. */
export function Toaster() {
  const toasts = useToasts((s) => s.toasts);
  const dismiss = useToasts((s) => s.dismiss);
  const stack = useRef<HTMLDivElement | null>(null);
  // THE TOAST'S HEIGHT IS A FACT IT KNOWS. A screen that reserves a constant for it reserves the
  // wrong number the first time a message wraps to two lines, and a fixed overlay that is 21px
  // taller than the reservation still covers the control it is describing. The measured box goes
  // out as --toast-height, and the screen reserves that.
  useEffect(() => {
    const el = stack.current;
    if (!el) return;
    const root = document.documentElement;
    const apply = () =>
      root.style.setProperty(
        '--toast-height',
        `${Math.round(el.getBoundingClientRect().height)}px`,
      );
    // THE BAND IS THE HEIGHT PLUS THE STACK'S OWN MARGIN, and the shell reserves the BAND, not the height.
    // A reservation of the height alone still leaves the 16px gap's worth of content under the toast.
    const applyBand = () =>
      root.style.setProperty(
        '--toast-band',
        `${Math.round(el.getBoundingClientRect().height) + 24}px`,
      );
    const applyBoth = () => {
      apply();
      applyBand();
    };
    applyBoth();
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(applyBoth);
    ro?.observe(el);
    return () => {
      ro?.disconnect();
      root.style.removeProperty('--toast-height');
      root.style.removeProperty('--toast-band');
    };
  }, [toasts.length]);

  return (
    // THE BOTTOM OFFSET IS THE SHELL'S, UNLESS A SCREEN HAS A BAND THERE. A toast pinned to
    // the viewport bottom sat on top of the action it was describing: on the returns screen at
    // 390 it covered 30 of the create button's 44 pixels while its own text said «اكتب السبب هنا
    // وأعد الإنشاء». The default is the value this had before (1rem), so every other screen is
    // pixel-identical; a screen with a bottom band raises it through --toast-inset.
    <div
      ref={stack}
      data-toast-stack=""
      className="pointer-events-none fixed start-4 z-50 flex flex-col gap-2"
      style={{ bottom: 'var(--toast-inset, 1rem)' }}
    >
      <div role="status" aria-live="polite" className="contents">
        {toasts.map((row) => {
          const toneIcon = TONE_ICONS[row.tone];
          return (
            <div
              key={row.id}
              role="presentation"
              className={cn(
                'pointer-events-auto flex min-w-64 items-start gap-2 rounded-[var(--radius-md)] border px-4 py-2 text-start text-sm shadow-md motion-reduce:transition-none',
                TONE_CLASSES[row.tone],
              )}
            >
              {toneIcon && <Icon name={toneIcon} size={15} className="mt-0.5" />}
              <span className="flex-1">{row.message}</span>
              {row.action && (
                <button
                  type="button"
                  data-toast-action=""
                  className="shrink-0 whitespace-nowrap rounded-[var(--radius-sm)] border border-current px-2 py-0.5 text-xs font-medium"
                  onClick={() => {
                    row.action?.onClick();
                    dismiss(row.id);
                  }}
                >
                  {row.action.label}
                </button>
              )}
              {/* THE CLOSE BUTTON IS A TARGET, NOT A GLYPH. It measured 15x19 on every screen that can raise a
                  toast - below every floor we have - and nobody charged it because a toast is transient and a
                  pack shoots resting states. 44x44 with the glyph centred, pulled back by the toast's own
                  padding so the row does not grow: -m-2 cancels px-4/py-2 and h-11/w-11 gives the touch target
                  the floor asks for. A transient surface's controls are measured like any other. */}
              <button
                type="button"
                aria-label={t('common.dismiss')}
                className="shrink-0 -m-2 grid h-11 w-11 place-items-center rounded-[var(--radius-sm)] text-base opacity-60"
                onClick={() => dismiss(row.id)}
              >
                ×
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
