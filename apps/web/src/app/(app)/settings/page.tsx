'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Label,
  Select,
  Spinner,
  PageHeader,
  Icon,
  IconSlot,
  type IconName,
} from '@pharmaos/ui';
import { BackupKeyNotice } from '@/components/backup-key-notice';
import { SaveStateHint } from '@/components/save-state-hint';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import {
  ApiRequestError,
  createBranch,
  createManualBackup,
  exportBackupKey,
  getLicenseStatus,
  getSettings,
  getTaxProfile,
  listBranches,
  putSettings,
  restoreBackup,
  updateTaxProfile,
} from '@/lib/api';
import { SupportDiagnosticsCard } from '@/components/support-diagnostics-card';
import { QueryError } from '@/components/query-error';
import { counted, DAYS } from '@/lib/arabic-count';
import { Checkbox } from '@/components/checkbox-field';
import {
  LicenseUploadButton,
  licenseStatusLabel,
  licenseStatusTone,
} from '@/components/license-upload';
import { useAuth } from '@/lib/auth-store';
import { formatDate, formatDateTime } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import {
  hasChanges,
  labelOnlyFields,
  settingsPatch,
  type SettingsForm,
} from '@/lib/settings-patch';
import { toast } from '@/lib/toast-store';

// The rate arrives as a number and is edited in a text input, so the FORM holds it as the string
// the input needs and converts on the way in and out. One field, two representations, and the
// conversion is here rather than spread through the render. The shape and the save's body live in
// lib/settings-patch: a save sends only what the person changed (see that file for why).
type Form = SettingsForm;

const BLANK: Form = {
  pharmacy_name: '',
  pharmacy_logo: null,
  license_number: '',
  address: '',
  phone: '',
  tax_registration_no: '',
  eta_enrolled: false,
  // The ETA seller block starts empty: NULL is this product's "not filled in yet", and the readiness
  // route names every one of them until the manager types it in.
  eta_branch_code: '',
  eta_activity_code: '',
  eta_address_country: '',
  eta_address_governate: '',
  eta_address_region_city: '',
  eta_address_street: '',
  eta_address_building_number: '',
  // The EDA side: the site's location code. Null/empty until the pharmacy registers the site, which
  // is why the dispense report is refused by name rather than sent with the location missing.
  eda_location_code: '',
  return_policy: '',
  thank_you_message: '',
  paper_size: '80mm',
  show_pharmacist_signature: false,
  show_qr_code: false,
  max_discount_percent: '0',
};

