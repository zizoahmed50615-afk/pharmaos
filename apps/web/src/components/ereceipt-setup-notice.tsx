'use client';

/**
 * The branch cannot issue an ETA e-receipt yet - said once per shift, on the till, blocking nothing.
 *
 * Two states wear this notice, and they are worded differently on purpose. A branch that HAS enrolled
 * but is missing part of its seller block or its device identity is told what to repair. A branch
 * that has never enrolled is invited to register: the authority requires an e-receipt for a pharmacy,
 * so "not enrolled" is a gap rather than a fault, and a cashier mid-sale is not the person who fills
 * in a registration form. The route answers both with the same `missing` list and separates them with
 * `enrolled`; the six-field list is shown only in the repair case, because the settings form is where
 * those fields are typed.
 *
 * Patches 17 and 18 took the refusals out of the sale and the print, because a tax-document problem
 * must not cost a sale: the patient is standing at the counter, and a receipt that reaches ETA a day
 * late is something the pharmacy can be told about. What those patches left behind is silence, and a
 * pharmacy in its first week needs to be told to finish setup while someone is standing there, not
 * discover it on the compliance screen the next day.
 *
 * So this is a notice and never a gate. It does not touch the cart, the total or the pay control, and
 * IT CANNOT BE DISMISSED. It used to be: one shift's silence, remembered in sessionStorage. That made
 * the notice a state the till could be in and a state it could be out of, and the round-6 capture
 * shipped with it absent from every frame while the manifest described the till as "shown with it
 * dismissed" - a state the brief rules out. A legal notice the cashier can put away is not a legal
 * notice, and a notice that exists only until someone presses a button is a notice nothing measures.
 *
 * The readiness is READ, never recomputed here: `missing` comes from the API, which builds it with
 * the same function the enrollment refusal uses. A second copy of those checks in the browser would
 * drift, and the copy that drifts is the one on the screen.
 *
 * The field names are translated rather than printed as they arrive. The API names each gap by its
 * settings column ("eta_address_region_city") because that is what a manager edits and what a log
 * should say; a cashier reading a till needs "المدينة". Unknown names fall back to the API's own
 * words, so a gap this list has not learned yet is still named rather than dropped.
 */

import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';

import { getEreceiptReadiness } from '@/lib/api';
import { t } from '@/lib/i18n';

/** Settings column -> the suffix of its i18n key. The key is built as a template so the i18n gate
 *  can check it against the dictionary instead of having to take our word for it. */
const FIELD_KEYS: Record<string, string> = {
  eta_branch_code: 'branch_code',
  eta_activity_code: 'activity_code',
  eta_address_country: 'country',
  eta_address_governate: 'governate',
  eta_address_region_city: 'region_city',
  eta_address_street: 'street',
  eta_address_building_number: 'building_number',
  tax_registration_no: 'tax_no',
};

/** "seller block, branch X: eta_branch_code (seller.branchCode)" -> "eta_branch_code". */
function fieldName(item: string): string {
  return (item.split(':').pop() ?? item).split(' (')[0]?.trim() ?? item;
}

