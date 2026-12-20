import type { ReactNode } from 'react';

import { harnessNavigate } from './next-navigation';

/**
 * A Link that moves the harness's router instead of the browser's.
 *
 * As an <a href="/pos"> this navigated a file:// page to a path that does not
 * exist, so a click either did nothing or blew the capture away. It now takes
 * the same path a person's click takes in the product: the router's push.
 */
export default function Link({
  href,
  children,
  onClick,
  ...rest
}: { href: string; children?: ReactNode } & Record<string, unknown>) {
  const target = typeof href === 'string' ? href : '#';
  return (
    <a
      href={target}
      onClick={(event) => {
        event.preventDefault();
        if (typeof onClick === 'function') (onClick as (e: unknown) => void)(event);
        harnessNavigate(target);
      }}
      {...rest}
    >
      {children}
    </a>
  );
}