export default function SettingsPage() {
  const qc = useQueryClient();
  const canEdit = useAuth((s) => s.hasPermission('settings.edit'));
  // TWO SCOPES, AND THE PAGE NAMES BOTH. «إعداداتك» is the person's own view of the device (theme,
  // font size, colour) and every role gets it. «إعدادات النظام» is the pharmacy's - branch data, tax,
  // backups, licence - and settings.edit is the owner's grant alone (packages/shared/src/permissions.ts).
  // For anyone else that section is ABSENT, not hidden or disabled: a cashier's page must not carry the
  // system strings at all, so nothing here can be revealed by a CSS change, a stale tab or a screenshot.
  const isSystemOwner = canEdit;
  const [form, setForm] = useState<Form>(BLANK);
  // What the row looked like when it arrived. The save's body is the difference between this
  // and the form, so a field the person did not touch is never sent - including one the answer
  // did not carry, which used to travel as empty and clear a real value.
  const [baseline, setBaseline] = useState<Form>(BLANK);
  const [newBranchName, setNewBranchName] = useState('');

  const branchesQuery = useQuery({ queryKey: ['branches'], queryFn: listBranches });
  const branch = branchesQuery.data?.[0]; // Phase 1: single branch
  const branchId = branch?.id;

  const createBranchMut = useMutation({
    mutationFn: () => createBranch(newBranchName.trim()),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['branches'] });
      setNewBranchName('');
      toast.success(t('common.saved'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const settingsQuery = useQuery({
    queryKey: ['settings', branchId],
    queryFn: () => getSettings(branchId as string),
    enabled: !!branchId,
  });

  useEffect(() => {
    if (settingsQuery.data) {
      const { id: _id, branch_id: _b, ...rest } = settingsQuery.data;
      const seeded: Form = {
        ...BLANK,
        ...rest,
        max_discount_percent: String(settingsQuery.data.max_discount_percent),
      };
      setForm(seeded);
      setBaseline(seeded);
    }
  }, [settingsQuery.data]);

  const saveMut = useMutation({
    // Only what changed. The server reads an explicit null as "clear this field" (42f744a3),
    // so sending the whole form is not a harmless over-send: an untouched field the answer did
    // not carry would arrive as a clear and wipe the value on the row.
    mutationFn: () => putSettings(branchId as string, settingsPatch(form, baseline)),
    onSuccess: () => {
      toast.success(t('common.saved'));
      qc.invalidateQueries({ queryKey: ['settings', branchId] });
    },
    onError: (e) => {
      toast.error(formatApiErrorMessage(e));
      setForm((current) => ({
        ...current,
        eta_enrolled: settingsQuery.data?.eta_enrolled ?? false,
      }));
    },
  });

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-12">
        <Spinner />
      </div>
    );
  }

  if (branchesQuery.isError) {
    // The title stays: a refusal that arrives with no page chrome leaves the user
    // with no idea which screen refused them or how to get back.
    return (
      <div className="mx-auto max-w-3xl space-y-6">
        <PageHeader title={t('settings.title')} />
        <div className="mx-auto max-w-md space-y-4 py-12 text-center">
          <SupportDiagnosticsCard />
          <QueryError
            error={branchesQuery.error}
            onRetry={() => void branchesQuery.refetch()}
            fallbackKey="settings.load_error"
            size="md"
          />
        </div>
      </div>
    );
  }

  if (!branch) {
    return (
      <div className="mx-auto max-w-md py-12 text-center space-y-4">
        <SupportDiagnosticsCard />
        <p className="text-ink-muted font-medium">{t('settings.no_branch')}</p>
        {canEdit ? (
          <div className="flex flex-col gap-3 max-w-xs mx-auto">
            <Input
              value={newBranchName}
              placeholder={t('settings.branch_placeholder')}
              onChange={(e) => setNewBranchName(e.target.value)}
            />
            <Button
              disabled={createBranchMut.isPending || !newBranchName.trim()}
              onClick={() => createBranchMut.mutate()}
            >
              {createBranchMut.isPending ? t('users.creating') : t('settings.create_branch')}
            </Button>
          </div>
        ) : (
          <p className="text-xs text-ink-faint">{t('settings.readonly')}</p>
        )}
      </div>
    );
  }

  // The read has not come back yet. Without this the form rendered on BLANK defaults while
  // the real row was still on its way: a manager saw every field empty (their settings look
  // gone), could type into them, and lost the typing when the answer landed and re-seeded the
  // form. "Not yet" and "not filled in" must not look the same.
  if (settingsQuery.isLoading) {
    return (
      <div className="mx-auto max-w-3xl space-y-6">
        <PageHeader title={t('settings.title')} />
        <div className="flex justify-center py-12">
          <Spinner />
        </div>
      </div>
    );
  }

  // Settings load FAILED for an existing branch: never offer the save form on
  // BLANK defaults — an editor hitting Save here would wipe real settings.
  if (settingsQuery.isError) {
    return (
      <div className="mx-auto max-w-3xl space-y-6">
        <PageHeader title={t('settings.title')} />
        <div className="mx-auto max-w-md space-y-4 py-12 text-center">
          <SupportDiagnosticsCard />
          <QueryError
            error={settingsQuery.error}
            onRetry={() => void settingsQuery.refetch()}
            fallbackKey="settings.load_error"
            size="md"
          />
        </div>
      </div>
    );
  }

  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => ({ ...f, [k]: v }));
  // Whether the save has anything to send. A disabled Save with its reason beside it says the
  // same thing the request would: nothing changed.
  const dirty = hasChanges(form, baseline);

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader
        title={t('settings.title')}
        actions={
          <>{!canEdit && <span className="text-sm text-warning">{t('settings.readonly')}</span>}</>
        }
      />

      {/* WHAT THIS SCREEN IS FOR COMES FIRST. It opened with three account-security and
          diagnostic cards, so a manager who came to change the pharmacy's phone number met a
          password form, a TOTP panel and a support panel before a single setting - at 390 the
          first settings field sat below the fold, and the screen's most prominent element was a
          card that is not what anyone opens /settings for. The pharmacy's own settings lead; the
          account and the diagnostics, which a person visits rarely and deliberately, are at the
          end. F-08 still holds: the password card is not gated by canEdit. */}
      {/* SYSTEM SCOPE. Owner only, and absent rather than disabled for everyone else. */}
      {isSystemOwner && (
        <section aria-labelledby="scope-system" className="space-y-6">
          <ScopeHeading
            id="scope-system"
            icon="settings"
            title={t('settings.scope.system')}
            hint={t('settings.scope.system_hint')}
          />
          <GroupHeading
            id="group-branch"
            icon="branches"
            title={t('settings.group.branch_invoice')}
          />
          <Card>
            <CardHeader>
              <CardTitle className="text-base">{t('settings.branch')}</CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-2 gap-4 pt-0 text-sm">
              <Info label={t('settings.branch_name')} value={branch.name} />
              <Info label={t('settings.currency')} value={branch.currency_code} />
              <Info label={t('settings.country')} value={branch.country_code} />
            </CardContent>
          </Card>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              // A field still holding its own label is not a value to save: the receipt path
              // strips it, but storing it again would keep the row wrong for the next reader.
              // THE SENTENCE NAMES THE FIELD, because "one of the fields" tells a pharmacist the shape of
              // the problem and not the problem. The three fields that can hold their own label are the
              // three the dictionary already names, so the toast reuses those labels rather than growing a
              // second copy of them.
              const labelOnly = labelOnlyFields(form);
              if (labelOnly.length > 0) {
                // One literal per field rather than a lookup table: every key stays statically checkable,
                // which is what stops a renamed field from silently dropping the name out of the sentence.
                const first = labelOnly[0];
                // labelOnlyFields can only return a key FIELD_LABELS names, and that table has
                // exactly these three. The chain used to end in `: ''` and pass its params only when
                // the name was non-empty, so the branch nobody can reach was also the branch that
                // would render «{name}» literally in the sentence. check:token-params caught it as a
                // new unreadable call site (settings/page.tsx:314, 27 Dec 2026); the fix is the
                // exhaustive mapping, not a pin.
                const fieldName =
                  first === 'pharmacy_name'
                    ? t('settings.pharmacy_name')
                    : first === 'address'
                      ? t('settings.address')
                      : t('settings.license_number');
                toast.error(t('settings.label_only_value', { name: fieldName }));
                return;
              }
              saveMut.mutate();
            }}
          >
            <Card>
              <CardHeader>
                <CardTitle className="text-base">{t('settings.invoice_template')}</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-4 pt-0 sm:grid-cols-2">
                <FieldInput
                  label={t('settings.pharmacy_name')}
                  value={form.pharmacy_name}
                  onChange={(v) => set('pharmacy_name', v)}
                  disabled={!canEdit}
                  required
                />
                <FieldInput
                  label={t('settings.license_number')}
                  value={form.license_number ?? ''}
                  onChange={(v) => set('license_number', v)}
                  disabled={!canEdit}
                />
                <FieldInput
                  label={t('settings.address')}
                  value={form.address ?? ''}
                  onChange={(v) => set('address', v)}
                  disabled={!canEdit}
                />
                <FieldInput
                  label={t('settings.phone')}
                  value={form.phone ?? ''}
                  onChange={(v) => set('phone', v)}
                  disabled={!canEdit}
                  numeric
                />
                <FieldInput
                  label={t('settings.tax_registration_no')}
                  value={form.tax_registration_no ?? ''}
                  onChange={(v) => set('tax_registration_no', v)}
                  disabled={!canEdit}
                  numeric
                />
                <FieldInput
                  label={t('settings.thank_you_message')}
                  value={form.thank_you_message ?? ''}
                  onChange={(v) => set('thank_you_message', v)}
                  disabled={!canEdit}
                />
                <div className="flex flex-col gap-1.5">
                  <Label>{t('settings.paper_size')}</Label>
                  <Select
                    aria-label={t('settings.paper_size')}
                    value={form.paper_size}
                    disabled={!canEdit}
                    onChange={(e) => set('paper_size', e.target.value as Form['paper_size'])}
                  >
                    <option value="80mm">80mm</option>
                    <option value="A4">A4</option>
                    <option value="A5">A5</option>
                  </Select>
                </div>
              </CardContent>
            </Card>

            <Card className="mt-6">
              <CardHeader>
                <CardTitle className="text-base">{t('settings.pos_options')}</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-4 pt-0 sm:grid-cols-2">
                <FieldInput
                  label={t('settings.max_discount')}
                  value={form.max_discount_percent}
                  onChange={(v) => set('max_discount_percent', v)}
                  disabled={!canEdit}
                  numeric
                />
                <Checkbox
                  label={t('settings.show_qr_code')}
                  checked={form.show_qr_code}
                  onChange={(v) => set('show_qr_code', v)}
                  disabled={!canEdit}
                />
                <p className="text-xs text-ink-muted sm:col-span-2">
                  {t('settings.qr_requires_enrollment')}
                </p>
                <Checkbox
                  label={t('settings.eta_enrolled')}
                  checked={form.eta_enrolled}
                  onChange={(v) => set('eta_enrolled', v)}
                  disabled={!canEdit}
                />
                <p className="text-xs text-ink-muted sm:col-span-2">
                  {t('settings.eta_enrolled_hint')}
                </p>
                <Checkbox
                  label={t('settings.show_signature')}
                  checked={form.show_pharmacist_signature}
                  onChange={(v) => set('show_pharmacist_signature', v)}
                  disabled={!canEdit}
                />
              </CardContent>
            </Card>

            {/* The setup wizard's warning row links straight here, so the card needs an id:
                a reader told the ETA credentials are missing should land on the fields that
                take them, not at the top of a long page to hunt for them. */}
            <Card id="eta-seller" className="mt-6">
              <CardHeader>
                <CardTitle className="text-base">{t('settings.eta_seller_block')}</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-4 pt-0 sm:grid-cols-2">
                {/* The seller block the readiness route and the enrollment refusal both name. Until
                    this card existed the API accepted these seven fields and stored none of them, so
                    enrollment could never succeed for a real branch. */}
                <p className="text-xs text-ink-muted sm:col-span-2">
                  {t('settings.eta_seller_hint')}
                </p>
                <FieldInput
                  label={t('settings.eta_branch_code')}
                  value={form.eta_branch_code ?? ''}
                  onChange={(v) => set('eta_branch_code', v)}
                  disabled={!canEdit}
                />
                <FieldInput
                  label={t('settings.eta_activity_code')}
                  value={form.eta_activity_code ?? ''}
                  onChange={(v) => set('eta_activity_code', v)}
                  disabled={!canEdit}
                  numeric
                />
                <FieldInput
                  label={t('settings.eta_address_country')}
                  value={form.eta_address_country ?? ''}
                  onChange={(v) => set('eta_address_country', v)}
                  disabled={!canEdit}
                />
                <FieldInput
                  label={t('settings.eta_address_governate')}
                  value={form.eta_address_governate ?? ''}
                  onChange={(v) => set('eta_address_governate', v)}
                  disabled={!canEdit}
                />
                <FieldInput
                  label={t('settings.eta_address_region_city')}
                  value={form.eta_address_region_city ?? ''}
                  onChange={(v) => set('eta_address_region_city', v)}
                  disabled={!canEdit}
                />
                <FieldInput
                  label={t('settings.eta_address_street')}
                  value={form.eta_address_street ?? ''}
                  onChange={(v) => set('eta_address_street', v)}
                  disabled={!canEdit}
                />
                <FieldInput
                  label={t('settings.eta_address_building_number')}
                  value={form.eta_address_building_number ?? ''}
                  onChange={(v) => set('eta_address_building_number', v)}
                  disabled={!canEdit}
                />
              </CardContent>
            </Card>

            {/* The Drug Authority's registration, in its own card rather than an eighth field in
                the seller block above: that block is the Tax Authority's and is filled in from a
                different portal at a different time. A manager told "the branch has no EPTTS
                location code" should land on a card that is about the location code. */}
            <Card id="eda-location" className="mt-6">
              <CardHeader>
                <CardTitle className="text-base">{t('settings.eda_section')}</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 gap-4 pt-0 sm:grid-cols-2">
                <p className="text-xs text-ink-muted sm:col-span-2">
                  {t('settings.eda_location_hint')}
                </p>
                <FieldInput
                  label={t('settings.eda_location_code')}
                  value={form.eda_location_code ?? ''}
                  onChange={(v) => set('eda_location_code', v)}
                  disabled={!canEdit}
                  numeric
                />
              </CardContent>
            </Card>

            {canEdit && (
              <div className="mt-6 flex items-center justify-end gap-3">
                <SaveStateHint show={!dirty} />
                <Button type="submit" disabled={saveMut.isPending || !dirty}>
                  {t('common.save')}
                </Button>
              </div>
            )}
          </form>

          <GroupHeading id="group-tax" icon="tax" title={t('settings.group.tax')} />
          <TaxProfileCard branchId={branch.id} canEdit={canEdit} />

          <GroupHeading id="group-backup" icon="backup" title={t('settings.group.backup')} />
          <BackupManagementCard
            pharmacyName={form.pharmacy_name || branch.name}
            branchName={branch.name}
          />

          <GroupHeading id="group-licence" icon="licence" title={t('settings.group.licence')} />
          <SoftwareLicenseCard />
        </section>
      )}

      {/* SUPPORT, AND ONLY SUPPORT. The password and the second factor used to sit here, which put
          them behind settings.view: a cashier could not reach their own account security at all.
          They are on /my-settings now, where every signed-in role can open them. What is left is
          the diagnostics a support call asks for - an owner's tool, on the owner's screen. */}
      <section aria-labelledby="scope-support" className="space-y-6">
        <ScopeHeading
          id="scope-support"
          icon="support"
          title={t('settings.scope.support')}
          hint={t('settings.scope.support_hint')}
        />
        <SupportDiagnosticsCard />
      </section>
    </div>
  );
}

