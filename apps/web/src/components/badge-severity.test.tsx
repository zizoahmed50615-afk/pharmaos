// THE GUARD FOR THE MECHANISM THAT REPLACED THE MEASURE.
//
// check-state-hierarchy measured the dark theme inverting - danger ink 10.22:1 against its own ground
// where warning ink measures 11.13:1 - so the more severe state read softer than the less severe one.
// The fix is not a louder hue, because hue does not survive a greyscale print or a bad monitor: it is
// weight and a thicker ring on the danger badge. That gate states in its own header that it cannot see
// area, weight, icons or position, so the inversion is recorded in its ratchet with that reason.
//
// Which leaves the tolerance unguarded unless something holds the mechanism that replaced the measure:
// a ratchet entry saying "severity rides on weight and an icon" is a true sentence and an open door,
// because nothing then stops the next change removing them and the contrast gate will never notice.
// This is that something. It does not measure severity - it holds the two properties the design change
// put there, so removing either fails here rather than in a pharmacy's greyscale print.
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { Badge } from '@pharmaos/ui';

const classesOf = (tone: 'danger' | 'warning' | 'success' | 'neutral') =>
  renderToStaticMarkup(<Badge tone={tone}>x</Badge>).match(/class="([^"]*)"/)?.[1] ?? '';

describe('the danger badge carries severity where greyscale cannot erase it', () => {
  it('is heavier than every other state', () => {
    expect(classesOf('danger')).toContain('font-semibold');
    for (const tone of ['warning', 'success', 'neutral'] as const) {
      expect(classesOf(tone), `${tone} must not be as heavy as danger`).not.toContain(
        'font-semibold',
      );
    }
  });

  it('carries a thicker ring than every other state', () => {
    expect(classesOf('danger')).toContain('border-[3px]');
    for (const tone of ['warning', 'success', 'neutral'] as const) {
      expect(classesOf(tone), `${tone} must not share danger's ring`).not.toContain('border-[3px]');
    }
  });
});
