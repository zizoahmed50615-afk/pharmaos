/**
 * Keyboard target for the shell's tab strip, kept pure so it can be tested and
 * reused without a DOM.
 *
 * Horizontal strips follow the direction they are read in: in RTL the next tab
 * is the one on the left, so ArrowLeft goes forward and ArrowRight goes back; in
 * LTR it is the other way round. Home and End jump to the ends. At an edge the
 * answer is null, so the caller leaves the key alone instead of trapping it.
 */
export type ReadingDirection = 'rtl' | 'ltr';

export function tabKeyTarget(
  tabs: readonly { id: string }[],
  activeId: string | null,
  key: string,
  dir: ReadingDirection = 'rtl',
): string | null {
  const index = tabs.findIndex((tab) => tab.id === activeId);
  if (index < 0) return null;

  const forward = dir === 'rtl' ? 'ArrowLeft' : 'ArrowRight';
  const backward = dir === 'rtl' ? 'ArrowRight' : 'ArrowLeft';

  if (key === forward) return tabs[index + 1]?.id ?? null;
  if (key === backward) return tabs[index - 1]?.id ?? null;
  if (key === 'Home') return tabs[0]?.id ?? null;
  if (key === 'End') return tabs[tabs.length - 1]?.id ?? null;
  return null;
}
