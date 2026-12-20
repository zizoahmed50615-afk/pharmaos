'use client';

import { Button, Spinner } from '@pharmaos/ui';

import { Code, Fact } from '@/components/about-facts';
import { t } from '@/lib/i18n';

/**
 * The licence card when the STATUS read failed - and the one fact that still has to come through.
 *
 * WHY THE CODE IS A SEPARATE READ. Every consumer of the hwid used to read it from
 * `GET /api/v1/license/status`, the exact endpoint whose failure produces this card. So the support
 * call that begins "open about and read me the code" failed on the one screen where something was
 * wrong, and the card could not tell "this device has no code" from "we could not read it". The code
 * now arrives from its own allowlisted read (`GET /api/v1/license/device`), which answers from the
 * server's snapshot with the hwid and nothing else - no state, no dates, no payload - and which the
 * status read's failure therefore does not touch.
 *
 * WHY IT IS ITS OWN COMPONENT. The failure branch has to be renderable on its own to be asserted on
 * its own; the frames prove what a pharmacist sees, and this proves the branch does not quietly lose
 * the code when a later change to the page's markup would.
 *
 * Three rules hold here, and each is a defect this card has already had:
 *
 *   1. THE CODE MUST NOT LAUNDER THE FAILURE. The sentence that names the failed read, the hint that
 *      says who to ask, and the retry all stay. A code printed under "cannot be read" is a fact added
 *      to a failure, never a substitute for it.
 *   2. THE THREE ANSWERS ARE THREE ANSWERS. A code, "could not be read", and "this device has no code"
 *      are different facts; a dash or a blank for all three is how a support call goes looking for a
 *      code that exists.
 *   3. NO `QueryError` HERE. Its general sentence ends by sending the reader to the diagnostics file,
 *      which sits behind `settings.view` - the permission the person reading this card does not hold.
 *      On the screen that exists for that person, a dead end is worse than a shorter sentence.
 */
export function LicenseReadFailed({
  deviceCode,
  deviceLoading,
  deviceFailed,
  onRetry,
}: {
  deviceCode: string | null;
  deviceLoading: boolean;
  deviceFailed: boolean;
  onRetry: () => void;
}) {
  return (
    <div className="space-y-2">
      <p className="text-ink-muted">{t('about.license_read_failed')}</p>
      <p className="text-sm text-ink-muted">{t('about.license_read_failed_hint')}</p>
      <dl className="space-y-2">
        <Fact label={t('about.license_device')}>
          {deviceCode ? (
            <Code>{deviceCode}</Code>
          ) : deviceLoading ? (
            <Spinner />
          ) : deviceFailed ? (
            // "We could not read it" is not "this device has no code": the row keeps its label and
            // says which of the two happened, in the shell's own words for the same fact.
            <span className="font-normal text-ink-muted">{t('shell.hwid_unavailable')}</span>
          ) : (
            <span className="font-normal text-ink-muted">{t('about.license_na')}</span>
          )}
        </Fact>
      </dl>
      <Button variant="outline" onClick={onRetry}>
        {t('common.retry')}
      </Button>
    </div>
  );
}
