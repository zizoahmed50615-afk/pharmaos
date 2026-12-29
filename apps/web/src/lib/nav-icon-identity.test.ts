/**
 * One glyph, one screen.
 *
 * At the floor the tab strip has no labels, so the glyph IS the tab's name. Two
 * routes that share a glyph are then two tabs that cannot be told apart except by
 * counting - which is what the 1440 frame showed: fifteen chips, three pairs of
 * identical marks, five tabs identifiable only by position.
 *
 * The collision is not a strip problem. Two screens claiming one glyph is a
 * product with two screens claiming one identity, and the strip is only where it
 * becomes unreadable, so the rule is enforced on the nav map and the glyph set:
 * every route in NAV_GROUPS has an icon, and no two routes share one.
 *
 * The comparison is on the GLYPH COMPONENT, not on the icon's name. `alerts` and
 * `shortages` were two names pointing at one picture (TriangleAlert), and a test
 * that compared names would have called that distinct.
 */
import { ICONS } from '@pharmaos/ui';
import { describe, expect, it } from 'vitest';

import { NAV_GROUPS, iconOf } from '@/lib/nav-groups';

const routes = NAV_GROUPS.flatMap((group) => group.items.map((item) => item.href));

describe('nav glyph identity', () => {
  it('icons.every-route-has-one: no tab falls back to a dot', () => {
    const missing = routes.filter((href) => iconOf(href) === null);
    expect(missing).toEqual([]);
  });

  it('icons.no-two-routes-share-a-glyph: fifteen chips are fifteen marks', () => {
    const glyphs = routes.map((href) => {
      const name = iconOf(href);
      return { href, glyph: name === null ? null : ICONS[name] };
    });
    const seen = new Map<unknown, string>();
    const collisions: string[] = [];
    for (const { href, glyph } of glyphs) {
      const first = seen.get(glyph);
      if (first) collisions.push(`${first} and ${href} draw the same glyph`);
      else seen.set(glyph, href);
    }
    expect(collisions).toEqual([]);
  });

  it('icons.the-five-that-were-twins-have-their-own: named, so the reason survives', () => {
    // The pairs the 1440 frame could not tell apart, plus the three the same
    // audit found by walking the map: every one of these used to point at the
    // glyph of a different screen.
    expect(iconOf('/catalog/trust')).toBe('catalog_trust');
    expect(iconOf('/receivables')).toBe('receivables');
    expect(iconOf('/tills')).toBe('tills');
    expect(iconOf('/roles')).toBe('roles');
    expect(iconOf('/settings/branches')).toBe('branches');
    expect(iconOf('/setup')).toBe('setup');
    expect(iconOf('/alerts')).not.toBe(iconOf('/shortages'));
    expect(iconOf('/reports')).not.toBe(iconOf('/prescriptions'));
    expect(iconOf('/about')).not.toBe(iconOf('/compliance'));
  });
});
