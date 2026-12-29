import { describe, expect, it } from 'vitest';

import { removeWithUndo, undoDelete, type DeletedLine } from './pos-undo';

const cart = ['a', 'b', 'c'];

describe('pos undo: one deletion, remembered with its place', () => {
  it('undo.remove-keeps-the-line-and-its-index: the deleted line is not just gone', () => {
    const { lines, deleted } = removeWithUndo(cart, 1);
    expect(lines).toEqual(['a', 'c']);
    expect(deleted).toEqual({ line: 'b', index: 1 });
  });

  it('undo.restore-puts-it-back-in-place: the line returns where it sat, not at the end', () => {
    const { lines, deleted } = removeWithUndo(cart, 1);
    expect(undoDelete(lines, deleted).lines).toEqual(cart);
  });

  it('undo.restore-first-line: index 0 is a real place, not a missing value', () => {
    const { lines, deleted } = removeWithUndo(cart, 0);
    expect(undoDelete(lines, deleted).lines).toEqual(cart);
  });

  it('undo.restore-last-line: the end of the list is a place too', () => {
    const { lines, deleted } = removeWithUndo(cart, 2);
    expect(undoDelete(lines, deleted).lines).toEqual(cart);
  });

  it('undo.is-single-use: the slot is empty after a restore, so a second press cannot duplicate', () => {
    const removed = removeWithUndo(cart, 1);
    const restored = undoDelete(removed.lines, removed.deleted);
    expect(restored.deleted).toBeNull();
    const twice = undoDelete(restored.lines, restored.deleted);
    expect(twice.lines).toEqual(cart);
    expect(twice.lines.filter((l) => l === 'b')).toHaveLength(1);
  });

  it('undo.nothing-remembered-changes-nothing: an empty slot is not an error', () => {
    const { lines, deleted } = undoDelete(cart, null);
    expect(lines).toEqual(cart);
    expect(deleted).toBeNull();
  });

  it('undo.bad-index-deletes-nothing: a stale row must not take the wrong line', () => {
    for (const index of [-1, 3, 99, 1.5, Number.NaN]) {
      const result = removeWithUndo(cart, index);
      expect(result.lines).toEqual(cart);
      expect(result.deleted).toBeNull();
    }
  });

  it('undo.empty-cart-has-nothing-to-remove', () => {
    const result = removeWithUndo([], 0);
    expect(result.lines).toEqual([]);
    expect(result.deleted).toBeNull();
  });

  it('undo.a-shorter-cart-clamps-the-place: the line still comes back, it does not throw', () => {
    const deleted: DeletedLine<string> = { line: 'b', index: 2 };
    expect(undoDelete(['a'], deleted).lines).toEqual(['a', 'b']);
  });

  it('undo.second-deletion-replaces-the-first: the plan asks for the last line, not a stack', () => {
    const first = removeWithUndo(cart, 0);
    const second = removeWithUndo(first.lines, 0);
    expect(second.deleted).toEqual({ line: 'b', index: 0 });
    expect(undoDelete(second.lines, second.deleted).lines).toEqual(['b', 'c']);
  });
});
