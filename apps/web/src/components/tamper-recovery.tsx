'use client';

import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';

import { Badge, Button, Input, Label, Modal } from '@pharmaos/ui';

import {
  ApiRequestError,
  acceptDamagedHistory,
  acceptRestoredHistory,
  clearLicenseTamper,
  getLicenseClearances,
  getLicenseTamper,
  readTamperRefusal,
  type LicenseClearance,
  type TamperRefusal,
} from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { useAuth } from '@/lib/auth-store';
import { toast } from '@/lib/toast-store';

/**
 * Tamper recovery (20261218000500): clearing a licence flag is a person's act.
 *
 * WHERE THIS LIVES, AND WHY IT MOVED. It was built inside the settings page's licence card,
 * and it could never be rendered there: the shell gates the whole app on the SAME
 * `['license-status']` query the card read (app/(app)/layout.tsx), so the moment the status is
 * `tamper` the shell replaces every page - settings included - with the licence screen. One
 * cache entry, one gate: the card was unreachable by construction. The API had already put the
 * recovery routes on the pre-lock allowlist for exactly this reason, so the screen it belongs on
 * is the one a flagged device actually reaches.
 *
 * THREE CONDITIONS OF THREE DIFFERENT KINDS, and the screen has to say so. Two are things the
 * person writes - their own password and a written reason - and one is a state of the device:
 * the clock must have passed the high-water mark the licence recorded. The three are listed as
 * three, each with its own state, and the control that starts the act is offered only when all
 * three can hold - with the reason it cannot, under it, when it cannot.
 *
 * THE CONFIRMATION SHOWS THE RECORD. It asks for a password and a reason on an action that goes
 * into the audit log, so it prints the line that is about to be written - device code, name,
 * time, reason - rather than asking a person to sign something they cannot read.
 */
