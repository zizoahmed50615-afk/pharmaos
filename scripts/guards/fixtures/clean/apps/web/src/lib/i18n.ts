/**
 * Fixture dictionary — the shape apps/web uses: one module, `ar` and `en`
 * blocks in one object literal. This tree is the gates' own regression test:
 * every value here is correct, so a PASS on it proves the gate can read a
 * dictionary rather than that a tree is empty.
 */
export const i18nConfig = {
  defaultLocale: 'ar',
  locales: ['ar', 'en'],
} as const;

const dictionaries: Record<string, Record<string, string>> = {
  ar: {
    'app.name': 'فارماس',
    'login.title': 'تسجيل الدخول',
    'login.submit': 'دخول',
    'login.days_left': 'الأيام المتبقية: {days}',
    'pos.total': 'الإجمالي',
    'pos.pay': 'الدفع',
    'shelf.code': 'الرف {code}',
    'receipt.qty': 'الكمية 30',
    'invoice.count': 'عدد الفواتير: {count}',
    'confirm.delete.body': 'حذف العميل «{name}»؟ لا رجعة فيه.',
    //@plant-ar
  },
  en: {
    'app.name': 'Pharmas',
    'login.title': 'Sign in',
    'login.submit': 'Sign in',
    'login.days_left': 'Days left: {days}',
    'pos.total': 'Total',
    'pos.pay': 'Pay',
    'shelf.code': 'Shelf {code}',
    'receipt.qty': 'Quantity 30',
    'invoice.count': 'Invoices: {count}',
    'confirm.delete.body': 'Delete customer "{name}"? This cannot be undone.',
    //@plant-en
  },
};

export default dictionaries;
