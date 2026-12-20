'use client';

import type { ReactNode } from 'react';

import { cn } from './cn';

/**
 * Where an icon sits relative to the thing it belongs to.
 *
 * This is the fix for the defect that put 35 of 42 icon-and-label pairs on the
 * wrong side of each other: every screen decided for itself, usually by writing
 * the icon after the label and letting `justify-between` push it to the far end,
 * which in Arabic puts it at the trailing edge while the label sits at the
 * leading one. The pair then reads backwards and nothing in the CSS says so.
 *
 * The slot makes it a property. `start` puts the icon at the inline start (the
 * right in Arabic, the left in English); `end` puts it at the inline end, which
 * is only right for a deliberate trailing affordance - the magnifier at the far
 * end of the hero search field is the one the drawing asks for, and it is marked
 * as trailing rather than counted as a fault.
 *
 * No physical direction properties: the order is expressed with flex direction
 * and the `order` of the two children, so the same markup is correct in both
 * languages.
 */
export function IconSlot({
  icon,
  position = 'start',
  children,
  className,
}: {
  icon: ReactNode;
  position?: 'start' | 'end';
  children?: ReactNode;
  className?: string;
}) {
  if (position === 'end') {
    return (
      <span data-icon-slot="end" className={cn('flex min-w-0 items-center gap-2', className)}>
        {children}
        <span data-icon-slot-icon="" className="flex shrink-0 items-center">
          {icon}
        </span>
      </span>
    );
  }
  return (
    <span data-icon-slot="start" className={cn('flex min-w-0 items-center gap-2', className)}>
      <span data-icon-slot-icon="" className="flex shrink-0 items-center">
        {icon}
      </span>
      {children}
    </span>
  );
}
