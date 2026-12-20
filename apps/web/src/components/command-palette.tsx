'use client';

/**
 * The command palette (plan item 10).
 *
 * The plan's words: Ctrl+K or Cmd+K opens it from any page, Esc closes it and
 * returns focus to where it was, typing calls the four sources after 250ms and
 * shows the results grouped by kind, arrows move between results, Enter opens
 * the selected one, a source that fails is named without breaking the panel, and
 * a search with no results shows a clear empty state with the nearest action
 * rather than an empty list.
 *
 * One reading worth stating, because the plan states the requirement and not the
 * mechanism: "اللوحة داخل نقطة البيع: يجب ألا تسرق اختصارات البيع، فيُشترط ألا
 * تكون اللوحة مفتوحة" - inside the point of sale the panel must not steal the
 * sale's shortcuts, so it is not open there. The shortcut is therefore ignored on
 * the POS route instead of opening a panel that would swallow the cashier's keys.
 *
 * The search itself is lib/command-search.ts; this file is the panel around it.
 */

import { cn } from '@pharmaos/ui';
import { useRouter } from 'next/navigation';
import { useEffect, useMemo, useRef, useState } from 'react';

import {
  PALETTE_DEBOUNCE_MS,
  PALETTE_SOURCES,
  flatResults,
  groupResults,
  type PaletteKind,
  type PaletteResult,
} from '@/lib/command-sources';
import { searchPalette, type PaletteApi } from '@/lib/command-search';
import { t } from '@/lib/i18n';

export interface CommandPaletteProps {
  role: string | null | undefined;
  branchId: string;
  /**
   * THE BRANCH LIST COULD NOT BE READ. Two of the four sources - the stock search and the invoice
   * lookup - ask their question for a branch, and with no branch the stock search fails and is
   * named in the palette's own failure line. That line says a source failed; it does not say why,
   * and "which branch" is the why. The palette says it once, above the results.
   */
  branchUnread?: boolean;
  /** Injected in tests; the real one is the app's own API module. */
  api: PaletteApi;
  /** The current route. The palette stays shut on the sale screen. */
  pathname?: string | null;
}

const POS_PATH = '/pos';

/** A stable DOM id per result, so the input can point at the highlighted one. */
const optionId = (result: PaletteResult) => `palette-option-${result.kind}-${result.id}`;