function BackupManagementCard({
  pharmacyName,
  branchName,
}: {
  pharmacyName: string;
  branchName: string;
}) {
  const qc = useQueryClient();
  const canBackup = useAuth((s) => s.hasPermission('settings.backup'));
  const [showRestore, setShowRestore] = useState(false);
  const [restoreFile, setRestoreFile] = useState<File | null>(null);
  const [password, setPassword] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const [showExportKey, setShowExportKey] = useState(false);
  const [keyPassword, setKeyPassword] = useState('');
  const [revealedKey, setRevealedKey] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      setRevealedKey(null);
      setKeyPassword('');
    };
  }, []);

  const createMut = useMutation({
    mutationFn: createManualBackup,
    onSuccess: (result) => toast.success(t('settings.backup.created', { file: result.file_name })),
    onError: (e) => toast.error(backupErrorMessage(e)),
  });

  const restoreMut = useMutation({
    mutationFn: () => {
      if (!restoreFile) throw new Error(t('settings.backup.no_file'));
      return restoreBackup(restoreFile, password, confirmation);
    },
    onSuccess: () => {
      window.location.assign('/login');
    },
    onError: (e) => toast.error(backupErrorMessage(e)),
  });

  const exportKeyMut = useMutation({
    mutationFn: () => exportBackupKey(keyPassword),
    onSuccess: (result) => {
      setRevealedKey(result.backup_key);
      setKeyPassword('');
      void qc.invalidateQueries({ queryKey: ['setup-status'] });
    },
    onError: (e) => toast.error(backupErrorMessage(e)),
  });

  if (!canBackup) return null;

  return (
    <Card className="mt-6 border-primary-500/40">
      <CardHeader>
        <CardTitle className="text-base">{t('settings.backup.title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 pt-0">
        <p className="text-sm text-ink-muted">{t('settings.backup.hint')}</p>
        {/* The unconfirmed-key warning lives here now, on the screen that
            exports the key. It used to ride in the shell, which put a security
            notice in the middle of every sale. */}
        <BackupKeyNotice />
        {/* The instruction the bar used to carry. It belongs here, beside the
            control that acts on it: what the key is for, that it has to leave
            the device, and what happens if it is lost. */}
        <div
          data-backup-guidance=""
          className="space-y-1 border-s-2 border-[var(--border)] ps-3 text-sm"
        >
          <p className="text-base font-semibold text-ink">{t('settings.backup.key_what')}</p>
          <p className="text-sm text-ink-muted">{t('settings.backup.key_leave')}</p>
          <p className="text-sm text-ink-muted">{t('settings.backup.key_lose')}</p>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button
            type="button"
            disabled={createMut.isPending || restoreMut.isPending}
            onClick={() => createMut.mutate()}
          >
            {createMut.isPending ? t('settings.backup.creating') : t('settings.backup.create')}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={createMut.isPending || restoreMut.isPending}
            onClick={() => setShowRestore((value) => !value)}
          >
            {t('settings.backup.restore')}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={createMut.isPending || restoreMut.isPending}
            onClick={() => {
              setShowExportKey((value) => {
                if (value) {
                  setRevealedKey(null);
                  setKeyPassword('');
                }
                return !value;
              });
            }}
          >
            {t('settings.backup.export_key')}
          </Button>
        </div>

        {showExportKey && (
          <div className="space-y-4 rounded-[var(--radius-md)] border border-border bg-surface p-4">
            <p className="text-sm text-ink-muted">{t('settings.backup.export_key_hint')}</p>
            {!revealedKey ? (
              <form
                className="space-y-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (!keyPassword) return;
                  exportKeyMut.mutate();
                }}
              >
                <FieldInput
                  label={t('settings.backup.password')}
                  value={keyPassword}
                  onChange={setKeyPassword}
                  disabled={exportKeyMut.isPending}
                  type="password"
                  required
                />
                <div className="flex justify-end">
                  <Button type="submit" disabled={exportKeyMut.isPending || !keyPassword}>
                    {exportKeyMut.isPending
                      ? t('settings.backup.export_key_loading')
                      : t('settings.backup.export_key_submit')}
                  </Button>
                </div>
              </form>
            ) : (
              <div className="space-y-3">
                <div
                  dir="ltr"
                  className="break-all rounded-[var(--radius-md)] bg-[var(--text)] p-3 font-mono text-xs text-[var(--panel)] select-all"
                >
                  {revealedKey}
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button type="button" onClick={() => window.print()}>
                    {t('settings.backup.print_key')}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      void navigator.clipboard.writeText(revealedKey).then(
                        () => toast.success(t('settings.backup.copied')),
                        () => toast.error(t('settings.backup.copy_failed')),
                      );
                    }}
                  >
                    {t('settings.backup.copy_key')}
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => {
                      setRevealedKey(null);
                      setShowExportKey(false);
                    }}
                  >
                    {t('settings.backup.hide_key')}
                  </Button>
                </div>

                {/* Printable recovery sheet (visible only inside @media print via .receipt-print). */}
                <div className="receipt-print rounded-lg border-2 border-border p-6 text-ink">
                  <h2 className="text-xl">{t('settings.backup.key_sheet_title')}</h2>
                  <p className="mt-1 text-sm text-ink-muted">
                    {pharmacyName} — {branchName}
                  </p>
                  <p className="mt-1 text-xs text-ink-muted">
                    {t('settings.backup.printed_at')} {formatDateTime(new Date())}
                  </p>
                  <p className="mt-4 text-sm font-medium">{t('settings.backup.key_sheet_note')}</p>
                  <p className="mt-4 text-xs font-semibold text-ink-muted">
                    {t('settings.backup.key_label')}
                  </p>
                  <div
                    dir="ltr"
                    className="mt-2 break-all rounded border border-border bg-surface p-4 font-mono text-sm tracking-wider"
                  >
                    {revealedKey}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {showRestore && (
          <form
            className="space-y-4 rounded-[var(--radius-md)] border border-danger-border bg-danger-soft p-4"
            onSubmit={(event) => {
              event.preventDefault();
              if (!restoreFile || confirmation !== 'RESTORE_BACKUP') return;
              restoreMut.mutate();
            }}
          >
            <p className="text-sm font-medium text-danger">
              {t('settings.backup.restore_warning')}
            </p>
            <div className="flex flex-col gap-1.5">
              <Label>{t('settings.backup.choose_file')}</Label>
              <Input
                aria-label={t('settings.backup.choose_file')}
                type="file"
                accept=".pharmaos-backup"
                onChange={(event) => setRestoreFile(event.target.files?.[0] ?? null)}
                disabled={restoreMut.isPending}
              />
            </div>
            <FieldInput
              label={t('settings.backup.password')}
              value={password}
              onChange={setPassword}
              disabled={restoreMut.isPending}
            />
            <div className="flex flex-col gap-1.5">
              <Label>{t('settings.backup.confirmation')}</Label>
              <Input
                aria-label={t('settings.backup.confirmation')}
                value={confirmation}
                onChange={(event) => setConfirmation(event.target.value)}
                disabled={restoreMut.isPending}
                autoComplete="off"
                dir="ltr"
              />
              <span className="text-xs text-ink-muted">
                {t('settings.backup.confirmation_hint')}
              </span>
            </div>
            <div className="flex justify-end">
              <Button
                type="submit"
                variant="danger"
                disabled={
                  restoreMut.isPending ||
                  !restoreFile ||
                  !password ||
                  confirmation !== 'RESTORE_BACKUP'
                }
              >
                {restoreMut.isPending
                  ? t('settings.backup.restoring')
                  : t('settings.backup.restore_confirm')}
              </Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

function backupErrorMessage(error: unknown): string {
  return error instanceof ApiRequestError
    ? formatApiErrorMessage(error)
    : formatApiErrorMessage(error);
}

function TaxProfileCard({ branchId, canEdit }: { branchId: string; canEdit: boolean }) {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ['tax-profile', branchId],
    queryFn: () => getTaxProfile(branchId),
  });

  const [name, setName] = useState('');
  const [vatRate, setVatRate] = useState('');
  const [medicineRate, setMedicineRate] = useState('');
  const [einvoice, setEinvoice] = useState('');
  const [loaded, setLoaded] = useState(false);
  // The values the server sent, kept so "nothing to save" is a fact rather than a guess. The branch card
  // above this one disables its save and says «لا توجد تعديلات لحفظها»; this card's save was always enabled
  // and always submitted, so pressing it wrote the same row again and the audit log recorded a change that
  // had not happened. One screen, two conventions, and the quieter one was the honest one.
  const [snapshot, setSnapshot] = useState<{
    name: string;
    vat: string;
    medicine: string;
    einvoice: string;
  } | null>(null);

  useEffect(() => {
    if (!loaded && query.data) {
      setName(query.data.name);
      setVatRate(String(query.data.vat_rate));
      setMedicineRate(
        query.data.medicine_vat_rate == null ? '' : String(query.data.medicine_vat_rate),
      );
      setEinvoice(query.data.einvoice_system ?? '');
      setSnapshot({
        name: query.data.name,
        vat: String(query.data.vat_rate),
        medicine: query.data.medicine_vat_rate == null ? '' : String(query.data.medicine_vat_rate),
        einvoice: query.data.einvoice_system ?? '',
      });
      setLoaded(true);
    }
  }, [loaded, query.data]);

  const saveMut = useMutation({
    mutationFn: () =>
      updateTaxProfile(query.data?.id ?? '', {
        name: name.trim(),
        vat_rate: vatRate.trim(),
        medicine_vat_rate: medicineRate.trim() || null,
        einvoice_system: einvoice || null,
      }),
    onSuccess: () => {
      toast.success(t('common.saved'));
      qc.invalidateQueries({ queryKey: ['tax-profile', branchId] });
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  if (query.isLoading) return null;
  const profile = query.data;
  const dirty =
    snapshot !== null &&
    (name !== snapshot.name ||
      vatRate !== snapshot.vat ||
      medicineRate !== snapshot.medicine ||
      einvoice !== snapshot.einvoice);

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="text-base">{t('settings.tax_profile')}</CardTitle>
      </CardHeader>
      <CardContent className="pt-0">
        {!profile ? (
          <p className="text-sm text-ink-muted">{t('settings.tax_none')}</p>
        ) : (
          <form
            className="grid grid-cols-1 gap-4 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim() && vatRate.trim()) saveMut.mutate();
            }}
          >
            <FieldInput
              label={t('settings.tax_name')}
              value={name}
              onChange={setName}
              disabled={!canEdit}
              required
            />
            <FieldInput
              label={t('settings.vat_rate')}
              value={vatRate}
              onChange={setVatRate}
              disabled={!canEdit}
              numeric
              required
            />
            <FieldInput
              label={t('settings.medicine_vat_rate')}
              value={medicineRate}
              onChange={setMedicineRate}
              disabled={!canEdit}
              numeric
            />
            <div className="flex flex-col gap-1.5">
              <Label>{t('settings.einvoice_system')}</Label>
              <Select
                aria-label={t('settings.einvoice_system')}
                value={einvoice}
                disabled={!canEdit}
                onChange={(e) => setEinvoice(e.target.value)}
              >
                <option value="">{t('settings.einvoice_none')}</option>
                <option value="eta_ereceipt">{t('settings.einvoice_eta')}</option>
                <option value="zatca">{t('settings.einvoice_zatca')}</option>
              </Select>
            </div>
            <p className="text-xs text-ink-muted sm:col-span-2">
              {t('settings.medicine_vat_hint')}
            </p>
            {canEdit && (
              <div className="flex justify-end sm:col-span-2">
                <SaveStateHint show={!dirty} className="text-xs text-ink-muted" />
                <Button type="submit" disabled={saveMut.isPending || !dirty}>
                  {t('common.save')}
                </Button>
              </div>
            )}
          </form>
        )}
      </CardContent>
    </Card>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-ink-muted">{label}</div>
      <div className="font-medium text-ink">{value}</div>
    </div>
  );
}

/** P4 device-licensing card: status display + .license upload + alerts.
 *  Visible to everyone holding settings.view (same gate as this page).
 *  Distinct from settings.license_number (the pharmacy's own license no.). */
function SoftwareLicenseCard() {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ['license-status'],
    queryFn: getLicenseStatus,
    retry: false,
  });

  const status = query.data?.status ?? null;
  const daysLeft = query.data?.days_left ?? null;
  // Days left in the grace window, from the API's grace_until rather than from arithmetic on
  // valid_until: the constant that makes the window is the server's, and duplicating it here is how
  // two clocks drift apart. Never negative - a closed window is 0 days, not minus one.
  const graceDaysLeft = (() => {
    const until = query.data?.grace_until;
    if (!until) return null;
    const ms = new Date(until).getTime() - Date.now();
    if (!Number.isFinite(ms)) return null;
    return Math.max(0, Math.ceil(ms / 86_400_000));
  })();
  const showExpiring = status === 'active' && daysLeft !== null && daysLeft <= 14;
  // THE SAME WARNING THE ABOUT CARD CARRIES, from the same key and the same exported list of
  // operational statuses: the correction window sells, and the date it stops is the whole message.
  // Two copies of one sentence is the drift that was just taken out of the status-word test.
  const correctionUntil = query.data?.clock_correction_until;
  // THE TREE'S OWN FORMATTER, NOT A SECOND ONE DECIDED HERE. A raw toLocaleDateString is a
  // display-formatting hit (check:format, whose ratchet allows 0 in this file) and a formatter that
  // does not pin the numeral system (check:numeral-system). On 82bed3d1 this one line went red in CI
  // and in three of the register's four quarters. formatDate parses a full timestamp as the instant
  // it is and pins the numerals, which is what this sentence needs.
  const correctionDeadline = (() => {
    if (!correctionUntil) return null;
    const at = new Date(correctionUntil);
    if (!Number.isFinite(at.getTime())) return null;
    return formatDate(at);
  })();
  const inCorrectionWindow = status === 'clock_correction';

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="text-base">{t('settings.software_license.title')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 pt-0">
        {query.isLoading ? (
          <div className="flex justify-center py-4">
            <Spinner />
          </div>
        ) : query.isError || !query.data ? (
          <p role="alert" className="text-sm text-danger">
            {formatApiErrorMessage(query.error)}
          </p>
        ) : (
          <>
            {(status !== 'active' || showExpiring) && (
              <div
                role="alert"
                className={`rounded-[var(--radius-md)] border p-3 text-sm ${
                  status === 'grace' || showExpiring || inCorrectionWindow
                    ? 'border-warning-border bg-warning-soft text-ink-muted'
                    : 'border-danger-border bg-danger-soft text-danger-ink'
                }`}
              >
                {status === 'grace'
                  ? t('settings.software_license.grace_banner')
                  : showExpiring
                    ? t('settings.software_license.expiring_soon')
                    : inCorrectionWindow
                      ? correctionDeadline
                        ? t('settings.software_license.clock_correction_banner', {
                            date: correctionDeadline,
                          })
                        : licenseStatusLabel(status, query.data)
                      : licenseStatusLabel(status, query.data)}
              </div>
            )}

            <div className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
              <div>
                <div className="text-xs text-ink-muted">
                  {t('settings.software_license.status')}
                </div>
                <div className="mt-1">
                  <Badge tone={licenseStatusTone(status)}>{licenseStatusLabel(status, query.data)}</Badge>
                </div>
              </div>
              <Info
                label={t('settings.software_license.hwid')}
                value={query.data.hwid ?? t('settings.software_license.na')}
              />
              {/* «صالح حتى» is present tense about a date that may be in the past: in grace the card read
                  "valid until 19 December 2026" beside "in the grace period", two lines contradicting each
                  other on the same day. A licence that has expired says when it expired. */}
              <Info
                label={
                  status === 'active'
                    ? t('settings.software_license.valid_until')
                    : t('settings.software_license.expired_at')
                }
                value={formatLicenseDate(query.data.valid_until)}
              />
              {/* A REMAINING-DAYS ROW ONLY EXISTS WHILE DAYS REMAIN. In grace the only window with time in
                  it is the grace window and it says so; in read_only and expired the licence has ended, so
                  there is no count to print and the date row above already says when - «الأيام المتبقية 0 يوم»
                  on an ended licence is the same contradiction as «صالح حتى» beside «فترة سماح». */}
              {(status === 'active' || (status === 'grace' && graceDaysLeft !== null)) && (
                <div>
                  <div className="text-xs text-ink-muted">
                    {status === 'grace' && graceDaysLeft !== null
                      ? t('settings.software_license.grace_days_left')
                      : t('settings.software_license.days_left')}
                  </div>
                  <div className="font-medium text-ink tabular-nums">
                    {status === 'grace' && graceDaysLeft !== null
                      ? counted(graceDaysLeft, DAYS)
                      : daysLeft !== null
                        ? counted(Math.max(0, daysLeft), DAYS)
                        : t('settings.software_license.na')}
                  </div>
                </div>
              )}
            </div>
          </>
        )}

        <div className="space-y-2">
          <p className="text-xs text-ink-muted">{t('settings.software_license.hint')}</p>
          <LicenseUploadButton
            onActivated={() => qc.invalidateQueries({ queryKey: ['license-status'] })}
          />
        </div>
      </CardContent>
    </Card>
  );
}

