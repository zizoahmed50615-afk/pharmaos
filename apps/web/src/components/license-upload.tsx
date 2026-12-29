'use client';

import { useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';

import { Button } from '@pharmaos/ui';

import { ApiRequestError, activateLicense, readFailure, type FailureFacts } from '@/lib/api';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { type LicenseFacts, licenseStatusKey } from '@/lib/license-status-copy';
import { toast } from '@/lib/toast-store';

/** The gate enforces 64 KiB — checked client-side first (UX rules). */
export const MAX_LICENSE_BYTES = 64 * 1024;

/**
 * Shared .license upload → POST /license/activate.
 * The endpoint reads the RAW request body, so the file goes as octet-stream,
 * NOT multipart/JSON. Allowlisted pre-session: usable from the license gate,
 * the login page, and settings alike.
 */
/**
 * The sentence a failed activation leaves on the screen. It exists as a function of the error alone so
 * that a refusal WITHOUT structured details still has words: the version this replaced derived the
 * sentence from `readFailure(details)`, so an error the API did not classify in details produced no
 * sentence and nothing was rendered at all - the pharmacist was told for three seconds and then the
 * screen looked like nothing had happened.
 */
export function refusalSentence(error: unknown): string {
  const facts = error instanceof ApiRequestError ? readFailure(error.details) : null;
  if (facts) return t(`settings.software_license.fail_${facts.failureClass}`);
  if (error instanceof ApiRequestError) return formatApiErrorMessage(error);
  return formatApiErrorMessage(error);
}

/**
 * The record under the control. `refusal` is the sentence; `failure` only adds the class-specific
 * incident line when the API supplied one. Either alone is enough to render, which is the point.
 */
export function LicenseRefusal({
  refusal,
  failure,
}: {
  refusal: string | null;
  failure: FailureFacts | null;
}) {
  if (!refusal && !failure) return null;
  const sentence =
    refusal ?? (failure ? t(`settings.software_license.fail_${failure.failureClass}`) : '');
  if (!sentence) return null;
  return (
    <p role="alert" className="mt-2 text-xs text-ink">
      {sentence}
      {failure?.incidentId && (
        <span className="mt-0.5 block text-ink-muted" dir="ltr">
          {t('settings.software_license.fail_incident', { id: failure.incidentId })}
        </span>
      )}
    </p>
  );
}

export function LicenseUploadButton({
  onActivated,
  className,
}: {
  onActivated?: () => void;
  className?: string;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  // An activation that fails on the device is the one error a first install cannot avoid, and a
  // toast disappears before anyone can write it down. It stays under the control, with its incident
  // id, until the next attempt.
  const [failure, setFailure] = useState<FailureFacts | null>(null);
  // Held apart from the facts, because the record on the screen must not depend on the API having
  // classified its own error. The toast announces the refusal; this is what stays.
  const [refusal, setRefusal] = useState<string | null>(null);

  const mut = useMutation({
    mutationFn: (file: File) => activateLicense(file),
    onSuccess: () => {
      setFailure(null);
      setRefusal(null);
      toast.success(t('settings.software_license.activated_ok'));
      onActivated?.();
    },
    onError: (e) => {
      setFailure(e instanceof ApiRequestError ? readFailure(e.details) : null);
      const sentence = refusalSentence(e);
      setRefusal(sentence);
      toast.error(sentence);
    },
  });

  const onFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    // A new attempt is the thing that clears the last refusal - not a timer.
    setFailure(null);
    setRefusal(null);
    if (file.size > MAX_LICENSE_BYTES) {
      toast.error(t('settings.software_license.too_large'));
      setRefusal(t('settings.software_license.too_large'));
      return;
    }
    mut.mutate(file);
  };

  return (
    <>
      {/* The input is display:none and only ever opened by the labelled button beside it, but a
          form control with no accessible name is still a control with no name to anything that
          enumerates the DOM. */}
      <input
        ref={fileRef}
        type="file"
        accept=".license"
        aria-label={t('settings.software_license.upload')}
        className="hidden"
        onChange={onFile}
      />
      <Button
        variant="outline"
        className={className}
        disabled={mut.isPending}
        onClick={() => fileRef.current?.click()}
      >
        {mut.isPending
          ? t('settings.software_license.activating')
          : t('settings.software_license.upload')}
      </Button>
      <LicenseRefusal refusal={refusal} failure={failure} />
    </>
  );
}

export function licenseStatusTone(
  status: string | null,
): 'success' | 'warning' | 'danger' | 'neutral' {
  switch (status) {
    case 'active':
      return 'success';
    case 'grace':
      return 'warning';
    case 'unlicensed':
      return 'neutral';
    default:
      return 'danger';
  }
}

//: Every sentence the licence card can show, keyed by the key the mapping chose.
//: Written as literal t() calls on purpose: a literal is what the i18n gate can
//: check, and a key that reached the screen without passing through this table
//: would be a sentence nobody verified. scripts/check-license-status-copy.mjs
//: asserts the mapping can only return keys that are in here.
const LICENSE_COPY: Record<string, () => string> = {
  'settings.software_license.st_active': () => t('settings.software_license.st_active'),
  'settings.software_license.st_grace': () => t('settings.software_license.st_grace'),
  'settings.software_license.st_unlicensed': () => t('settings.software_license.st_unlicensed'),
  'settings.software_license.st_read_only_expired': () =>
    t('settings.software_license.st_read_only_expired'),
  'settings.software_license.st_read_only_device': () =>
    t('settings.software_license.st_read_only_device'),
  'settings.software_license.st_read_only_unknown_chain': () =>
    t('settings.software_license.st_read_only_unknown_chain'),
  'settings.software_license.st_read_only_unspecified': () =>
    t('settings.software_license.st_read_only_unspecified'),
  'errors.E-LIC-006': () => t('errors.E-LIC-006'),
  'errors.E-LIC-007': () => t('errors.E-LIC-007'),
  'errors.E-LIC-008': () => t('errors.E-LIC-008'),
};

/** The sentence for a licence state.
 *
 * `facts` is the rest of the status payload, because read-only has more than one
 * cause and each one gets its own sentence. Omitting it is allowed and renders
 * the sentence that names no cause — never the expiry one, which is the claim the
 * old copy made on behalf of every read-only device. See lib/license-status-copy.
 */
export function licenseStatusLabel(status: string | null, facts?: LicenseFacts): string {
  const key = licenseStatusKey(status, facts);
  const render = LICENSE_COPY[key];
  if (render !== undefined) {
    return render();
  }
  // The mapping can only return keys in the table - scripts/check-license-status-copy.mjs
  // asserts it - so this line is unreachable in a passing tree. It is here because a card
  // that throws inside render says nothing at all, and a licence screen that says nothing
  // is worse than one that says "something is wrong with the licence".
  return t('errors.E-LIC-007');
}
