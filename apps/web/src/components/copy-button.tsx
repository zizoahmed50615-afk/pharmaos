'use client';

import { Button } from '@pharmaos/ui';

import { t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

/**
 * Copy a value a person has to transcribe: the device code, a file name.
 *
 * Why it exists: the licence screen tells a pharmacist «انسخ كود الجهاز أعلاه» and then shows a
 * centred Latin string with no selection affordance - the one value on the screen they must get
 * exactly right, on the way into a message to the vendor. A copy control with a confirmation is
 * the difference between a code that travels intact and one that travels with an O for a 0.
 */
export function CopyButton({
  value,
  label,
  className,
}: {
  value: string;
  label: string;
  className?: string;
}) {
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      // 44px minimum: copying the device code is the one thing a manager does most on the licence
      // screen, and it had the smallest target on it (measured 36px at both widths).
      className={className ? `min-h-11 ${className}` : 'min-h-11'}
      aria-label={label}
      onClick={() => {
        void navigator.clipboard.writeText(value).then(
          () => toast.success(t('common.copied')),
          () => toast.error(t('common.copy_failed')),
        );
      }}
    >
      {t('common.copy')}
    </Button>
  );
}
