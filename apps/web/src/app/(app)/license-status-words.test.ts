/**
 * Every licence status word the API can report has a sentence here, and none of them is the activation
 * instruction.
 *
 * WHY THIS FILE EXISTS. `clock_ahead` was added to the API's vocabulary on 25 Dec 2026 with its own word and a
 * comment stating its cure, and it reached neither the middleware nor this shell: the map below had five
 * statuses and not this one, so a licensed pharmacy whose clock had been set forward once was told to ACTIVATE A
 * LICENCE IT ALREADY HAD. Measured 26 Dec 2026 on a3441b67 at layout.tsx:35-41 and :178. A test that asserted the
 * screen rendered would have passed while saying the wrong thing; these read both copies and compare them.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), 'utf8');

/**
 * A REGEX GROUP THAT IS THERE OR AN ERROR, NOT A `?? ''`. With noUncheckedIndexedAccess a group is
 * `string | undefined`, and the two ways to silence that are both wrong here: `!` asserts a value
 * the match may not have, and `?? ''` turns a vanished capture into an empty string - which is the
 * difference this file exists to detect (a missing key versus an empty one). So a missing group is
 * its own failure, and it says which pattern lost it.
 */
/** The first group that MATCHED, for the alternation patterns below: a single-quoted Arabic entry
 *  leaves group 2 undefined and a double-quoted English one leaves group 1 undefined, and neither of
 *  those is an error - "no group at all" is. */
const firstGroup = (match: RegExpMatchArray, what: string): string => {
  const value = match.slice(1).find((group) => group !== undefined);
  if (value === undefined) {
    throw new Error(`${what}: no group matched in ${JSON.stringify(match[0])}`);
  }
  return value;
};

const capture = (match: RegExpMatchArray, index: number, what: string): string => {
  const value = match[index];
  if (value === undefined) {
    throw new Error(`${what}: group ${index} is missing from ${JSON.stringify(match[0])}`);
  }
  return value;
};

const STATUS_WORDS = read('../../../../../apps/api/src/pharmaos_api/licensing/status_words.py');
const LAYOUT = read('./layout.tsx');
const I18N = read('../../lib/i18n.ts');

const apiVocabulary = () =>
  [...STATUS_WORDS.matchAll(/^STATUS_[A-Z_]+ = "([a-z_]+)"/gm)].map((m) =>
    capture(m, 1, 'status_words.py'),
  );

const mapKeys = () => {
  const block = LAYOUT.match(/const LICENSE_STATUS_CODE: Record<string, string> = \{([\s\S]*?)\n\};/);
  if (!block) throw new Error('LICENSE_STATUS_CODE is not where this test expects it');
  const body = capture(block, 1, 'layout.tsx LICENSE_STATUS_CODE');
  return [...body.matchAll(/^\s*([a-z_]+):\s*'([A-Z-]+[0-9]+)'/gm)].map(
    (m): [string, string] => [capture(m, 1, 'layout.tsx'), capture(m, 2, 'layout.tsx')],
  );
};

/**
 * The statuses the shell lets through, READ FROM THE SHELL. This was a hand-written copy, and a copy
 * of a rule is a second place to forget it - the same lesson the ereceipt repair shape taught the API
 * suite tonight. Everything else in the vocabulary must be named in LICENSE_STATUS_CODE.
 */
const OPERATIONAL = (() => {
  const block = LAYOUT.match(
    /export const LICENSE_OPERATIONAL_STATUSES = \[([\s\S]*?)\] as const;/,
  );
  if (!block) throw new Error('LICENSE_OPERATIONAL_STATUSES is not where this test expects it');
  const body = capture(block, 1, 'layout.tsx LICENSE_OPERATIONAL_STATUSES');
  return [...body.matchAll(/'([a-z_]+)'/g)].map((m) => capture(m, 1, 'layout.tsx'));
})();

