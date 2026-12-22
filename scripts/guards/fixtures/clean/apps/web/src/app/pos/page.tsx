import { t } from '../../../lib/i18n';

/** Fixture rendered fragment: one screen, one numeral convention. */
export default function PosPage() {
  return (
    <main>
      <h1>{t('pos.total')}</h1>
      <p>الإجمالي 30.00 ج.م</p>
      <p>{t('receipt.qty')}</p>
    </main>
  );
}