export function CommandPalette({
  role,
  branchId,
  branchUnread = false,
  api,
  pathname,
}: CommandPaletteProps) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState('');
  const [results, setResults] = useState<PaletteResult[]>([]);
  const [failed, setFailed] = useState<PaletteKind[]>([]);
  const [truncated, setTruncated] = useState<PaletteKind[]>([]);
  const [index, setIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const restoreTo = useRef<Element | null>(null);
  // Every search carries a ticket; a result whose ticket is stale is dropped, so
  // fast typing cannot land out of order (the plan's edge case).
  const ticket = useRef(0);

  const onSaleScreen = (pathname ?? '').split('?')[0] === POS_PATH;

  const close = () => {
    setOpen(false);
    setTerm('');
    setResults([]);
    setFailed([]);
    setTruncated([]);
    setIndex(0);
    const target = restoreTo.current;
    restoreTo.current = null;
    if (target instanceof HTMLElement) target.focus();
  };

  const openPalette = () => {
    if (onSaleScreen) return; // the cashier's keyboard belongs to the sale
    restoreTo.current = document.activeElement;
    setOpen(true);
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        if (open) close();
        else openPalette();
      } else if (event.key === 'Escape' && open) {
        event.preventDefault();
        close();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const trimmed = term.trim();
    if (trimmed.length === 0) {
      setResults([]);
      setFailed([]);
      setTruncated([]);
      return;
    }
    const mine = ++ticket.current;
    const timer = setTimeout(() => {
      void searchPalette({ role, term: trimmed, branchId, api }).then((out) => {
        if (mine !== ticket.current) return; // a newer search has started
        setResults(out.results);
        setFailed(out.failed);
        setTruncated(out.truncated);
        setIndex(0);
      });
    }, PALETTE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [term, open, role, branchId, api]);

  const grouped = useMemo(() => groupResults(results), [results]);
  const flat = useMemo(() => flatResults(results), [results]);

  const choose = (result: PaletteResult | undefined) => {
    if (!result) return;
    close();
    router.push(result.href);
  };

  const onInputKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setIndex((current) => Math.min(current + 1, Math.max(flat.length - 1, 0)));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setIndex((current) => Math.max(current - 1, 0));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      choose(flat[index]);
    }
  };

  if (!open) return null;

  let cursor = -1;

  return (
    <div
      data-command-palette=""
      role="dialog"
      aria-modal="true"
      aria-label={t('palette.label')}
      className="fixed inset-0 z-50 flex items-start justify-center bg-[color-mix(in_srgb,var(--text)_30%,transparent)] px-6 pb-6 pt-24"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div className="w-full max-w-xl rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--panel)] shadow-xl">
        <input
          ref={inputRef}
          type="search"
          value={term}
          onChange={(event) => setTerm(event.target.value)}
          onKeyDown={onInputKeyDown}
          placeholder={t('palette.placeholder')}
          aria-label={t('palette.placeholder')}
          role="combobox"
          aria-expanded="true"
          aria-controls="command-palette-results"
          aria-activedescendant={flat[index] ? optionId(flat[index] as PaletteResult) : undefined}
          data-palette-input=""
          className="w-full rounded-t-[var(--radius-lg)] border-b border-[var(--border)] bg-transparent px-4 py-3 text-sm text-ink outline-none placeholder:text-ink-faint"
        />
        {branchUnread && (
          <p role="status" data-palette-branch-unread="" className="px-4 py-2 text-xs text-warning">
            {t('palette.branch_unread')}
          </p>
        )}
        {failed.length > 0 && (
          <p data-palette-failed="" className="px-4 py-2 text-xs text-warning">
            {t('palette.source_failed')}:{' '}
            {failed.map((kind) => t(`palette.kind.${kind}`)).join('، ')}
          </p>
        )}
        <div
          id="command-palette-results"
          role="listbox"
          aria-label={t('palette.results')}
          className="max-h-80 overflow-y-auto py-1"
        >
          {grouped.map((group) => (
            <div key={group.kind} data-palette-group={group.kind}>
              <p className="px-4 pb-0.5 pt-2 text-2xs font-semibold uppercase tracking-wide text-[var(--text-faint)]">
                {t(group.labelKey)}
              </p>
              <ul>
                {group.results.map((result) => {
                  cursor += 1;
                  const isActive = cursor === index;
                  return (
                    <li key={`${result.kind}:${result.id}`}>
                      <button
                        type="button"
                        role="option"
                        id={optionId(result)}
                        aria-selected={isActive}
                        data-palette-result={`${result.kind}:${result.id}`}
                        onMouseEnter={() => setIndex(flat.indexOf(result))}
                        onClick={() => choose(result)}
                        className={cn(
                          'flex w-full items-center justify-between gap-3 px-4 py-1.5 text-start text-sm',
                          isActive ? 'bg-primary-50 text-[var(--text)]' : 'text-[var(--text)]',
                        )}
                      >
                        <span className="truncate">{result.title}</span>
                        {result.subtitle && (
                          <span className="shrink-0 text-xs text-[var(--text-faint)]">
                            {result.subtitle}
                          </span>
                        )}
                      </button>
                    </li>
                  );
                })}
                {truncated.includes(group.kind) && (
                  <li>
                    <button
                      type="button"
                      data-palette-more={group.kind}
                      onClick={() => {
                        close();
                        router.push(
                          PALETTE_SOURCES.find((source) => source.kind === group.kind)?.href ??
                            '/catalog',
                        );
                      }}
                      className="w-full px-4 py-1.5 text-start text-xs font-medium text-primary-700 underline"
                    >
                      {t('palette.more')}
                    </button>
                  </li>
                )}
              </ul>
            </div>
          ))}
          {term.trim().length === 0 && (
            <div data-palette-hint="" className="px-4 py-3 text-sm text-[var(--text-muted)]">
              {t('palette.hint')}
            </div>
          )}
          {term.trim().length > 0 && flat.length === 0 && (
            <div data-palette-empty="" className="px-4 py-4 text-sm text-[var(--text-muted)]">
              <p>{t('palette.empty')}</p>
              <button
                type="button"
                data-palette-empty-action=""
                onClick={() => {
                  close();
                  router.push('/catalog');
                }}
                className="mt-1 text-sm font-medium text-primary-700 underline"
              >
                {t('palette.empty_action')}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
