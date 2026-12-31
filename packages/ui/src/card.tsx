import * as React from 'react';

import { cn } from './cn';

export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        // THE CARD'S BOUNDARY IS --card-edge, NOT --border. In dark, --panel and the page ground are 1.10:1
        // apart, so a card drawn only by its fill is invisible as a card; raising the fill until it reads
        // would make every panel a grey slab and flatten the depth order of the whole app. --card-edge is
        // --border in light and --surface-edge (3:1) in dark, so the boundary moves in one token, centrally,
        // and a later change to how heavy it reads is not an exception on one screen. Measured by
        // check:surface-contrast, which reads the pixels either side of the edge on the opening screen.
        'rounded-[var(--radius-lg)] border border-[var(--card-edge)] bg-panel shadow-sm',
        className,
      )}
      {...props}
    />
  );
}

export function CardHeader({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('flex flex-col gap-1.5 p-6 pb-2', className)} {...props} />;
}

export function CardTitle({ className, ...props }: React.HTMLAttributes<HTMLHeadingElement>) {
  return <h2 className={cn('text-xl font-bold text-ink', className)} {...props} />;
}

export function CardContent({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('p-6 pt-4', className)} {...props} />;
}