describe('the licence status words', () => {
  it('every non-operational status the API can report has a code in the shell', () => {
    const keys = new Set(mapKeys().map(([word]) => word));
    const missing = apiVocabulary().filter((word) => !OPERATIONAL.includes(word) && !keys.has(word));
    expect(missing, `statuses the shell would render as an activation: ${missing.join(', ')}`).toEqual([]);
  });

  it('the clock words are not the tamper code', () => {
    const map = new Map(mapKeys());
    expect(map.get('clock_ahead')).toBe('E-LIC-012');
    // clock_error has no producer (removed 27 Dec 2026, audit N7): it maps to the state that does,
    // so an old row renders the clock_ahead sentence rather than a wall of its own.
    expect(map.get('clock_error')).toBe('E-LIC-012');
    expect(map.get('tamper')).toBe('E-LIC-006');
  });

  it('a lost clock key keeps the upload in front of the reader', () => {
    // N2 OF THE 27 DEC LOCKOUT AUDIT. clock_key_unavailable mapped to E-LIC-009, which the card treats
    // as "device security keys unavailable" and answers by REPLACING the upload button with "restore
    // the device keys first" - an action no route in the router performs. The cure is the licence file,
    // which re-establishes the key, so the word must map to the code that keeps the upload visible.
    const map = new Map(mapKeys());
    expect(map.get('clock_key_unavailable')).toBe('E-LIC-008');
    expect(map.get('clock_key_unavailable')).not.toBe('E-LIC-009');
  });

  it('an unknown status never renders as an activation', () => {
    expect(LAYOUT).toContain("const UNKNOWN_LICENSE_CODE = 'E-LIC-014'");
    const fallback = LAYOUT.match(/LICENSE_STATUS_CODE\[[^\]]+\] \?\? ([A-Z_]+|'[A-Z-]+')/);
    expect(fallback, 'the fallback is not where this test expects it').not.toBeNull();
    expect(fallback?.[1]).not.toContain('E-LIC-001');
  });

  it('every code the shell can render has a sentence in both locales', () => {
    // THE POPULATION IS THE SHELL'S OWN MAP, so this cannot pass over a code the app can show and
    // the file forgot to list - which is how the i18n pass line counted 4218 keys and still had a
    // hole in it this afternoon. Each failure names the code AND the locale it is missing from;
    // a bare "expected 2, got 1" is a count, and a count is what lied.
    const codes = [...new Set(mapKeys().map(([, code]) => code))];
    expect(codes.length).toBeGreaterThan(5);
    const missing: string[] = [];
    for (const code of codes) {
      const occurrences = [
        ...I18N.matchAll(new RegExp(`'errors\\.${code}':\\s*\\n?\\s*(?:'([^']+)'|"([^"]+)")`, 'g')),
      ];
      if (occurrences.length !== 2) missing.push(`${code} (${occurrences.length} of 2 locales)`);
    }
    expect(missing, `codes with no sentence in both locales: ${missing.join(', ')}`).toEqual([]);
  });

  it('each new code has a sentence in both locales, and none of them is the activation sentence', () => {
    const activation = I18N.match(/'errors\.E-LIC-001':\s*'([^']+)'/)?.[1];
    expect(activation).toBeTruthy();
    for (const code of ['E-LIC-012', 'E-LIC-014']) {
      // Both locales, in either quote style: the Arabic entries are single-quoted and the English ones
      // double-quoted, and a test that counted only one style would pass with a whole locale missing.
      const sentences = [
        ...I18N.matchAll(new RegExp(`'errors\\.${code}':\\s*\\n?\\s*(?:'([^']+)'|"([^"]+)")`, 'g')),
      ].map((m) => firstGroup(m, code));
      expect(sentences.length, `${code} is missing from a locale`).toBe(2);
      for (const sentence of sentences) {
        expect(sentence, `${code} repeats the activation sentence`).not.toBe(activation);
        expect(sentence.trim().length, `${code} has an empty sentence`).toBeGreaterThan(20);
      }
    }
  });

  it('the clock sentences name the cure, in the words the API uses', () => {
    // status_words.py:29 - "ITS CURE IS A LICENCE ISSUED AT OR AFTER THE LAST ACTIVATION".
    for (const code of ['E-LIC-012']) {
      const english = [...I18N.matchAll(new RegExp(`'errors\\.${code}':\\s*\\n?\\s*"([^"]+)"`, 'g'))].map(
        (m) => capture(m, 1, code),
      );
      const [first] = english;
      if (first === undefined) throw new Error(`${code} has no English sentence`);
      expect(first).toContain("on or after this device's last activation");
    }
  });
});
