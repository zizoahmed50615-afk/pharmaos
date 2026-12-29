import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { Drawer } from './drawer';
import { Popover, setTopOpenLayer } from './popover';

describe('Popover', () => {
  it('popover.the-role-comes-from-the-content-and-defaults-to-dialog', () => {
    // A menu closes on selection and returns focus; a dialog does not, because a form that closes
    // when you touch a field is not a form. The default is the more permissive one.
    const plain = render(
      <Popover label="تفاصيل" trigger="تفاصيل">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'تفاصيل' }));
    expect(plain.container.querySelector('[role="dialog"]')).not.toBeNull();
    expect(screen.getByRole('button', { name: 'تفاصيل' }).getAttribute('aria-haspopup')).toBe(
      'dialog',
    );
    plain.unmount();

    const menu = render(
      <Popover label="خيارات" trigger="خيارات" role="menu">
        <button type="button">اختيار</button>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    expect(menu.container.querySelector('[role="menu"]')).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'اختيار' }));
    expect(menu.container.querySelector('[role="menu"]')).toBeNull();
  });

  it('popover.focus-moves-into-the-panel-on-open', () => {
    render(
      <Popover label="خيارات" trigger="خيارات">
        <button type="button">داخل</button>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    expect(document.activeElement?.textContent).toBe('داخل');
  });

  it('popover.it-closes-rather-than-follows-when-the-page-scrolls', () => {
    // R1.13: a panel that stays where its trigger used to be looks like it belongs to whatever it is
    // now sitting over. Closing is the cheaper and the more honest of the two behaviours.
    render(
      <Popover label="خيارات" trigger="خيارات">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    expect(screen.getByText('محتوى')).toBeDefined();
    fireEvent.scroll(window);
    expect(screen.queryByText('محتوى')).toBeNull();
  });

  it('popover.it-is-placed-fixed-so-no-ancestor-can-clip-it', () => {
    const { container } = render(
      <div style={{ overflow: 'hidden', height: 20 }}>
        <Popover label="خيارات" trigger="خيارات">
          <p>محتوى</p>
        </Popover>
      </div>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    const panel = container.querySelector('[role="dialog"]') as HTMLElement;
    expect(panel.style.position).toBe('fixed');
  });

  it('popover.it-fails-loudly-when-an-ancestor-would-clip-it', () => {
    // R1.8a: a transform anywhere above the trigger makes the panel clip exactly as an absolute one
    // would, in a way no screenshot explains. The primitive names the element instead.
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(() => {
      render(
        <div style={{ transform: 'translateZ(0)' }}>
          <Popover label="خيارات" trigger="خيارات">
            <p>محتوى</p>
          </Popover>
        </div>,
      );
      fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    }).toThrow(/creates a containing block/);
    spy.mockRestore();
  });

  it('popover.the-trigger-looks-like-a-trigger-before-anything-is-open', () => {
    // An undiscoverable control is a control nobody presses: the only thing announcing the panel was
    // the panel, once it was already open.
    const { container } = render(
      <Popover label="خيارات" trigger="خيارات">
        <p>محتوى</p>
      </Popover>,
    );
    const trigger = container.querySelector('button') as HTMLElement;
    expect(trigger.querySelector('svg')).not.toBeNull();
    // The resting surface is a theme-aware TOKEN: one value cannot be visible in both themes, and
    // the dark pill at 1.03:1 against its page is what proved it.
    expect(trigger.className).toContain('aria-expanded:bg-[var(--trigger-surface)]');
    fireEvent.click(trigger);
    expect(trigger.querySelector('svg')?.getAttribute('class')).toContain('rotate-180');
  });

  it('popover.a-component-trigger-is-the-trigger-and-is-not-wrapped-in-a-second-button', () => {
    // <button> inside <button> is invalid nesting, two focusable stops for one control, and two announced
    // names - the POS screen had every Popover trigger that way. The child IS the trigger now.
    const { container } = render(
      <Popover
        label="المزيد"
        trigger={<button type="button">المزيد - المبيعات المعلّقة (2)</button>}
      >
        <p>محتوى</p>
      </Popover>,
    );
    const buttons = container.querySelectorAll('button');
    expect(buttons).toHaveLength(1);
    expect(container.querySelector('button button')).toBeNull();
    const trigger = buttons[0]!;
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
    expect(trigger.getAttribute('aria-haspopup')).toBe('dialog');
    expect(trigger.textContent).toContain('المبيعات المعلّقة');
    fireEvent.click(trigger);
    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    expect(container.querySelector('[role="dialog"]')).not.toBeNull();
  });

  it('popover.the-width-fits-its-content-unless-the-prop-pins-it', () => {
    // A fixed 288px panel with 180px of content is 80px of empty panel, and a menu of long medicine
    // names and a two-line note are the same primitive at two widths.
    const free = render(
      <Popover label="خيارات" trigger="خيارات">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    const panel = free.container.querySelector('[role="dialog"]') as HTMLElement;
    expect(panel.className).toContain('w-max');
    expect(panel.className).toContain('min-w-48');
    // THE CLAMP, NOT ITS SPELLING. This assertion pinned the class string character for character and went
    // red when the arbitrary value was rewritten with underscores for Tailwind's parser - a test that fails on
    // a rename teaches people to update the test instead of reading it. What the contract says is that the
    // panel is capped by the viewport, so that is what is asserted.
    expect(panel.className).toMatch(/max-w-\[min\(20rem,/);
    expect(panel.className).toContain('--page-margin');
    expect(panel.className).not.toContain('w-72');
    free.unmount();

    const pinned = render(
      <Popover label="خيارات" trigger="خيارات" width="w-96">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    expect((pinned.container.querySelector('[role="dialog"]') as HTMLElement).className).toContain(
      'w-96',
    );
  });

  it('popover.the-panel-is-lifted-on-all-four-sides', () => {
    // A shadow that falls only below leaves the top edge on a white page carried by one hairline.
    const { container } = render(
      <Popover label="خيارات" trigger="خيارات">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    const panel = container.querySelector('[role="dialog"]') as HTMLElement;
    expect(panel.className).toContain('shadow-[var(--shadow-popover)]');
  });

  it('popover.it-closes-when-a-layer-opens-above-it', () => {
    // R1.10's second half as a rule rather than a look: a page popover dimmed under a drawer's scrim
    // is a control nobody can use, so it stops existing.
    render(
      <Popover label="خيارات" trigger="خيارات">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    expect(screen.getByText('محتوى')).toBeDefined();
    act(() => setTopOpenLayer(1));
    expect(screen.queryByText('محتوى')).toBeNull();
    act(() => setTopOpenLayer(0));
  });

  it('popover.the-panel-has-its-own-surface', () => {
    const { container } = render(
      <Popover label="خيارات" trigger="خيارات">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    const panel = container.querySelector('[role="dialog"]') as HTMLElement;
    expect(panel.className).toContain('bg-[var(--popover-surface)]');
    expect(panel.className).not.toContain('bg-panel');
  });

  it('popover.a-drawer-opening-closes-a-page-popover', () => {
    // The rule end to end: the Drawer sets the top layer, the popover reads it and stops existing.
    render(
      <Popover label="خيارات" trigger="خيارات">
        <p>محتوى</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    expect(screen.getByText('محتوى')).toBeDefined();
    render(
      <Drawer
        open
        onClose={() => {}}
        title="التنقل"
        closeLabel="إغلاق"
        scrimLockedLabel="لا يمكن الإغلاق بالضغط خارج النافذة"
      >
        <p>عنصر</p>
      </Drawer>,
    );
    expect(screen.queryByText('محتوى')).toBeNull();
  });

  it('popover.scrolling-inside-the-panel-does-not-close-it', () => {
    // A capped panel exists to be scrolled; closing on its own scroll is the one thing it must not do.
    render(
      <Popover label="خيارات" trigger="خيارات">
        <div data-testid="scroller">محتوى</div>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'خيارات' }));
    fireEvent.scroll(screen.getByTestId('scroller'));
    expect(screen.getByText('محتوى')).toBeDefined();
  });

  it('popover.escape-closes-it', () => {
    render(
      <Popover label="البدائل" trigger="بدائل">
        <p>بديل أول</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'البدائل' }));
    expect(screen.getByText('بديل أول')).toBeDefined();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByText('بديل أول')).toBeNull();
  });

  it('popover.a-click-outside-closes-it-and-a-click-inside-does-not', () => {
    render(
      <div>
        <Popover label="البدائل" trigger="بدائل">
          <button type="button">اختيار</button>
        </Popover>
        <span>خارج</span>
      </div>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'البدائل' }));
    fireEvent.mouseDown(screen.getByRole('button', { name: 'اختيار' }));
    expect(screen.getByRole('button', { name: 'اختيار' })).toBeDefined();
    fireEvent.mouseDown(screen.getByText('خارج'));
    expect(screen.queryByRole('button', { name: 'اختيار' })).toBeNull();
  });

  it('popover.the-trigger-announces-what-it-controls', () => {
    render(
      <Popover label="البدائل" trigger="بدائل">
        <p>بديل أول</p>
      </Popover>,
    );
    const trigger = screen.getByRole('button', { name: 'البدائل' });
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(trigger);
    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    const panel = screen.getByRole('dialog', { name: 'البدائل' });
    expect(trigger.getAttribute('aria-controls')).toBe(panel.id);
  });

  it('popover.the-trigger-toggles-closed-on-a-second-press', () => {
    render(
      <Popover label="البدائل" trigger="بدائل">
        <p>بديل أول</p>
      </Popover>,
    );
    const trigger = screen.getByRole('button', { name: 'البدائل' });
    fireEvent.click(trigger);
    fireEvent.click(trigger);
    expect(screen.queryByText('بديل أول')).toBeNull();
  });
});
