/**
 * Wiring: the POS screen actually uses the undo rules (plan item 15).
 *
 * The rule tests prove the rule; this proves the screen calls it. Without it,
 * deleting the call from the page leaves every other test green while the
 * feature is gone, which is exactly the failure the earlier tab rounds found
 * and named.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const page = readFileSync(
  fileURLToPath(new URL('../app/(app)/pos/page.tsx', import.meta.url)),
  'utf8',
);

describe('pos undo wiring', () => {
  it('undo.page-deletes-through-the-undo-rule: a delete remembers what it took', () => {
    expect(page).toContain("from '@/lib/pos-undo'");
    expect(page).toContain('removeWithUndo(cart, i)');
  });

  it('undo.page-restores-through-the-undo-rule: the press goes back through undoDelete', () => {
    expect(page).toContain('undoDelete(cart, deletedLine)');
  });

  it('undo.page-draws-the-bar: the cashier sees the control, not only the code', () => {
    expect(page).toContain('<PosUndoBar');
    expect(page).toContain('canUndo={deletedLine !== null}');
    expect(page).toContain('setDeletedLine(deleted)');
    expect(page).toContain("from '@/components/pos-undo-bar'");
  });

  it('undo.page-has-a-keyboard-path: Ctrl+Z reaches the same handler', () => {
    expect(page).toMatch(/e\.code === 'KeyZ' && \(e\.ctrlKey \|\| e\.metaKey\)/);
    expect(page).toContain('undoLastDelete()');
  });

  it('undo.page-keeps-the-slot-in-the-store: the undo survives the page unmounting', () => {
    expect(page).toContain('useDeletedLine(POS_HREF)');
  });
});
