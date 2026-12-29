/**
 * The sections of a sweep: a red names its section, and a section that measured nothing is not a pass.
 *
 * WHY THIS FILE EXISTS, 27 Dec 2026. Three design rows sat unread for thirteen commits, and the reason
 * was not carelessness: the sweep that would have read them took twelve minutes, so nobody ran it. The
 * owner's answer was to cut the gate into sections. The dangerous half of that idea is the aggregate -
 * a runner that assembles five section lines can quietly assemble four and print a green, which is the
 * same defect as a sweep that skipped a page. So the rule these tests pin is: a declared section with
 * no rows is NOT RUN, and NOT RUN fails the run.
 */
import { describe, expect, it } from 'vitest';

import { PAGE_SECTIONS, SECTION_NAMES, printSections, sectionOfPage } from '../../harness/sections.mjs';

/** The declared page lists, typed for the tests: the .mjs module has no declarations to inherit. */
const PAGES_BY_SECTION = PAGE_SECTIONS as Record<string, string[]>;
const pagesOf = (name: string): string[] => PAGES_BY_SECTION[name] ?? [];

const capture = (fn: () => boolean): { green: boolean; lines: string[] } => {
  const lines: string[] = [];
  const original = console.log;
  console.log = (...args: unknown[]) => {
    lines.push(args.map(String).join(' '));
  };
  try {
    return { green: fn(), lines };
  } finally {
    console.log = original;
  }
};

const row = (page: string, finding = 0) => ({ page, hides: finding, offenders: finding });

describe('the sections of a sweep', () => {
  it('a section name is a declared page list, and a page in none of them is named', () => {
    expect(SECTION_NAMES.length).toBeGreaterThan(2);
    expect(sectionOfPage(pagesOf('sell')[0] ?? 'pos')).toBe('sell');
    expect(sectionOfPage('a-page-nobody-declared')).toBe('other');
  });

  it('a full run prints one line per section, each carrying its row count and the sha', () => {
    const rows = SECTION_NAMES.flatMap((name) =>
      pagesOf(name).slice(0, 1).map((page) => row(page)),
    );
    const { green, lines } = capture(() =>
      printSections({ gate: 'demo', rows, sha: 'abc1234', verdict: 'PASS' }),
    );
    expect(green).toBe(true);
    for (const name of SECTION_NAMES) {
      const line = lines.find((l) => l.includes(`SECTION demo ${name}:`));
      expect(line, `no line for section ${name}`).toBeDefined();
      expect(line).toContain('1 row(s) measured');
      expect(line).toContain('abc1234');
    }
    const total = lines.find((l) => l.startsWith('SECTIONS demo:'));
    expect(total).toContain(`${SECTION_NAMES.length} of ${SECTION_NAMES.length} sections measured`);
  });

  it('a declared section that measured nothing fails the run, and says NOT RUN', () => {
    // One section short - exactly what a sharded run looks like when a shard dies.
    const rows = SECTION_NAMES.slice(1).flatMap((name) =>
      pagesOf(name).slice(0, 1).map((page) => row(page)),
    );
    const missing = SECTION_NAMES[0];
    const { green, lines } = capture(() =>
      printSections({ gate: 'demo', rows, sha: 'abc1234', verdict: 'PASS' }),
    );
    expect(green, 'a missing section passed as green').toBe(false);
    expect(lines.some((l) => l.includes(`SECTION demo ${missing}: NOT RUN`))).toBe(true);
    expect(lines.some((l) => l.startsWith('FAIL  demo:'))).toBe(true);
    expect(lines.find((l) => l.startsWith('SECTIONS demo:'))).toContain(
      `${SECTION_NAMES.length - 1} of ${SECTION_NAMES.length} sections measured`,
    );
  });

  it('a section with a finding is FAIL even when the sweep total is green', () => {
    const rows = SECTION_NAMES.flatMap((name) =>
      pagesOf(name).slice(0, 1).map((page) => row(page, name === 'sell' ? 1 : 0)),
    );
    const { green, lines } = capture(() =>
      printSections({ gate: 'demo', rows, sha: 'abc1234', verdict: 'PASS' }),
    );
    expect(green).toBe(false);
    expect(lines.some((l) => l.includes('SECTION demo sell: FAIL'))).toBe(true);
    expect(lines.some((l) => l.includes('SECTION demo shell: PASS'))).toBe(true);
  });
});
