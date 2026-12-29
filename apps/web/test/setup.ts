/**
 * The globals jsdom does not ship, defined once for every test that renders a screen.
 *
 * A render test that touches a component which measures itself fails with "ResizeObserver is not defined" - an
 * environment gap, not a product defect, and the kind that makes a suite look broken while the screen is fine. Each
 * file could stub it; one file stubbing it once is the same fix without fifteen copies.
 *
 * Deliberately a no-op observer: it never fires. A test that needs a resize to be observed must drive it itself,
 * so the stub cannot silently make a measurement-dependent test pass.
 */
class NoopResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

if (typeof globalThis.ResizeObserver === 'undefined') {
  (globalThis as { ResizeObserver?: unknown }).ResizeObserver = NoopResizeObserver;
}

/**
 * matchMedia ANSWERS THE WIDTH QUESTION instead of always saying no.
 *
 * A stub that returns matches:false for everything makes every width-dependent component think the viewport is a
 * phone, so a test that sets window.innerWidth = 1440 still renders the narrow shell - and the failure looks like a
 * missing rail rather than a stub that cannot read. This evaluates the two forms the app uses, (min-width: Xrem) and
 * (min-width: Xpx), against window.innerWidth, and answers false for anything it does not understand (max-width and
 * prefers-* are not used by the shell).
 */
const evaluate = (query: string): boolean => {
  const min = /\(min-width:\s*([\d.]+)(rem|px)\)/.exec(query);
  if (!min) return false;
  const value = Number(min[1]) * (min[2] === 'rem' ? 16 : 1);
  const width = typeof window === 'undefined' ? 0 : window.innerWidth;
  return width >= value;
};

if (typeof globalThis.matchMedia === 'undefined') {
  (globalThis as { matchMedia?: unknown }).matchMedia = (query: string) => ({
    matches: evaluate(query),
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  });
}

/**
 * NO MONEY FORMATTER IS REGISTERED HERE, because this tree does not carry the one it names.
 *
 * `Stat` and `setMoneyFormatter` are exports of `packages/ui` on settings/live, and this tree's `packages/ui`
 * has no `stat.tsx` at all - the app root does not register a formatter either, and nothing in apps/web imports
 * `Stat`. So the call was a consumer of an export that did not land with it. When stat.tsx lands as part of the
 * packages/ui port, register the app's own `formatMoney` here again; do not add a second formatter to satisfy
 * this file.
 */
