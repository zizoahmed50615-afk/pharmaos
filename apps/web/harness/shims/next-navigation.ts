/**
 * A real router for the harness, in memory.
 *
 * Until now this shim answered every question with '/' and its push() did
 * nothing. That made a whole class of question unanswerable: clicking a tab
 * could not leave the screen, so "does an unfinished sale survive leaving and
 * coming back" was measured on a page that never unmounted, and the answer was
 * guaranteed before the measurement started. A no-op router is an instrument
 * that fails toward looking diligent.
 *
 * Now the pathname lives here, push() changes it and notifies React, and the
 * shell's own TabBar - which reads usePathname and calls useRouter().push - moves
 * the harness between screens the same way it moves the product. The current
 * route is mirrored onto <html data-route> so a probe can read it: the harness
 * runs from a file:// URL, so window.location never changes and a probe that
 * watched it would be measuring the harness, not the app.
 *
 * The entry point sets window.__HARNESS_ROUTE before first render; nothing else
 * may set it.
 */
import { useSyncExternalStore } from 'react';

type Listener = () => void;
const listeners = new Set<Listener>();

let path: string | null = null;

function read(): string {
  if (path === null) {
    const seeded =
      typeof window === 'undefined'
        ? undefined
        : (window as unknown as { __HARNESS_ROUTE?: string }).__HARNESS_ROUTE;
    path = seeded ?? '/';
    if (typeof document !== 'undefined') document.documentElement.setAttribute('data-route', path);
  }
  return path;
}

function subscribe(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Move the harness to `href`. Exported so a probe and a Link share one path. */
export function harnessNavigate(href: string): void {
  if (!href) return;
  read();
  path = href;
  if (typeof document !== 'undefined') document.documentElement.setAttribute('data-route', href);
  for (const listener of [...listeners]) listener();
}

// A probe runs inside the page and cannot import this module, so the one thing
// it needs to do - move the harness to another screen the way a click would - is
// exposed on window. Nothing in the app reads it.
if (typeof window !== 'undefined') {
  (window as unknown as { __harnessNavigate?: (href: string) => void }).__harnessNavigate =
    harnessNavigate;
}

export function usePathname(): string {
  return useSyncExternalStore(subscribe, read, read);
}

export function useRouter() {
  return {
    push: harnessNavigate,
    replace: harnessNavigate,
    refresh() {},
    back() {},
    prefetch() {},
    forward() {},
  };
}

export function useSearchParams(): URLSearchParams {
  return new URLSearchParams(typeof window === 'undefined' ? '' : window.location.search);
}

/** Route params for a page rendered outside Next. The harness is one page at a
 * time, so the job id comes from the query string. */
export function useParams() {
  if (typeof window === 'undefined') return {} as Record<string, string>;
  const params = new URLSearchParams(window.location.search);
  // EVERY PARAM NAME A PAGE READS, not one of them. This answered `jobId` alone, so a record page that
  // reads `id` - the customer profile - was mounted with an empty id, skipped its read and rendered its
  // empty state: a capture of it would have shown a tab over a blank page and proved nothing.
  const out: Record<string, string> = {};
  for (const name of ['id', 'jobId']) {
    const value = params.get(name);
    if (value) out[name] = value;
  }
  return out;
}
