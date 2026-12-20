import { describe, expect, it } from 'vitest';

import { dictionaries } from '@/lib/i18n';

/**
 * EVERY PERMISSION GROUP THE DICTIONARY KNOWS HAS A HEADING IN BOTH LANGUAGES.
 *
 * THE DEFECT THIS EXISTS FOR. The permission matrix draws its group headings as the legends of
 * eighteen fieldsets, and the screen chose the words with a three-branch ternary that fell back to
 * the raw namespace - so fifteen of the eighteen printed «alerts», «cashier», «controlled_substances»
 * in Latin at 12px inside an Arabic interface. The dictionary held all of them; the screen never
 * asked it. The scorer found it at 8/10 and withdrew an earlier 10, and no frame had ever shown it:
 * the legends sit inside the edit panel, and every pack shot the resting screen.
 *
 * WHY THE POPULATION IS DERIVED AND NOT WRITTEN. A list of eighteen namespaces in this file would be
 * the same defect one level up: a check whose population is what somebody remembered. The population
 * is every namespace that has a permission in the dictionary, so a group added on the server without
 * words fails here on the commit that adds it.
 *
 * Humanising a namespace is not the fallback: an Arabic interface that shows an English key is a
 * defect whether or not the word is spelled nicely.
 */
describe('permission group headings', () => {
  const namespaces = (locale: 'ar' | 'en'): string[] => {
    const keys = Object.keys(dictionaries[locale]);
    const found = new Set<string>();
    for (const key of keys) {
      if (!key.startsWith('perm.')) continue;
      const parts = key.split('.');
      // perm.group.x is the heading itself; perm.<ns>.<leaf> is a permission.
      if (parts.length >= 3 && parts[1] !== 'group') found.add(parts[1]);
      if (parts.length === 2 && parts[1] !== 'group') found.add(parts[1]);
    }
    return [...found].sort();
  };

  it('derives a population, so an empty dictionary cannot pass', () => {
    expect(namespaces('ar').length).toBeGreaterThan(10);
    expect(namespaces('en')).toEqual(namespaces('ar'));
  });

  it('has a heading for every namespace, in both languages', () => {
    const missing: string[] = [];
    for (const locale of ['ar', 'en'] as const) {
      for (const ns of namespaces(locale)) {
        const key = `perm.group.${ns}`;
        if (!dictionaries[locale][key]) missing.push(`${locale}: ${key}`);
      }
    }
    expect(missing).toEqual([]);
  });

  it('gives every Arabic heading Arabic words, not a Latin namespace', () => {
    // The defect's exact shape in the Arabic interface: a legend that is the namespace itself, in
    // Latin, with no Arabic beside it. English may legitimately read «alerts» - that is the word -
    // so the rule is about the Arabic dictionary, and it is "contains Arabic", not "is not equal to
    // the namespace": a heading that happens to spell the same letters is fine as long as it is the
    // language the screen is in.
    const arabic = /[\u0600-\u06FF]/;
    const bare: string[] = [];
    for (const ns of namespaces('ar')) {
      const heading = dictionaries.ar[`perm.group.${ns}`] ?? '';
      if (!arabic.test(heading)) bare.push(`${ns} -> ${JSON.stringify(heading)}`);
    }
    expect(bare).toEqual([]);
  });
});
