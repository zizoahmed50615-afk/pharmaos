'use client';

/**
 * Your settings - the route every signed-in role can open.
 *
 * WHY IT IS A ROUTE AND NOT A SECTION OF /settings. /settings is the pharmacy's: branch data, tax
 * registration, the licence. It is gated at settings.view, and a cashier who opens it gets «ليست
 * لديك صلاحية لهذا الإجراء» - which is correct. But the theme, the text size and the language are
 * the person's, and a cashier who cannot read the screen at their own size is a defect, not a
 * permission. So the two kinds of settings are two surfaces: this one carries nothing the pharmacy
 * owns, and there is no field here for a later edit to leak. Absent, not hidden - the same rule as
 * the system section, applied to the route.
 *
 * No permission is checked here on purpose. There is no code to hold: the endpoint behind it
 * (/api/v1/me/preferences) answers for the session's own user and nobody else.
 */

import { PageHeader } from '@pharmaos/ui';

import { AppSettingsCard } from '@/components/app-settings-card';
import { ChangePasswordCard } from '@/components/change-password-card';
import { TotpCard } from '@/components/totp-card';
import { t } from '@/lib/i18n';

export default function MySettingsPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader title={t('my_settings.title')} />
      <p className="text-sm text-[var(--text-muted)]">{t('my_settings.intro')}</p>
      <AppSettingsCard />

      {/*
        THE ACCOUNT ITSELF, AND WHY IT IS HERE RATHER THAN ON /settings.
        A password and a second factor were only reachable from /settings, which is gated at
        settings.view - so a cashier, a pharmacist, a viewer and a data_entry could not rotate
        their own credential at all. A credential only an administrator can change is a credential
        that stays compromised longer than it should. The endpoints behind both cards already
        answer for the session's own user (POST /auth/password/change, POST /auth/totp/*), and
        neither carries a permission code, so this is the surface catching up with the API.
      */}
      <section aria-labelledby="my-account" className="space-y-6 pt-2">
        <div className="space-y-1">
          <h2 id="my-account" className="text-lg font-semibold text-ink">
            {t('my_settings.account_title')}
          </h2>
          <p className="text-sm text-ink-muted">{t('my_settings.account_hint')}</p>
        </div>
        <ChangePasswordCard />
        <TotpCard />
      </section>
    </div>
  );
}
