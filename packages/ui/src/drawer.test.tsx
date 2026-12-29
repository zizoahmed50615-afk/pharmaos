import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { Drawer } from './drawer';

const items = [
  { href: '/pos', label: 'نقطة البيع', current: true },
  { href: '/catalog', label: 'الأصناف' },
];

describe('Drawer', () => {
  it('drawer.the-current-page-is-marked-for-a-screen-reader-not-only-by-colour', () => {
    render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={items}
      />,
    );
    const current = screen.getByText('نقطة البيع').closest('a');
    expect(current?.getAttribute('aria-current')).toBe('page');
    // And only the current one: a list where everything is "current" marks nothing.
    const other = screen.getByText('الأصناف').closest('a');
    expect(other?.getAttribute('aria-current')).toBeNull();
  });

  it('drawer.every-row-in-the-panel-carries-the-control-floor', () => {
    // The nav row is a control, and it measured 36px with `p-2 text-sm` alone - under the 44px floor
    // every other control in the product keeps. The height is asserted as the TOKEN, not as a pixel
    // count: a test that pins 44 breaks the day the floor moves, and the floor is meant to move once
    // for the whole product. jsdom computes no stylesheet, so the rendered box itself is measured in
    // the harness (page=design, the inline drawer), not here - this test is what stops the class being
    // dropped, and the harness is what proves the class paints 44.
    render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={items}
      />,
    );
    for (const label of ['نقطة البيع', 'الأصناف']) {
      const row = screen.getByText(label).closest('a');
      expect(row?.className).toContain('min-h-[var(--control-h-md)]');
    }
  });

  it('drawer.escape-closes-it', () => {
    const onClose = vi.fn();
    render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={onClose}
        title="التنقل"
        items={items}
      />,
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('drawer.the-scrim-closes-it-and-is-not-a-naked-div', () => {
    const onClose = vi.fn();
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={onClose}
        title="التنقل"
        items={items}
      />,
    );
    const scrim = container.querySelector('button[aria-label="إغلاق"]');
    expect(scrim).not.toBeNull();
    fireEvent.click(scrim as Element);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('drawer.it-is-a-labelled-modal-dialog', () => {
    render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={items}
      />,
    );
    const dialog = screen.getByRole('dialog');
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(dialog.getAttribute('aria-label')).toBe('التنقل');
  });

  it('drawer.a-phone-panel-is-a-bottom-sheet-inset-by-the-page-margin', () => {
    // One primitive, two placements, chosen by width. At 390 a panel flush to all four edges reads
    // as a page rather than as something you dismiss, and the visible scrim above it is the
    // affordance that says "tap here to close".
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={[]}
      />,
    );
    const panel = container.querySelector('[role="dialog"]') as HTMLElement;
    // The inset is the page-margin TOKEN, not a literal: a sheet inset 16px over content inset 24px
    // sat 8px wider than the page on each side and read as a panel that had escaped the frame.
    for (const cls of [
      'max-md:inset-x-[var(--page-margin)]',
      'max-md:bottom-0',
      'max-md:max-h-[85vh]',
      'max-md:rounded-t-2xl',
    ]) {
      expect(panel.className, `missing ${cls}`).toContain(cls);
    }
    // and it is not pinned to a single width, which is what put the old panel off the screen
    expect(panel.className).not.toContain('w-72');
    expect(panel.className).toContain('md:inset-y-0');
  });

  it('drawer.the-close-control-is-a-44px-target-at-every-width', () => {
    // Measured before the fix: the interactive box was 17x32 at BOTH widths - the smallest thing on
    // the panel and the only thing a hand has to hit. The glyph stays the same size; the target does
    // not, and the ring is what makes it findable.
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={[]}
      />,
    );
    // Inside the panel: the scrim carries the same label, and it is a different control.
    const close = container.querySelector(
      '[role="dialog"] button[aria-label="إغلاق"]',
    ) as HTMLElement;
    expect(close.className).toContain('h-11');
    expect(close.className).toContain('w-11');
    expect(close.className).toContain('focus-visible:outline');
  });

  it('drawer.the-header-is-one-height-whether-or-not-it-has-a-close-control', () => {
    // Sizing the row by its tallest child made the nav sheet 76px and the confirm 58px in the same
    // set: the header became a consequence of its contents instead of a token. The height is a
    // minimum now, so the row is the same with a 44px target in it and without.
    const withClose = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={[]}
      />,
    );
    const without = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="حذف"
        showClose={false}
      />,
    );
    for (const { container } of [withClose, without]) {
      const header = container.querySelector('[role="dialog"] > div') as HTMLElement;
      expect(header.className).toContain('min-h-16');
      expect(header.className).toContain('items-center');
    }
  });

  it('drawer.a-destructive-confirm-has-one-way-out', () => {
    // Two visible dismiss controls, one of them the smaller target, is how a mis-tap deletes
    // something. The destructive variant has no close control; cancel and Escape are the way out.
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="حذف"
        dismissOnScrim={false}
        showClose={false}
      />,
    );
    expect(container.querySelector('[role="dialog"] button[aria-label="إغلاق"]')).toBeNull();
    expect(container.querySelector('button[aria-label*="لا يمكن"]')).not.toBeNull();
  });

  it('drawer.a-destructive-confirm-does-not-focus-its-destructive-control', () => {
    // A dialog that focuses its destructive control is one Enter away from a deleted item, and no
    // capture will ever show it. Focus lands on the panel; the reader chooses.
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="حذف"
        dismissOnScrim={false}
      >
        <div>
          <button type="button">حذف</button>
          <button type="button">إلغاء</button>
        </div>
      </Drawer>,
    );
    const panel = container.querySelector('[role="dialog"]') as HTMLElement;
    expect(document.activeElement).toBe(panel);
    // and it is the panel itself, not a button inside it - a button would be one Enter from acting
    expect((document.activeElement as HTMLElement).tagName).toBe('DIV');
  });

  it('drawer.the-current-item-carries-a-marker-that-is-not-a-colour', () => {
    // A tint alone is a near-miss: one reader registers it, two do not, and it is gone in greyscale.
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={[
          { href: '#a', label: 'أ', current: true },
          { href: '#b', label: 'ب' },
        ]}
      />,
    );
    const marked = container.querySelector('[data-current-bar]') as HTMLElement;
    expect(marked).not.toBeNull();
    expect(marked.getAttribute('aria-hidden')).toBe('true');
    expect(marked.className).toContain('start-0');
    expect(marked.className).toContain('bg-primary-600');
    // and the marker belongs to the current row, not to a neighbour
    expect(marked.closest('a')?.getAttribute('aria-current')).toBe('page');
  });

  it('drawer.the-width-above-md-comes-from-the-prop', () => {
    // A confirm, a filter panel and a navigation sheet are three widths; one value for all of them
    // is the same mistake as the single hard-coded 320.
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        width="md:w-[28rem]"
        items={[]}
      />,
    );
    const panel = container.querySelector('[role="dialog"]') as HTMLElement;
    expect(panel.className).toContain('md:w-[28rem]');
  });

  it('drawer.tab-and-shift-tab-cycle-inside-the-panel', () => {
    // Without the trap the drawer is a visual overlay over a page a keyboard user can still walk
    // into - the scrim stops the pointer, not the Tab key.
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={[
          { href: '#a', label: 'أ' },
          { href: '#b', label: 'ب' },
        ]}
      />,
    );
    const panel = container.querySelector('[role="dialog"]') as HTMLElement;
    const focusables = Array.from(
      panel.querySelectorAll<HTMLElement>('a[href], button'),
    ) as HTMLElement[];
    const first = focusables[0]!;
    const last = focusables[focusables.length - 1]!;
    last.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(first);
    first.focus();
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it('drawer.focus-comes-back-to-where-it-came-from', () => {
    const { rerender } = render(
      <div>
        <button type="button" data-trigger="">
          افتح
        </button>
        <Drawer
          closeLabel="إغلاق"
          scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
          open={false}
          onClose={() => {}}
          title="التنقل"
        />
      </div>,
    );
    const trigger = document.querySelector('[data-trigger]') as HTMLElement;
    trigger.focus();
    rerender(
      <div>
        <button type="button" data-trigger="">
          افتح
        </button>
        <Drawer
          closeLabel="إغلاق"
          scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
          open
          onClose={() => {}}
          title="التنقل"
        />
      </div>,
    );
    expect(document.activeElement).not.toBe(trigger);
    rerender(
      <div>
        <button type="button" data-trigger="">
          افتح
        </button>
        <Drawer
          closeLabel="إغلاق"
          scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
          open={false}
          onClose={() => {}}
          title="التنقل"
        />
      </div>,
    );
    expect(document.activeElement).toBe(trigger);
  });

  it('drawer.the-page-behind-is-inert-while-it-is-open', () => {
    const { rerender } = render(
      <div>
        <main data-behind="">الصفحة</main>
        <Drawer
          closeLabel="إغلاق"
          scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
          open
          onClose={() => {}}
          title="التنقل"
        />
      </div>,
    );
    const behind = document.querySelector('[data-behind]') as HTMLElement;
    expect(behind.getAttribute('aria-hidden')).toBe('true');
    expect(behind.inert).toBe(true);
    expect(document.body.style.overflow).toBe('hidden');
    rerender(
      <div>
        <main data-behind="">الصفحة</main>
        <Drawer
          closeLabel="إغلاق"
          scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
          open={false}
          onClose={() => {}}
          title="التنقل"
        />
      </div>,
    );
    expect(behind.getAttribute('aria-hidden')).toBeNull();
    expect(behind.inert).toBe(false);
    expect(document.body.style.overflow).not.toBe('hidden');
  });

  it('drawer.a-destructive-drawer-does-not-close-on-a-scrim-click', () => {
    // A cashier's palm should not dismiss a delete, and the scrim says so rather than looking
    // broken when nothing happens.
    const onClose = vi.fn();
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={onClose}
        title="حذف"
        dismissOnScrim={false}
      />,
    );
    const scrim = container.querySelector('button[aria-label]') as HTMLElement;
    expect(scrim.getAttribute('aria-label')).toContain('لا يمكن');
    fireEvent.click(scrim);
    expect(onClose).not.toHaveBeenCalled();
  });

  it('drawer.a-closed-drawer-renders-nothing', () => {
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open={false}
        onClose={() => {}}
        title="التنقل"
        items={items}
      />,
    );
    expect(container.innerHTML).toBe('');
  });
});

describe('Drawer, inline', () => {
  it('drawer.inline-renders-the-panel-without-a-scrim', () => {
    const { container } = render(
      <Drawer
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
        open
        onClose={() => {}}
        title="التنقل"
        items={items}
        inline
      />,
    );
    // No scrim: a documentation surface shows the panel, not an overlay over the
    // page it is documenting.
    expect(container.querySelector('button[aria-label="إغلاق"]')).not.toBeNull();
    expect(container.querySelectorAll('button[aria-label="إغلاق"]').length).toBe(1);
    expect(screen.getByRole('dialog').getAttribute('aria-modal')).toBeNull();
  });
});