export function TamperRecovery({
  hwid,
  onCleared,
  onRetry,
}: {
  hwid?: string | null;
  onCleared?: () => void;
  onRetry?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState('');
  const [reason, setReason] = useState('');
  const [waiting, setWaiting] = useState<string | null>(null);
  // A refusal that names a cause. It is kept as the server sent it: the numbers the screen shows
  // are the numbers the acceptance asks a person to type back, so nothing here recomputes them.
  const [refusal, setRefusal] = useState<TamperRefusal | null>(null);

  const userName = useAuth((s) => s.user?.full_name ?? s.user?.username ?? '');
  // THE RECORD, ON THE SAME SCREEN AS THE ACT. An audit row that only a vendor can read is a log,
  // not an audit: the person who may authorise a clear is the person who has to be able to see what
  // was cleared before, by whom and why. It reads the product's own history route.
  const historyQuery = useQuery({
    queryKey: ['license-clearances'],
    queryFn: getLicenseClearances,
    retry: false,
  });
  const clearances: LicenseClearance[] = historyQuery.data?.clearances ?? [];
  const stateQuery = useQuery({ queryKey: ['license-tamper'], queryFn: getLicenseTamper });
  const waitingUntil = waiting ?? stateQuery.data?.waiting_until ?? null;
  // The API sends an instant (ISO 8601). A pharmacist reading "2026-12-20T09:00:00+02:00" in the
  // middle of an Arabic sentence is reading a machine's field, not a time they can act on.
  const waitingLabel = (() => {
    if (!waitingUntil) return null;
    const at = new Date(waitingUntil);
    return Number.isNaN(at.getTime()) ? waitingUntil : formatDateTime(at);
  })();
  const clockState = stateQuery.isLoading ? 'checking' : waitingUntil ? 'waiting' : 'met';
  // THE CAUSE WITHOUT PRESSING ANYTHING. The API now sends the cause with the state, so a person who
  // has only opened the screen is told why the flag stands. Before this, the explanation existed only
  // in the refusal to a clear - an explanation you have to earn by pressing a button is not one.
  const standingRefusal =
    refusal ?? (stateQuery.data?.cause ? readTamperRefusal(stateQuery.data) : null);

  const mutation = useMutation({
    mutationFn: () => clearLicenseTamper({ password, reason }),
    onSuccess: () => {
      toast.success(t('settings.software_license.tamper_done'));
      setOpen(false);
      setPassword('');
      setReason('');
      setWaiting(null);
      onCleared?.();
    },
    onError: (error) => {
      const details = error instanceof ApiRequestError ? error.details : null;
      const parsed = readTamperRefusal(details);
      // A cause that still stands is not the clock: it is the licence record itself, and the only
      // way past it is the matching acceptance, offered separately below. Saying "wait" to a
      // damaged record would be the screen promising something the route will refuse again.
      if (parsed.cause !== 'unknown' || parsed.can_accept) {
        setRefusal(parsed);
        setWaiting(parsed.waiting_until);
        setOpen(false);
        return;
      }
      if (parsed.waiting_until) {
        setWaiting(parsed.waiting_until);
        setOpen(false);
        return;
      }
      toast.error(formatApiErrorMessage(error));
    },
  });

  const missing = password === '' ? 'password' : reason.trim() === '' ? 'reason' : null;

  return (
    <div
      role="alert"
      className="rounded-[var(--radius-md)] border border-danger-border bg-danger-soft p-3 text-start"
    >
      <p className="text-sm text-ink">{t('settings.software_license.tamper_intro')}</p>

      <ul className="mt-2 space-y-2">
        {/* THE BADGE NAMES THE KIND. It used to repeat the sentence's own closing words
            («في نافذة التأكيد»), so it read as a highlighted phrase rather than as a label naming
            what sort of condition this is - and at 390 it wrapped to its own line and looked like an
            unlabelled second element. The clock row keeps its STATE chip; these two carry their
            kind. */}
        {/* THE CHIP SLOT ANSWERS ONE QUESTION ON EVERY ROW: does this condition hold yet? It used to
            answer two - the first two rows reported a KIND («شرط مكتوب») and the third reported a
            STATE («متحقق الآن») - so the same slot meant two different things and only the prose said
            which. The kind now lives in the sentence, where it reads as a sentence, and the chip is a
            state on all three. */}
        <Requirement
          text={t('settings.software_license.tamper_req_password')}
          state={
            password.trim() === '' ? (
              <Badge tone="warning">{t('settings.software_license.tamper_clock_not_met')}</Badge>
            ) : (
              <Badge tone="success">{t('settings.software_license.tamper_clock_ok')}</Badge>
            )
          }
        />
        <Requirement
          text={t('settings.software_license.tamper_req_reason')}
          state={
            reason.trim() === '' ? (
              <Badge tone="warning">{t('settings.software_license.tamper_clock_not_met')}</Badge>
            ) : (
              <Badge tone="success">{t('settings.software_license.tamper_clock_ok')}</Badge>
            )
          }
        />
        <Requirement
          text={t('settings.software_license.tamper_req_clock')}
          state={
            clockState === 'met' ? (
              <Badge tone="success">{t('settings.software_license.tamper_clock_ok')}</Badge>
            ) : clockState === 'waiting' ? (
              <Badge tone="warning">{t('settings.software_license.tamper_clock_not_met')}</Badge>
            ) : (
              <Badge tone="neutral">{t('settings.software_license.tamper_clock_checking')}</Badge>
            )
          }
        />
      </ul>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {/* A disabled control a person cannot read is a control they cannot identify, and the one
            a manager looks for when the screen is blocked should not be the faintest thing on it.
            Measured on the shared disabled style: the whole element carries `disabled:opacity-60`,
            so the label's colour is dimmed after it is set - the muted ink on the surface fill
            reached 2.87:1 in light, not the 7.24:1 the colour alone would give, and 4.32:1 in
            dark. Two changes, both in this file rather than in the shared primitive: the disabled
            state keeps full opacity so the ink is the ink that was chosen, and the pill takes a
            border in that same muted ink so its edge says "a control that is off" instead of
            relying on a fill that is one shade off the card behind it (#f8fafc on #fef2f2).
            Label 7.24:1 light and 9.82:1 dark; border 6.6:1 against the card, measured on the
            rendered page. */}
        <Button
          type="button"
          variant="danger"
          className="disabled:border disabled:border-ink-muted disabled:text-ink-muted disabled:opacity-100"
          disabled={clockState !== 'met'}
          onClick={() => setOpen(true)}
          data-tamper-clear=""
        >
          {t('settings.software_license.tamper_clear')}
        </Button>
        {/* THE MOST PROMINENT CONTROL ON THE SCREEN SAYS WHAT IT DOES. Step 3 below states the
            licence route's outcome; nothing stated this one's, so a manager had to press the red
            button to find out whether it lifts the block, whether the licence survives, or whether a
            developer is involved. One line, under the control it describes. */}
        <p className="mt-1 basis-full text-xs text-ink-muted">
          {t('settings.software_license.tamper_clear_does')}
        </p>
        {/* The retry belongs beside the control it is about: the waiting sentence used to tell the
            person to retry while the retry button sat two blocks further down the page. */}
        {clockState === 'waiting' && onRetry && (
          <Button type="button" variant="outline" onClick={onRetry}>
            {t('settings.software_license.tamper_recheck')}
          </Button>
        )}
      </div>
      {/* The disabled control's reason, under it, in the same block. The label stays at full ink:
          a disabled control a person cannot read is not a disabled control, it is a missing one. */}
      {clearances.length > 0 && (
        <div className="mt-3 rounded-[var(--radius-md)] border border-border bg-panel p-3">
          <p className="text-xs font-medium text-ink">
            {t('settings.software_license.tamper_history_title')}
          </p>
          <ul className="mt-2 space-y-2">
            {clearances.slice(0, 5).map((row) => (
              <li key={`${row.at}-${row.by_user_id ?? 'x'}`} className="text-xs text-ink-muted">
                <span className="text-ink">
                  {row.by_username ?? t('settings.software_license.tamper_history_unknown')}
                </span>
                {' · '}
                <span dir="auto" className="tabular-nums">
                  {formatDateTime(row.at)}
                </span>
                {row.reason ? <span className="mt-0.5 block text-ink">{row.reason}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      )}
      {standingRefusal && (
        <TamperCause
          refusal={standingRefusal}
          onAccepted={() => {
            setRefusal(null);
            setWaiting(null);
            onCleared?.();
          }}
        />
      )}

      {clockState === 'waiting' && waitingLabel && (
        <p className="mt-2 text-sm text-ink">
          {t('settings.software_license.tamper_waiting_reason')}{' '}
          <span dir="auto" className="whitespace-nowrap font-medium tabular-nums">
            {waitingLabel}.
          </span>{' '}
          {t('settings.software_license.tamper_waiting_why')}
        </p>
      )}
      {/* WHAT THE SCREEN WAS HIDING. It said what it was waiting for and not that the wait cannot
          end: the date is restored from this device's own recorded clock history on every boot, so no
          setting, no restart and no new licence file of the same or older date moves it. A manager who
          is told that makes one call; a manager who is not concludes the product is broken and chases
          it for a week. The term of the licence is untouched by the reset, and the sentence says so,
          because that is the part a reader will assume the opposite of. */}
      {clockState === 'waiting' && (
        <p className="mt-2 text-xs text-ink-muted">
          {t('settings.software_license.tamper_waiting_stuck')}
        </p>
      )}

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title={t('settings.software_license.tamper_dialog_title')}
      >
        <div className="space-y-3">
          {/* WHAT IS ABOUT TO BE WRITTEN. A destructive, on-the-record action that asks for a
              password and a reason and never shows the record is asking a person to sign
              something they cannot read. */}
          <div className="rounded-[var(--radius-md)] border border-border bg-surface p-3 text-xs text-ink">
            <p className="font-medium text-ink">
              {t('settings.software_license.tamper_record_title')}
            </p>
            <dl className="mt-1 space-y-0.5">
              <div className="flex justify-between gap-2">
                <dt className="text-ink-muted">{t('shell.hwid')}</dt>
                <dd dir="ltr" className="font-mono tabular-nums">
                  {hwid ?? t('settings.software_license.na')}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-ink-muted">
                  {t('settings.software_license.tamper_record_who')}
                </dt>
                <dd>{userName}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-ink-muted">
                  {t('settings.software_license.tamper_record_when')}
                </dt>
                <dd className="tabular-nums">{formatDateTime(new Date())}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-ink-muted">
                  {t('settings.software_license.tamper_record_reason')}
                </dt>
                <dd>{reason.trim() || t('settings.software_license.tamper_record_empty')}</dd>
              </div>
            </dl>
          </div>

          <div className="space-y-1">
            <Label htmlFor="tamper-password">
              {t('settings.software_license.tamper_password')}
              <span aria-hidden className="ms-0.5 text-danger">
                *
              </span>
            </Label>
            <Input
              id="tamper-password"
              type="password"
              required
              aria-label={t('settings.software_license.tamper_password')}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoFocus
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="tamper-reason">
              {t('settings.software_license.tamper_reason')}
              <span aria-hidden className="ms-0.5 text-danger">
                *
              </span>
            </Label>
            <Input
              id="tamper-reason"
              type="text"
              required
              aria-label={t('settings.software_license.tamper_reason')}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-4">
            {/* What is missing, where the control is - not a clause in the body. */}
            <p className="min-w-0 text-xs text-ink-muted">
              {missing === 'password'
                ? t('settings.software_license.tamper_missing_password')
                : missing === 'reason'
                  ? t('settings.software_license.tamper_missing_reason')
                  : ''}
            </p>
            {/* At 390 the row had no width to spare, so the destructive button's own label broke
                in two ("امسح" / "العلامة") - a control that cannot say its verb on one line reads
                as two controls. The row wraps the buttons to their own line instead. */}
            <div className="flex shrink-0 gap-2">
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>
                {t('common.cancel')}
              </Button>
              <Button
                type="button"
                variant="danger"
                className="whitespace-nowrap"
                disabled={missing !== null || mutation.isPending}
                onClick={() => mutation.mutate()}
                data-tamper-confirm=""
              >
                {t('settings.software_license.tamper_submit')}
              </Button>
            </div>
          </div>
        </div>
      </Modal>
    </div>
  );
}

/** One condition, with the state it is in beside it: the point of the block is that the three
 *  are not the same kind of thing, so they are not three identical rows of a form. */
/**
 * WHAT THE REFUSAL SAID, AND THE ONE ACT THAT CAN ANSWER IT.
 *
 * Two acts exist for a record that is damaged or restored from an older backup, and neither is a
 * way past a refusal: each is its own deliberate step with its own confirmation of what is being
 * accepted, its own password and its own written reason, and each writes its own audit row.
 *
 * `store_corrupt` has no control here at all. A MAC or parse failure has no ordinary cause, so it is
 * corruption or tampering, and neither is a pharmacy's to accept away - the message is support.
 *
 * The numbers are the server's, shown as sent and typed back unchanged.
 */
function TamperCause({ refusal, onAccepted }: { refusal: TamperRefusal; onAccepted: () => void }) {
  const [password, setPassword] = useState('');
  const [reason, setReason] = useState('');
  const [confirm, setConfirm] = useState('');

  const chainCase = refusal.cause === 'chain_damaged';
  const storeCase = refusal.cause === 'store_ahead';
  // A MISSING MIRROR IS NOT A SUPPORT CASE. Its cure already exists on this screen - a registered
  // manager's own password and a written reason - so sending it to support would hide the one route
  // out behind a ticket. It offers no ACCEPTANCE step (there is nothing to accept), which is why it
  // is separated from both the accept panels and the support sentence.
  const missingCase = refusal.cause === 'store_missing';
  const supportOnly =
    refusal.cause === 'store_corrupt' ||
    (!refusal.can_accept && !chainCase && !storeCase && !missingCase);

  const expected = chainCase ? refusal.first_bad_seq : refusal.claimed_head_seq;
  const confirmEmpty = confirm.trim() === '';
  const confirmMatches = expected !== null && !confirmEmpty && Number(confirm.trim()) === expected;
  // THE FIRST MISSING THING IN THE ORDER THE FIELDS APPEAR. The hint used to name the password while
  // the confirm field above it was also empty, which teaches a person to fill one and then wonder
  // why the button is still dead. The fields run confirm, password, reason, so the hint does too.
  const missing = confirmEmpty
    ? 'confirm_empty'
    : !confirmMatches
      ? 'confirm'
      : password === ''
        ? 'password'
        : reason.trim() === ''
          ? 'reason'
          : null;

  const mutation = useMutation({
    mutationFn: () => {
      if (chainCase) {
        return acceptDamagedHistory({
          password,
          reason,
          confirmFirstBadSeq: expected as number,
        });
      }
      return acceptRestoredHistory({
        password,
        reason,
        confirmStoreHeadSeq: expected as number,
      });
    },
    onSuccess: () => {
      toast.success(t('settings.software_license.tamper_accept_done'));
      setPassword('');
      setReason('');
      setConfirm('');
      onAccepted();
    },
    onError: (error) => toast.error(formatApiErrorMessage(error)),
  });

  return (
    <div className="mt-3 rounded-[var(--radius-md)] border border-warning/50 bg-warning-soft p-3 text-start">
      <p className="text-sm text-ink">
        {refusal.cause === 'chain_damaged'
          ? t('settings.software_license.tamper_cause_chain', {
              seq: String(refusal.first_bad_seq ?? '—'),
              failure: refusal.failure ?? '—',
            })
          : refusal.cause === 'store_ahead'
            ? t('settings.software_license.tamper_cause_store', {
                stores: refusal.stores.length
                  ? refusal.stores.join(t('common.list_separator'))
                  : '—',
                claimed: String(refusal.claimed_head_seq ?? '—'),
                db: String(refusal.db_head_seq ?? '—'),
              })
            : refusal.cause === 'store_corrupt'
              ? t('settings.software_license.tamper_cause_corrupt')
              : refusal.cause === 'clock_behind'
                ? t('settings.software_license.tamper_cause_clock', {
                    until: refusal.waiting_until ?? '—',
                  })
                : refusal.cause === 'key_unavailable'
                  ? t('settings.software_license.tamper_cause_key')
                  : refusal.cause === 'chain_unreadable'
                    ? t('settings.software_license.tamper_cause_unreadable')
                    : refusal.cause === 'mirror_forged'
                      ? t('settings.software_license.tamper_cause_mirror_forged')
                      : refusal.cause === 'store_missing'
                        ? t('settings.software_license.tamper_cause_store_missing', {
                            stores: refusal.stores.length
                  ? refusal.stores.join(t('common.list_separator'))
                  : '—',
                          })
                        : t('settings.software_license.tamper_cause_unknown')}
      </p>

      {missingCase ? (
        <p className="mt-2 text-sm font-medium text-ink">
          {t('settings.software_license.tamper_cause_store_missing_next')}
        </p>
      ) : supportOnly ? (
        <p className="mt-2 text-sm font-medium text-danger-ink">
          {refusal.cause === 'key_unavailable' || refusal.cause === 'chain_unreadable'
            ? t('settings.software_license.tamper_support_generic')
            : refusal.cause === 'mirror_forged'
              ? t('settings.software_license.tamper_support_mirror_forged')
              : t('settings.software_license.tamper_corrupt_support')}
        </p>
      ) : (
        <div className="mt-3 space-y-2">
          <p className="text-sm font-medium text-ink">
            {chainCase
              ? t('settings.software_license.tamper_accept_chain_title')
              : t('settings.software_license.tamper_accept_store_title')}
          </p>
          <p className="text-xs text-ink-muted">
            {chainCase
              ? t('settings.software_license.tamper_accept_chain_body', {
                  seq: String(expected ?? '—'),
                })
              : t('settings.software_license.tamper_accept_store_body', {
                  claimed: String(refusal.claimed_head_seq ?? '—'),
                  db: String(refusal.db_head_seq ?? '—'),
                })}
          </p>
          <div className="space-y-1">
            <Label htmlFor="tamper-accept-confirm">
              {chainCase
                ? t('settings.software_license.tamper_accept_confirm_seq')
                : t('settings.software_license.tamper_accept_confirm_store')}
            </Label>
            <Input
              id="tamper-accept-confirm"
              type="text"
              inputMode="numeric"
              dir="ltr"
              className="tabular-nums"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              aria-label={t('settings.software_license.tamper_accept_confirm_seq')}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="tamper-accept-password">
              {t('settings.software_license.tamper_password')}
            </Label>
            <Input
              id="tamper-accept-password"
              aria-label={t('settings.software_license.tamper_password')}
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          <div className="space-y-1">
            {/* NOT «سبب المسح». This act accepts a record; calling its reason the clear's reason
                tells a person they are doing the other thing. */}
            <Label htmlFor="tamper-accept-reason">
              {t('settings.software_license.tamper_accept_reason')}
            </Label>
            <Input
              id="tamper-accept-reason"
              aria-label={t('settings.software_license.tamper_accept_reason')}
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="min-w-0 text-xs text-ink-muted">
              {missing === 'confirm_empty'
                ? t('settings.software_license.tamper_accept_confirm_needed')
                : missing === 'confirm'
                  ? t('settings.software_license.tamper_accept_confirm_mismatch')
                  : missing === 'password'
                    ? t('settings.software_license.tamper_missing_password')
                    : missing === 'reason'
                      ? t('settings.software_license.tamper_missing_reason')
                      : ''}
            </p>
            <Button
              type="button"
              variant="danger"
              className="whitespace-nowrap"
              disabled={missing !== null || mutation.isPending}
              onClick={() => mutation.mutate()}
            >
              {t('settings.software_license.tamper_accept_submit')}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

function Requirement({ text, state }: { text: string; state: React.ReactNode }) {
  return (
    <li className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-[var(--radius-sm)] bg-panel/60 px-2 py-1.5">
      <span className="min-w-0 text-sm text-ink">{text}</span>
      <span className="shrink-0">{state}</span>
    </li>
  );
}
