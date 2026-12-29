import { t } from '@/lib/i18n';

// The five batch statuses the API sends. Anything else is a status this screen does not know, and
// saying so - with the code - is better than printing a dictionary key in the place a status goes.
export const KNOWN_BATCH_STATUS = [
  'active',
  'quarantined',
  'recalled',
  'expired',
  'depleted',
] as const;

export function statusLabelFor(status: string): string {
  return (KNOWN_BATCH_STATUS as readonly string[]).includes(status)
    ? t(`inventory.status_${status}`)
    : t('inventory.status_unrecognised', { status });
}
