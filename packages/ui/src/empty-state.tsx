'use client';

import * as React from 'react';

import { cn } from './cn';
import { Icon, type IconName } from './icon';

export interface EmptyStateProps {
  /** The glyph that names what is missing. Optional: a table's empty row needs none. */
  icon?: IconName;
  /** The one line that says what is not here. Required: an empty box with no words is the
   * thing this component exists to stop. */
  title: string;
  /** What to do about it, in one sentence. Optional. */
  description?: string;
  /** The control that fills the gap - a button, usually. Optional. */
  action?: React.ReactNode;
  /** Inside a card or a table body, the same state with less air. */
  compact?: boolean;
  className?: string;
}

/**
 * EmptyState: the one primitive that says "there is nothing here, and here is what to do".
 *
 * It exists because four screens were showing 262 to 551px of nothing: a table with no rows
 * and no words reads as a screen that failed to load, and the reader cannot tell it from one
 * that loaded and is genuinely empty. A message alone is half the answer; the message plus the
 * one control that fills the gap is the whole one.
 *
 * Tokens only, no raw values: the fill is the surface, the edge is the border token, the
 * type is ink and ink-muted. The glyph sits in the primary tone at 40% so it reads as an
 * absence rather than as a button.
 *
 * `data-empty-state` is the contract the harness reads to measure an empty region rather than
 * a screenshot being the only evidence it exists.
 */
export function EmptyState({
  icon,
  title,
  description,
  action,
  compact = false,
  className,
}: EmptyStateProps) {
  return (
    <div
      data-empty-state=""
      data-empty-compact={compact ? 'true' : undefined}
      className={cn(
        'flex flex-col items-center justify-center gap-2 rounded-[var(--radius-md)] border border-dashed border-border bg-surface text-center',
        compact ? 'px-4 py-6' : 'px-6 py-10',
        className,
      )}
    >
      {icon ? (
        <span
          data-empty-icon=""
          className="flex size-10 items-center justify-center rounded-full bg-primary-50 text-primary-700"
          aria-hidden="true"
        >
          <Icon name={icon} className="size-5" />
        </span>
      ) : null}
      <p data-empty-title="" className="text-base font-medium text-ink">
        {title}
      </p>
      {description ? (
        <p data-empty-description="" className="max-w-prose text-sm text-ink-muted">
          {description}
        </p>
      ) : null}
      {action ? (
        <div data-empty-action="" className="w-full pt-1">
          {action}
        </div>
      ) : null}
    </div>
  );
}