export function EreceiptSetupNotice({
  branchId,
}: {
  branchId: string;
  /** The open cash session. No longer decides anything: dismissal was removed, so the notice shows
   *  for as long as the branch is not ready. Kept in the signature so callers do not change. */
  shiftId?: string | null;
}) {
  const readiness = useQuery({
    queryKey: ['ereceipt-readiness', branchId],
    queryFn: () => getEreceiptReadiness(branchId),
    enabled: branchId.length > 0,
    staleTime: 5 * 60 * 1000,
  });

  const data = readiness.data;
  // A NOTICE THAT FAILS CLOSED IS A NOTICE THAT ISN'T THERE. This used to return null
  // whenever the readiness query errored, so the one moment the branch might genuinely
  // be unready - the API not answering - was the moment the legal notice vanished, and
  // nothing on the screen or in the manifest said why. An error now shows the invitation
  // without the field list, which is the sentence that still holds when the detail does
  // not load.
  const unknown = readiness.isError || !data;
  if (!unknown && data.ready) return null;

  // Not enrolled is its own sentence, not a louder version of the repair one. The branch has not
  // registered with the authority yet, so the person at the counter is invited to start that, and
  // the list of registration fields is left to the settings form where they are typed. It is no
  // longer silent: a branch that cannot issue a compliant e-receipt is exactly what the till must
  // say, because the authority requires one for a pharmacy. Invitation, not fault.
  const notEnrolled = unknown || !data!.enrolled;
  const missing = unknown ? [] : data!.missing;
  const isDevice = (item: string) => item.toLowerCase().includes('device serial');
  // Three things a gap can be, and they need three different sentences because the person who can
  // fix them is not the same person. Device identity first: without it nothing can be issued at all,
  // and it is an activation problem, not a settings form - the API says so in its own words, and it
  // is the one gap whose fix is not on the settings screen.
  const deviceMissing = !notEnrolled && missing.some(isDevice);
  // The tax number has a sentence of its own, already shared with the receipt band
  // (receipt.tax_no_missing), so the common case reads like the paper instead of like a log line.
  const taxNoMissing =
    !notEnrolled && missing.some((item) => fieldName(item) === 'tax_registration_no');
  const others = missing.filter(
    (item) => fieldName(item) !== 'tax_registration_no' && !isDevice(item),
  );
  const labels = notEnrolled
    ? []
    : (taxNoMissing ? others : missing.filter((item) => !isDevice(item))).map((item) => {
        const key = FIELD_KEYS[fieldName(item)];
        return key ? t(`pos.ereceipt_setup.field.${key}`) : fieldName(item);
      });

  return (
    <div
      role="status"
      data-ereceipt-setup-notice=""
      {...(taxNoMissing ? { 'data-pos-missing-tax-no': '' } : {})}
      // AT 390 THE NOTICE IS ONE LINE. It cost 120px of a 200px cart viewport - a setup warning
      // that repeats on every screen was taking the room a second cart line needs. The title and
      // both actions stay; the body sentence is the one part that can wait for a wider screen,
      // because the actions say what to do with it.
      className="flex flex-col gap-1 rounded-[var(--radius-md)] border border-warning bg-warning-soft px-3 py-2 text-sm text-warning-ink max-sm:flex-row max-sm:flex-wrap max-sm:items-center max-sm:gap-x-2 max-sm:py-1 max-sm:text-xs"
    >
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="font-semibold">
          {notEnrolled
            ? t('pos.ereceipt_setup.enroll_title')
            : deviceMissing
              ? t('pos.ereceipt_setup.device_title')
              : t('pos.ereceipt_setup.title')}
        </span>
        {/* A separator, not a space: the title is bold and the body is not, and the two ran together
            into one long sentence that read as though the branch being unready were a clause of the
            sentence about selling. Below 640 it is hidden: the two parts are on different lines
            there, the weight difference already separates them, and a dot with nothing after it on
            the same line reads as a stray mark. Not a full stop either - that would read as the end
            of the sentence and make the body look like a new one. */}
        <span aria-hidden="true" className="hidden text-ink-muted sm:inline">
          ·
        </span>
        {/* THE CLAUSE IS NOT DROPPED AT 390 ANY MORE. It was max-sm:hidden, so a pharmacist at a
            phone-sized counter read the title and the action and never learned where registration
            lives or that it takes minutes - the narrow width silently discarding information, which
            is the same class as a label that goes missing. The band is allowed to grow; it wraps. */}
        <span>
          {notEnrolled
            ? t('pos.ereceipt_setup.enroll_body')
            : deviceMissing
              ? t('pos.ereceipt_setup.device_body')
              : taxNoMissing
                ? t('receipt.tax_no_missing')
                : t('pos.ereceipt_setup.body')}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs max-sm:flex-nowrap">
        {labels.length > 0 && (
          <span data-ereceipt-setup-fields="">
            {t('pos.ereceipt_setup.missing_label')} {labels.join('، ')}
          </span>
        )}
        <Link
          data-ereceipt-setup-action=""
          href={deviceMissing ? '/setup' : '/settings'}
          /* 60x19 MEASURED. This is the control a pharmacy has to press to become legally
             compliant, and it was the smallest target on the screen - a bare word with no box.
             It keeps reading as a link and gains a 44px hit area. */
          className="inline-flex min-h-11 items-center px-1 font-semibold text-primary-700 hover:underline"
        >
          {notEnrolled
            ? t('pos.ereceipt_setup.enroll_action')
            : deviceMissing
              ? t('pos.ereceipt_setup.device_action')
              : t('pos.ereceipt_setup.action')}
        </Link>
      </div>
    </div>
  );
}