function formatLicenseDate(iso: string | null): string {
  if (!iso) return t('settings.software_license.na');
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return t('settings.software_license.na');
  return formatDate(d);
}
function FieldInput({
  label,
  value,
  onChange,
  disabled,
  required,
  numeric,
  type = 'text',
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  disabled?: boolean;
  required?: boolean;
  numeric?: boolean;
  type?: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      <Input
        aria-label={label}
        type={type}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        required={required}
        className={numeric ? 'numeric' : undefined}
      />
    </div>
  );
}

/** One of the page's two scopes. A person must be able to tell which half of /settings they are in
 *  without reading the cards, and a role that has no system scope must not see the heading for one.
 *
 *  The heading carries the glyph, and the glyph goes through IconSlot: the side is then a property
 *  of the pair rather than something each heading decides, so the Arabic heading reads icon-first
 *  from the right edge. The gate that measures icon sides had nothing to measure on this page -
 *  every pair it found was the shell's chrome - because the page had no icon-and-label pair of its
 *  own. A heading is the pair the screen actually has. */
function ScopeHeading({
  id,
  icon,
  title,
  hint,
}: {
  id: string;
  icon: IconName;
  title: string;
  hint: string;
}) {
  return (
    <div className="space-y-1 border-b border-[var(--surface-edge)] pb-2">
      <h2 id={id} className="text-lg font-semibold">
        <IconSlot icon={<Icon name={icon} size={18} />}>{title}</IconSlot>
      </h2>
      <p className="text-xs text-[var(--text-muted)]">{hint}</p>
    </div>
  );
}

/** A named group inside a scope. The system scope holds four different jobs - the branch and what
 *  it prints, the tax identity the receipt carries, the backup, and the licence - and they used to
 *  be eight cards in a column with nothing between them, so a manager looking for the licence read
 *  three unrelated cards first. The heading names the job and carries its glyph; it is an h3 under
 *  the scope's h2 so the outline still says which half of the page this is. */
function GroupHeading({ id, icon, title }: { id: string; icon: IconName; title: string }) {
  return (
    <h3 id={id} className="text-sm font-semibold text-[var(--text-muted)]">
      <IconSlot icon={<Icon name={icon} size={16} />}>{title}</IconSlot>
    </h3>
  );
}
