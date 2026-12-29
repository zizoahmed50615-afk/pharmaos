/**
 * Undo for the last deleted sale line (plan item 15).
 *
 * The POS has deleted lines since the first version and never offered a way
 * back: a cashier who hits Delete on the wrong row re-rings the item from
 * scratch, and on a prescription line that means re-linking the prescription.
 *
 * The rule is deliberately small and pure so it can be proven without a
 * browser: one deletion is remembered, with the position it was removed from,
 * and putting it back is one call that also forgets it. A second deletion
 * replaces the first, because the plan asks for the *last* line, not a stack,
 * and a stack in a POS is a way to resurrect a line the cashier thought was
 * gone.
 */

export interface DeletedLine<T> {
  /** The line exactly as it was, so restoring it restores quantity and price. */
  line: T;
  /** Where it sat in the cart, so it comes back in place and not at the end. */
  index: number;
}

export interface UndoResult<T> {
  lines: T[];
  /** What can be undone afterwards: this deletion, or null. */
  deleted: DeletedLine<T> | null;
}

/**
 * Remove one line and keep what it takes to put it back.
 *
 * An index that names nothing (empty cart, a stale row, a negative number)
 * changes nothing and remembers nothing: a bad index must never delete the
 * wrong line, which is the defect this feature exists to soften.
 */
export function removeWithUndo<T>(lines: T[], index: number): UndoResult<T> {
  if (!Number.isInteger(index) || index < 0 || index >= lines.length) {
    return { lines, deleted: null };
  }
  return {
    lines: lines.filter((_, i) => i !== index),
    deleted: { line: lines[index] as T, index },
  };
}

/**
 * Put the remembered line back where it came from, and forget it.
 *
 * Nothing remembered means nothing happens and the list is returned as it was,
 * so a second press cannot duplicate a line. The position is clamped to the
 * current list because the cart can be shorter than it was when the line was
 * deleted (a sale completed and cleared it, or other lines went too).
 */
export function undoDelete<T>(lines: T[], deleted: DeletedLine<T> | null): UndoResult<T> {
  if (!deleted) return { lines, deleted: null };
  const at = Math.min(Math.max(deleted.index, 0), lines.length);
  return {
    lines: [...lines.slice(0, at), deleted.line, ...lines.slice(at)],
    deleted: null,
  };
}
