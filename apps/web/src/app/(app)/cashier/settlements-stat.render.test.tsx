/**
 * THE SETTLEMENTS LINE WITH THE FIELD REMOVED, NOT EMPTY.
 *
 * check:nested-reads flagged `z.settlements.count` and `z.settlements.total` on this line. The fix hoists
 * the read behind an explicit default, and that is a guard only if the screen still renders when the server
 * leaves the field out - a guard nobody has removed the field for is a guard nobody has tested. So this
 * renders the line with `settlements` absent and asserts it prints the sentence the screen chose for a day
 * nothing was settled on, rather than throwing.
 */

import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import { setI18nLocale, t } from '@/lib/i18n';

import { SettlementsStat } from './page';

describe('the settlements line when the payload leaves the field out', () => {
  it('renders «لا تسويات بعد الإغلاق» instead of throwing', () => {
    setI18nLocale('ar');
    const html = renderToStaticMarkup(<SettlementsStat settlements={undefined} currency="EGP" />);
    expect(html).toContain(t('cashier.settlements_none'));
    expect(html).toContain(t('cashier.settlements_after_close'));
  });

  it('renders the settled figure and its count when the field is there', () => {
    setI18nLocale('ar');
    const html = renderToStaticMarkup(
      <SettlementsStat settlements={{ count: 1, total: '-30.00' }} currency="EGP" />,
    );
    expect(html).toContain(t('cashier.settlements_count', { count: 1 }));
    expect(html).not.toContain(t('cashier.settlements_none'));
  });

  it('renders the none sentence when the server reports zero settlements', () => {
    setI18nLocale('ar');
    const html = renderToStaticMarkup(
      <SettlementsStat settlements={{ count: 0, total: '0.00' }} currency="EGP" />,
    );
    expect(html).toContain(t('cashier.settlements_none'));
  });
});
