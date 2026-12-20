'use client';

import type { ReactNode } from 'react';

import { cn } from './cn';

/**
 * The page header: the one shape every screen opens with.
 *
 * Every screen was writing it by hand, and every one wrote
 * `flex justify-between` across the full content column, which put a title at
 * one edge and its action at the other - 627px apart on the sale screen, 623 on
 * returns, 759 on the catalog at 1440. The shape is his drawing's, so the ends
 * stay; what changes is that it is one component with one set of rules instead
 * of four copies that each drifted:
 *
 * - the title is the only h1 on a page, and it owns the inline start;
 * - actions sit at the inline end, wrap below the title rather than squeezing it
 *   when the width runs out, and never take the title's space on a phone;
 * - a description sits under the title, at the same start edge, at the quiet
 *   ink, because a subtitle that floats is a second title;
 * - spacing, type and colour come from tokens only - no raw pixels, no palette
 *   colours, no physical direction properties.
 *
 * `title` is a node so a screen can put a badge or a count beside it, which is
 * what the drawing does on the sale screen.
 */
export function PageHeader({
  title,
  description,
  meta,
  actions,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  /**
   * A short state line that belongs to the title, not to the actions: a theme
   * badge, a mode, a count. It sits under the description at the same start
   * edge, because a status that floats at the opposite edge of the header is
   * the same fault as a subtitle that floats - it reads as belonging to
   * nothing. Actions are still for things you can do.
   */
  meta?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div
      data-page-header=""
      className={cn('flex flex-wrap items-start justify-between gap-3', className)}
    >
      <div className="flex min-w-0 flex-col gap-1">
        <h1 className="text-2xl font-bold text-ink">{title}</h1>
        {description ? <p className="text-sm text-ink-muted">{description}</p> : null}
        {meta ? <div className="flex flex-wrap items-center gap-2">{meta}</div> : null}
      </div>
      {actions ? (
        <div
          data-page-header-actions=""
          // shrink-0 kept the actions at their natural width and pushed them past
          // the container edge at 390 - the catalogue's header measured 490 inside
          // a 342 column. They wrap and may shrink on a phone; above it they keep
          // their size.
          className="flex min-w-0 max-w-full flex-wrap items-center gap-2 sm:shrink-0"
        >
          {actions}
        </div>
      ) : null}
    </div>
  );
}
