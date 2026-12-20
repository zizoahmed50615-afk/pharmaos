import { describe, expect, it } from 'vitest';

import { DIRECTIONAL_ICONS } from '@pharmaos/ui';
import { IconSlot } from '@pharmaos/ui';

// The slot exists so a screen cannot choose the icon's side. These assertions
// are about the contract, not the pixels: a start slot emits the icon before the
// content, an end slot after it, and neither may express that with a physical
// direction property.

describe('icon slot', () => {
  it('slot.start-puts-the-icon-first', () => {
    const markup = render(<IconSlot icon={<svg data-testid="glyph" />}>العملاء</IconSlot>);
    expect(markup.indexOf('data-icon-slot-icon')).toBeLessThan(markup.indexOf('العملاء'));
    expect(markup).toContain('data-icon-slot="start"');
  });

  it('slot.end-puts-the-icon-last', () => {
    const markup = render(
      <IconSlot position="end" icon={<svg data-testid="glyph" />}>
        ابحث
      </IconSlot>,
    );
    expect(markup.indexOf('data-icon-slot-icon')).toBeGreaterThan(markup.indexOf('ابحث'));
    expect(markup).toContain('data-icon-slot="end"');
  });

  it('slot.never-uses-a-physical-direction-property', () => {
    const start = render(<IconSlot icon={<svg />}>x</IconSlot>);
    const end = render(
      <IconSlot position="end" icon={<svg />}>
        x
      </IconSlot>,
    );
    for (const markup of [start, end]) {
      expect(markup).not.toMatch(/\b(ml|mr|pl|pr|left|right)-/);
      expect(markup).not.toMatch(/text-(left|right)/);
    }
  });

  it('icons.directional-set-is-explicit', () => {
    // A directional glyph mirrors in RTL; an object glyph must not. The set is
    // small on purpose - adding a name to it is a decision, not a default.
    expect([...DIRECTIONAL_ICONS]).toEqual(['logout']);
  });
});

// A tiny renderer: these are static components, so the markup is all the
// contract needs. Using react-dom/server keeps the test free of a DOM.
import { renderToStaticMarkup } from 'react-dom/server';
function render(node: React.ReactElement): string {
  return renderToStaticMarkup(node);
}
