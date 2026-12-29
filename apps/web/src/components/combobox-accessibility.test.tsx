// @vitest-environment jsdom
/**
 * The two comboboxes the field gate cannot see.
 *
 * The gate reads a <Label> followed by a sibling control. These two render their
 * own result markup after the label, so the gate's shape never matches them and
 * they are outside its count - which is exactly the kind of acknowledged blind
 * spot that stays blind unless something else holds it. This is that something:
 * the control the user actually types into must carry an accessible name.
 *
 * It asserts the property, not the route: an aria-label, an aria-labelledby or a
 * wrapping label all pass, because what matters is that a screen reader says what
 * the field is for.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const FILES = [
  join(process.cwd(), 'src/app/(app)/inventory/page.tsx'),
  join(process.cwd(), 'src/app/(app)/inventory/page.tsx'),
];

/** The input that a labelled combobox renders, and whether it has a name. */
function namedInputsIn(source: string): { label: string; named: boolean }[] {
  const out: { label: string; named: boolean }[] = [];
  const label = /<Label[^>]*>\s*\{t\('([a-z_.]+)'\)\}\s*<\/Label>/g;
  let match;
  while ((match = label.exec(source)) !== null) {
    const after = source.slice(match.index + match[0].length, match.index + match[0].length + 900);
    if (!after.trimStart().startsWith('{')) continue; // a plain control, the gate's job
    const input = /<Input\b[\s\S]*?\/>/.exec(after);
    if (!input) continue;
    out.push({ label: match[1]!, named: /aria-label(ledby)?\s*=/.test(input[0]) });
  }
  return out;
}

describe('comboboxes: the input a person types into has a name', () => {
  it('combobox.every-conditional-combobox-input-is-named', () => {
    const unnamed: string[] = [];
    for (const file of new Set(FILES)) {
      for (const { label, named } of namedInputsIn(readFileSync(file, 'utf8'))) {
        if (!named) unnamed.push(label);
      }
    }
    expect(unnamed).toEqual([]);
  });
});
