/** Fixture dictionary — the shape apps/mobile uses: Arabic only, const export. */
export const ar = {
  'app.title': 'فارماس',
  'state.minutes_ago': 'منذ {n} دقيقة',
  'card.sales_today': 'مبيعات اليوم',
  'barcode.shelf': 'الرف',
  //@plant-mobile
} as const;

export type MessageKey = keyof typeof ar;

export function t(key: string): string {
  return (ar as Record<string, string>)[key] ?? key;
}
