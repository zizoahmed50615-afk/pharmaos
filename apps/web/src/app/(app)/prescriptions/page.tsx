'use client';

import {
  Badge,
  Button,
  Card,
  CardContent,
  ConfirmDialog,
  Input,
  Label,
  Ltr,
  Modal,
  Select,
  Spinner,
  Tabs,
  EmptyState,
} from '@pharmaos/ui';

import { DateInput } from '@/components/date-input';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import {
  ApiRequestError,
  createPrescription,
  type ControlledLogRow,
  getCustomer,
  getMedication,
  getPrescription,
  listControlledSubstanceLogPage,
  listPrescriptionsPage,
  listCustomers,
  listInventoryBranches,
  type MedOption,
  type PackagingLevel,
  type PrescriptionStatus,
  searchMedications,
  updatePrescription,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatCount, formatDate, formatDateTime, todayKey } from '@/lib/format';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { printPageBox } from '@/lib/print-page';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { PrescriptionPrintSheet } from '@/components/prescription-print-sheet';
import { NoBranchState } from '@/components/no-branch-state';

const errCode = (e: unknown) => (e instanceof ApiRequestError ? e.code : 'E-SYS-001');
const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

const STATUS_TONE: Record<string, 'neutral' | 'warning' | 'success' | 'danger'> = {
  pending: 'neutral',
  partially_fulfilled: 'warning',
  fulfilled: 'success',
  expired: 'danger',
  cancelled: 'danger',
};

const STATUSES: PrescriptionStatus[] = [
  'pending',
  'partially_fulfilled',
  'fulfilled',
  'expired',
  'cancelled',
];

export default function PrescriptionsPage() {
  const [tab, setTab] = useState<'list' | 'log'>('list');
  const canViewLog = useAuth((s) => s.hasPermission('controlled_substances.view'));
  // THE PRESCRIPTION A CLICK OPENS lives on the page, not inside the list, because the
  // controlled-substance register links to the same document: a controlled dispense has to be
  // traceable back to the prescription that authorised it, and that means the register opens the
  // prescription rather than only stating that one exists.
  const [detailId, setDetailId] = useState<string | null>(null);
  const qc = useQueryClient();

  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  // THE BRANCH IS THE ONE THE PERSON LAST CHOSE. This screen took `branches[0]`, which is right for
  // a pharmacy with one branch and wrong for every other one: it shows another branch's
  // prescriptions while looking completely normal. `useSelectedBranch` is the shared answer and
  // eighteen other screens already use it.
  const { branchId, selectBranch } = useSelectedBranch(branches);

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  // A FAILED READ IS NOT AN EMPTY PHARMACY. «لا يوجد فرع. أنشئ فرعاً أولاً» was what a failed
  // branch request said, so a dropped connection read as an instruction to create a branch that
  // already exists. Three states, three sentences.
  if (branchesQuery.isError) {
    // THE SCREEN KEEPS ITS OWN NAME WHEN THE READ FAILS. A bare centred sentence leaves the reader
    // with a message and no sign of which screen refused them - the shell tab is the only thing
    // left naming the page, and a reader who arrived from a search or a link does not read it.
    return (
      <div className="mx-auto max-w-content space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('prescriptions.title')}</h1>
        <div className="space-y-3 py-10 text-center">
          <p role="alert" className="text-sm font-medium text-danger">
            {formatApiErrorMessage(branchesQuery.error)}
          </p>
          <Button variant="outline" size="sm" onClick={() => void branchesQuery.refetch()}>
            {t('common.retry')}
          </Button>
        </div>
      </div>
    );
  }
  if (branches.length === 0) {
    // AN INSTRUCTION THE SCREEN DOES NOT OFFER IS NOT AN EMPTY STATE. «أنشئ فرعاً أولاً» with no
    // control told the reader to go and find out where; `NoBranchState` is the shared answer the
    // rest of the product already gives, and it names the person who can act when this reader
    // cannot.
    return (
      <div className="mx-auto max-w-content space-y-6">
        <h1 className="text-2xl font-bold text-ink">{t('prescriptions.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-content space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('prescriptions.title')}</h1>
        <div className="flex items-center gap-2">
          <Label className="text-xs">{t('inventory.branch')}</Label>
          <Select
            aria-label={t('inventory.branch')}
            value={branchId}
            onChange={(e) => selectBranch(e.target.value)}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <div className="flex gap-1 border-b border-border">
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            { value: 'list', label: t('prescriptions.tab_list') },
            { value: 'log', label: t('prescriptions.tab_log'), hidden: !canViewLog },
          ]}
        />
      </div>

      {tab === 'list' ? (
        <PrescriptionsTab branchId={branchId} onOpenDetail={setDetailId} />
      ) : (
        <ControlledLogTab branchId={branchId} onOpenDetail={setDetailId} />
      )}

      {detailId && (
        <PrescriptionDetailModal
          prescriptionId={detailId}
          pharmacyName={branches.find((b) => b.id === branchId)?.name ?? ''}
          onClose={() => setDetailId(null)}
          onChanged={() => qc.invalidateQueries({ queryKey: ['prescriptions'] })}
        />
      )}
    </div>
  );
}

// ================================ Prescriptions ================================

function PrescriptionsTab({
  branchId,
  onOpenDetail,
}: {
  branchId: string;
  onOpenDetail: (id: string) => void;
}) {
  const canCreate = useAuth((s) => s.hasPermission('prescriptions.create'));
  const qc = useQueryClient();

  const [status, setStatus] = useState<PrescriptionStatus | ''>('');
  const [showCreate, setShowCreate] = useState(false);

  const listQuery = useQuery({
    queryKey: ['prescriptions', branchId, status],
    queryFn: () => listPrescriptionsPage(branchId, status ? { status } : {}),
    enabled: !!branchId,
  });
  const rows = listQuery.data?.rows ?? [];
  // THE NUMBER THAT MAKES THE LIST HONEST. `meta.total` has always been in the response
  // (PrescriptionListMeta) and the client threw it away, so a register of 340 drew 100 rows and
  // said nothing about the other 240 - the inventory list's defect, on the register.
  const total = listQuery.data?.total ?? 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <Select
            className="h-11 precise:h-9 w-56"
            aria-label={t('prescriptions.status')}
            value={status}
            onChange={(e) => setStatus(e.target.value as PrescriptionStatus | '')}
          >
            <option value="">{t('prescriptions.status_all')}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`prescriptions.status_${s}`)}
              </option>
            ))}
          </Select>
          {/* THE TRUNCATION NOTICE BELONGS WHERE THE READER DECIDES WHETHER THEY ARE LOOKING AT
              EVERYTHING. It sat under a hundred rows, so on a phone it was reachable only after
              scrolling past the truncation it warns about - and at 1440 it was the quietest line on
              the screen for the one fact that stops a reader believing the list is complete. Beside
              the filter, at the weight of a row count, with the instruction that makes the number
              actionable. */}
          {total > rows.length && (
            <p data-rx-window="" className="text-sm font-medium text-ink-muted">
              {t('prescriptions.window', { shown: rows.length, total })}
            </p>
          )}
        </div>
        {/* ONE CONTROL PER ACT PER STATE - the empty box carries "new", the header does not repeat it. */}
        {canCreate && rows.length > 0 && (
          <Button onClick={() => setShowCreate(true)}>{t('prescriptions.new')}</Button>
        )}
      </div>

      <Card>
        <CardContent className="pt-6">
          {/* A FAILED READ IS NOT AN EMPTY REGISTER. Without this branch a dropped connection
              rendered «لا توجد وصفات بعد» over a button offering to write a new one - the register
              looked complete and empty, and the prescription a pharmacist was looking for looked
              like it had never been written. */}
          {listQuery.isError ? (
            <div className="space-y-3 py-6 text-center">
              <p role="alert" className="text-sm font-medium text-danger">
                {formatApiErrorMessage(listQuery.error)}
              </p>
              <Button variant="outline" size="sm" onClick={() => void listQuery.refetch()}>
                {t('common.retry')}
              </Button>
            </div>
          ) : listQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : rows.length === 0 ? (
            // AN EMPTY RESULT AND AN EMPTY SET ARE DIFFERENT SCREENS. "No prescriptions yet" is a
            // fact about the pharmacy; a status filter that matched nothing is a fact about the
            // filter, and the way back is to drop it - not to start writing a prescription that
            // may already exist under another status. The screen holds the filter, so it knows
            // which of the two it is showing.
            <EmptyState
              title={status ? t('prescriptions.empty_filtered') : t('prescriptions.empty')}
              action={
                status ? (
                  <Button variant="outline" onClick={() => setStatus('')}>
                    {t('prescriptions.clear_filter')}
                  </Button>
                ) : canCreate ? (
                  <Button onClick={() => setShowCreate(true)}>{t('prescriptions.new')}</Button>
                ) : undefined
              }
            />
          ) : (
            <>
              {/* ONE SET OF FACTS, TWO COMPOSITIONS. At 390 the four-column table broke the
              prescription date across two lines ("2026-" / "12-18") and squeezed the status badge
              onto three, so a date a pharmacist has to read against a paper prescription came out
              as two numbers on two lines. Below sm each prescription is a card carrying the same
              facts on their own lines; from sm up the table is unchanged. Both compositions read
              the same row fields, so neither can lose a fact the other keeps. */}
              <ul className="space-y-2 sm:hidden" data-rx-cards="">
                {rows.map((p) => (
                  <li key={p.id} className="rounded-[var(--radius-md)] border border-border p-3">
                    {/* FOUR LABELLED FACTS, THE SAME FOUR THE TABLE HEADS. The card carried the
                      doctor and the date bare while the patient and the remaining count were
                      labelled, so a reader could not tell whether a bare value was a different kind
                      of fact or just an unlabelled one. */}
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-xs text-ink-muted">{t('prescriptions.doctor_name')}</p>
                        <p className="break-words font-medium text-ink">{p.doctor_name}</p>
                        <p className="mt-1 text-xs text-ink-muted">
                          {t('prescriptions.ref_column')}:{' '}
                          <span className="tabular-nums text-ink" dir="ltr">
                            {p.reference}
                          </span>
                        </p>
                        <p className="mt-1 text-xs text-ink-muted">
                          {t('prescriptions.date')}:{' '}
                          <span className="text-ink">{formatDate(p.prescription_date)}</span>
                        </p>
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1">
                        <span className="text-xs text-ink-muted">{t('prescriptions.status')}</span>
                        <Badge tone={STATUS_TONE[p.status] ?? 'neutral'}>
                          {t(`prescriptions.status_${p.status}`)}
                        </Badge>
                      </div>
                    </div>
                    <div className="mt-2 flex items-center justify-between gap-2">
                      <span className="text-xs text-ink-muted">
                        {t('prescriptions.patient')}:{' '}
                        {p.customer_name ? (
                          <span className="text-ink">{p.customer_name}</span>
                        ) : p.customer_id ? (
                          t('prescriptions.patient_linked')
                        ) : (
                          t('prescriptions.patient_missing')
                        )}
                      </span>
                      {/* WHETHER ANYTHING IS LEFT ON IT: the fact a repeat visit turns on, invisible
                        while every line lives behind the detail sheet. */}
                      <span className="text-xs text-ink-muted">
                        {p.remaining_lines > 0
                          ? `${t('prescriptions.remaining_lines')}: ${formatCount(p.remaining_lines)}`
                          : t('prescriptions.nothing_left')}
                      </span>
                      <Button size="sm" variant="ghost" onClick={() => onOpenDetail(p.id)}>
                        {t('prescriptions.view')}
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
              <div className="hidden sm:block">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-ink-muted">
                      <th className="p-2 text-start">{t('prescriptions.ref_column')}</th>
                      <th className="p-2 text-start">{t('prescriptions.doctor_name')}</th>
                      <th className="p-2 text-start">{t('prescriptions.date')}</th>
                      <th className="p-2 text-start">{t('prescriptions.patient')}</th>
                      <th className="p-2 text-start">{t('prescriptions.status')}</th>
                      <th className="p-2 text-start">{t('prescriptions.remaining_lines')}</th>
                      <th className="p-2 text-start">
                        <span className="sr-only">{t('common.actions')}</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((p) => (
                      <tr key={p.id} className="border-b border-border/60">
                        <td className="p-2 text-xs tabular-nums text-ink" dir="ltr">
                          {p.reference}
                        </td>
                        <td className="p-2 font-medium text-ink">{p.doctor_name}</td>
                        <td className="p-2 text-xs text-ink-muted">
                          {formatDate(p.prescription_date)}
                        </td>
                        <td className="p-2 text-xs text-ink-muted">
                          {p.customer_name ? (
                            <span className="text-sm text-ink">{p.customer_name}</span>
                          ) : p.customer_id ? (
                            t('prescriptions.patient_linked')
                          ) : (
                            t('prescriptions.patient_missing')
                          )}
                        </td>
                        <td className="p-2">
                          <Badge tone={STATUS_TONE[p.status] ?? 'neutral'}>
                            {t(`prescriptions.status_${p.status}`)}
                          </Badge>
                        </td>
                        <td className="p-2 tabular-nums">
                          {p.remaining_lines > 0 ? (
                            <span className="text-ink">{formatCount(p.remaining_lines)}</span>
                          ) : (
                            <span className="text-ink-faint">
                              {t('prescriptions.nothing_left')}
                            </span>
                          )}
                        </td>
                        <td className="p-2 text-end">
                          <Button size="sm" variant="ghost" onClick={() => onOpenDetail(p.id)}>
                            {t('prescriptions.view')}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {showCreate && (
        <CreatePrescriptionModal
          branchId={branchId}
          onClose={() => setShowCreate(false)}
          onCreated={() => {
            setShowCreate(false);
            qc.invalidateQueries({ queryKey: ['prescriptions', branchId] });
            toast.success(t('prescriptions.created_ok'));
          }}
        />
      )}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      {children}
    </div>
  );
}

// ------------------------------ create ------------------------------

interface ItemDraft {
  uid: string;
  medication_id: string;
  label: string;
  packaging: PackagingLevel[];
  packaging_id: string;
  qty: string;
}

function CreatePrescriptionModal({
  branchId,
  onClose,
  onCreated,
}: {
  branchId: string;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [doctorName, setDoctorName] = useState('');
  const [doctorLicense, setDoctorLicense] = useState('');
  const [date, setDate] = useState(() => todayKey());
  const [notes, setNotes] = useState('');
  const [customerId, setCustomerId] = useState<string | null>(null);
  const [customerLabel, setCustomerLabel] = useState('');
  const [customerTerm, setCustomerTerm] = useState('');
  const [items, setItems] = useState<ItemDraft[]>([]);
  const [medTerm, setMedTerm] = useState('');
  const [error, setError] = useState<string | null>(null);

  const medQuery = useQuery({
    queryKey: ['rx-med-search', medTerm],
    queryFn: () => searchMedications(medTerm),
    enabled: medTerm.trim().length >= 2,
  });
  const customerQuery = useQuery({
    queryKey: ['rx-customer-search', customerTerm],
    queryFn: () => listCustomers({ search: customerTerm, activeOnly: true }),
    enabled: customerTerm.trim().length >= 2 && !customerId,
  });

  const addItemMut = useMutation({
    mutationFn: (m: MedOption) => getMedication(m.id),
    onSuccess: (detail, m) => {
      const sellable = detail.packaging.filter((p) => p.is_sellable);
      const def = sellable.find((p) => p.is_default_sale) ?? sellable[0] ?? detail.packaging[0];
      if (!def) {
        toast.error(t('prescriptions.no_packaging'));
        return;
      }
      setItems((prev) => [
        ...prev,
        {
          uid: crypto.randomUUID(),
          medication_id: m.id,
          label: m.trade_name_ar ?? m.trade_name,
          packaging: detail.packaging,
          packaging_id: def.id,
          qty: '',
        },
      ]);
      setMedTerm('');
    },
    onError: onErr,
  });

  const createMut = useMutation({
    mutationFn: () =>
      createPrescription({
        branch_id: branchId,
        customer_id: customerId,
        doctor_name: doctorName.trim(),
        doctor_license_no: doctorLicense.trim() || null,
        prescription_date: date,
        notes: notes.trim() || null,
        items: items.map((it) => ({
          medication_id: it.medication_id,
          packaging_id: it.packaging_id,
          quantity: it.qty,
        })),
      }),
    onSuccess: onCreated,
    onError: (e) => setError(errCode(e)),
  });

  const updateItem = (uid: string, patch: Partial<ItemDraft>) =>
    setItems((prev) => prev.map((it) => (it.uid === uid ? { ...it, ...patch } : it)));
  const removeItem = (uid: string) => setItems((prev) => prev.filter((it) => it.uid !== uid));

  const canSubmit =
    doctorName.trim() !== '' &&
    date !== '' &&
    items.length > 0 &&
    items.every((it) => Number(it.qty) > 0);

  return (
    <Modal
      open
      onClose={onClose}
      title={t('prescriptions.new')}
      className="sheet-max-h max-w-3xl overflow-y-auto"
    >
      <div className="space-y-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label={t('prescriptions.doctor_name')}>
            <Input value={doctorName} onChange={(e) => setDoctorName(e.target.value)} autoFocus />
          </Field>
          <Field label={t('prescriptions.doctor_license')}>
            <Input value={doctorLicense} onChange={(e) => setDoctorLicense(e.target.value)} />
          </Field>
          <Field label={t('prescriptions.date')}>
            <DateInput
              value={date}
              onChange={(e) => setDate(e.target.value)}
              aria-label={t('prescriptions.date')}
            />
          </Field>
          <Field label={t('prescriptions.customer')}>
            {customerId ? (
              <div className="flex items-center justify-between rounded-[var(--radius-md)] border border-border px-3 py-1.5 text-sm">
                <span>{customerLabel}</span>
                <button
                  type="button"
                  className="text-xs text-ink-muted hover:underline"
                  onClick={() => {
                    setCustomerId(null);
                    setCustomerLabel('');
                  }}
                >
                  {t('pos.clear_customer')}
                </button>
              </div>
            ) : (
              <div className="relative">
                <Input
                  value={customerTerm}
                  onChange={(e) => setCustomerTerm(e.target.value)}
                  placeholder={t('pos.search_customer')}
                />
                {customerTerm.trim().length >= 2 && (customerQuery.data ?? []).length > 0 && (
                  <div className="absolute z-10 mt-1 max-h-40 w-full overflow-auto rounded-[var(--radius-md)] border border-border bg-panel shadow-lg">
                    {(customerQuery.data ?? []).map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        className="block w-full px-3 py-2 text-start text-sm hover:bg-primary-50"
                        onClick={() => {
                          setCustomerId(c.id);
                          setCustomerLabel(c.phone ? `${c.name} (${c.phone})` : c.name);
                          setCustomerTerm('');
                        }}
                      >
                        {c.name} {c.phone ? `(${c.phone})` : ''}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </Field>
        </div>

        <Field label={t('prescriptions.notes')}>
          <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>

        <div className="space-y-2">
          <Label>{t('prescriptions.add_item')}</Label>
          <Input
            aria-label={t('prescriptions.add_item')}
            placeholder={t('prescriptions.search_med')}
            value={medTerm}
            onChange={(e) => setMedTerm(e.target.value)}
          />
          {medTerm.trim().length >= 2 && (
            <div className="max-h-40 overflow-auto rounded-[var(--radius-md)] border border-border">
              {(medQuery.data ?? []).length === 0 ? (
                <p className="p-2 text-xs text-ink-muted">{t('prescriptions.no_results')}</p>
              ) : (
                (medQuery.data ?? []).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => addItemMut.mutate(m)}
                    className="block w-full px-3 py-2 text-start text-sm hover:bg-primary-50"
                  >
                    {m.trade_name_ar ?? m.trade_name}
                  </button>
                ))
              )}
            </div>
          )}
        </div>

        {items.length > 0 && (
          <table className="w-full text-start text-sm">
            <thead>
              <tr className="border-b border-border text-xs text-ink-muted">
                <th className="p-2 text-start">{t('prescriptions.medication')}</th>
                <th className="p-2 text-start">{t('prescriptions.packaging')}</th>
                <th className="p-2 text-start">{t('prescriptions.quantity')}</th>
                <th className="p-2" />
              </tr>
            </thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.uid} className="border-b border-border/60">
                  <td className="p-2 text-ink">{it.label}</td>
                  <td className="p-2">
                    <Select
                      className="h-11 precise:h-8"
                      value={it.packaging_id}
                      onChange={(e) => updateItem(it.uid, { packaging_id: e.target.value })}
                    >
                      {it.packaging.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name_ar}
                        </option>
                      ))}
                    </Select>
                  </td>
                  <td className="p-2">
                    <Input
                      className="h-11 precise:h-8 w-24"
                      inputMode="decimal"
                      value={it.qty}
                      onChange={(e) => updateItem(it.uid, { qty: e.target.value })}
                    />
                  </td>
                  <td className="p-2">
                    <Button size="sm" variant="ghost" onClick={() => removeItem(it.uid)}>
                      {t('po.remove')}
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {error && (
          <p role="alert" className="text-sm text-danger">
            {formatApiErrorMessage({ code: error })}
          </p>
        )}
        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button type="button" variant="outline" onClick={onClose}>
            {t('users.cancel')}
          </Button>
          <Button
            type="button"
            disabled={createMut.isPending}
            onClick={() => {
              if (!canSubmit) {
                setError('E-VAL-001');
                return;
              }
              setError(null);
              createMut.mutate();
            }}
          >
            {createMut.isPending ? t('prescriptions.creating') : t('prescriptions.create')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ------------------------------ detail ------------------------------

function PrescriptionDetailModal({
  prescriptionId,
  pharmacyName,
  onClose,
  onChanged,
}: {
  prescriptionId: string;
  /** The pharmacy's own name, for the paper the patient carries away. */
  pharmacyName: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const canEdit = useAuth((s) => s.hasPermission('prescriptions.edit'));
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: ['prescription', prescriptionId],
    queryFn: () => getPrescription(prescriptionId),
  });
  const detail = query.data;

  const customerQuery = useQuery({
    queryKey: ['customer', detail?.customer_id],
    queryFn: () => getCustomer(detail?.customer_id as string),
    enabled: !!detail?.customer_id,
  });

  const [editing, setEditing] = useState(false);
  const [doctorName, setDoctorName] = useState('');
  const [doctorLicense, setDoctorLicense] = useState('');
  const [notes, setNotes] = useState('');

  useEffect(() => {
    if (detail && !editing) {
      setDoctorName(detail.doctor_name);
      setDoctorLicense(detail.doctor_license_no ?? '');
      setNotes(detail.notes ?? '');
    }
  }, [detail, editing]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['prescription', prescriptionId] });
    onChanged();
  };

  const saveMut = useMutation({
    mutationFn: () =>
      updatePrescription(prescriptionId, {
        doctor_name: doctorName.trim(),
        doctor_license_no: doctorLicense.trim() || null,
        notes: notes.trim() || null,
      }),
    onSuccess: () => {
      invalidate();
      setEditing(false);
      toast.success(t('prescriptions.saved_ok'));
    },
    onError: onErr,
  });

  const [confirmCancel, setConfirmCancel] = useState(false);
  const cancelMut = useMutation({
    mutationFn: () => updatePrescription(prescriptionId, { status: 'cancelled' }),
    onSuccess: () => {
      invalidate();
      toast.success(t('prescriptions.cancelled_ok'));
    },
    onError: onErr,
  });

  const canCancel =
    canEdit && detail && detail.status !== 'cancelled' && detail.status !== 'fulfilled';

  return (
    <Modal
      open
      onClose={onClose}
      title={t('prescriptions.detail')}
      className="sheet-max-h max-w-2xl overflow-y-auto"
    >
      {/* A FAILED READ IS NOT A SLOW ONE. This branch used to be `isLoading || !detail`, so a
          request that failed left the dialog spinning for ever with no sentence and nothing to
          press - on the screen where a pharmacist checks what a prescription authorised. */}
      {query.isError ? (
        <div className="space-y-3 py-6 text-center">
          <p role="alert" className="text-sm font-medium text-danger">
            {formatApiErrorMessage(query.error)}
          </p>
          <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
            {t('common.retry')}
          </Button>
        </div>
      ) : query.isLoading || !detail ? (
        <div className="flex justify-center py-8">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-5">
          <div className="flex items-center justify-between">
            <Badge tone={STATUS_TONE[detail.status] ?? 'neutral'}>
              {t(`prescriptions.status_${detail.status}`)}
            </Badge>
            {/* A TIMESTAMP IS NOT A DATE. `formatDate` appends T00:00:00 to its argument, so a
                full ISO instant came back unparseable and the dialog printed
                «2026-12-18T10:12:00+02:00» raw - unlabelled, and one line above a prescription date
                that read 2026-12-18, so the two looked like the same fact said twice. */}
            <span className="text-xs text-ink-faint">
              {t('prescriptions.created_at')}: {formatDateTime(detail.created_at)}
            </span>
          </div>

          {editing ? (
            <div className="space-y-3">
              <Field label={t('prescriptions.doctor_name')}>
                <Input value={doctorName} onChange={(e) => setDoctorName(e.target.value)} />
              </Field>
              <Field label={t('prescriptions.doctor_license')}>
                <Input value={doctorLicense} onChange={(e) => setDoctorLicense(e.target.value)} />
              </Field>
              <Field label={t('prescriptions.notes')}>
                <Input value={notes} onChange={(e) => setNotes(e.target.value)} />
              </Field>
              <div className="flex justify-end gap-2">
                <Button variant="outline" size="sm" onClick={() => setEditing(false)}>
                  {t('users.cancel')}
                </Button>
                <Button
                  size="sm"
                  disabled={!doctorName.trim() || saveMut.isPending}
                  onClick={() => saveMut.mutate()}
                >
                  {t('prescriptions.save')}
                </Button>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
              <div>
                <div className="text-xs text-ink-muted">{t('prescriptions.doctor_name')}</div>
                <div className="text-ink">{detail.doctor_name}</div>
              </div>
              <div>
                <div className="text-xs text-ink-muted">{t('prescriptions.doctor_license')}</div>
                <div className="text-ink">{detail.doctor_license_no ?? '—'}</div>
              </div>
              <div>
                <div className="text-xs text-ink-muted">{t('prescriptions.date')}</div>
                <div className="text-ink">{formatDate(detail.prescription_date)}</div>
              </div>
              <div>
                <div className="text-xs text-ink-muted">{t('prescriptions.patient')}</div>
                <div className="text-ink">
                  {/* A dash here said "no customer" for a request that had failed, on the one field
                      that names the patient a legal record is about. The three states are three
                      sentences: named, nobody attached, and could-not-be-read. */}
                  {detail.customer_id
                    ? customerQuery.isError
                      ? t('prescriptions.customer_unavailable')
                      : (customerQuery.data?.name ?? t('prescriptions.customer_loading'))
                    : t('prescriptions.patient_missing')}
                </div>
              </div>
              {detail.notes && (
                <div className="col-span-2">
                  <div className="text-xs text-ink-muted">{t('prescriptions.notes')}</div>
                  <div className="text-ink">{detail.notes}</div>
                </div>
              )}
            </div>
          )}

          <section className="space-y-2">
            <h2 className="text-sm font-semibold text-ink">{t('prescriptions.items')}</h2>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('prescriptions.medication')}</th>
                  <th className="p-2 text-start">{t('prescriptions.prescribed')}</th>
                  <th className="p-2 text-start">{t('prescriptions.dispensed')}</th>
                  <th className="p-2 text-start">{t('prescriptions.remaining')}</th>
                </tr>
              </thead>
              <tbody>
                {detail.items.map((item) => (
                  <tr key={item.id} className="border-b border-border/60">
                    <td className="p-2 font-medium text-ink">
                      {item.trade_name_ar ?? item.trade_name}
                      <span className="ms-1 text-xs text-ink-faint">
                        ({item.packaging_name_ar})
                      </span>
                    </td>
                    {/* THE THREE COLUMNS WERE NOT IN THE SAME UNIT. `prescribed_qty` is in the
                        packaging the line was written against (2 boxes) while dispensed and
                        remaining are in the smallest countable unit (28 tablets), and nothing on
                        the row said so - a pharmacist read "prescribed 2, dispensed 14" and had to
                        work out that the second number was not twice the first. The packaging
                        figure now carries its own smallest-unit equivalent, and the caption under
                        the table says which column is which. */}
                    <td className="p-2 tabular-nums text-ink-muted">
                      {item.prescribed_qty}
                      <span className="ms-1 text-xs text-ink-faint">
                        ({item.prescribed_qty_smallest})
                      </span>
                    </td>
                    <td className="p-2 tabular-nums text-ink-muted">
                      {item.dispensed_qty_smallest}
                    </td>
                    <td className="p-2 tabular-nums text-ink">{item.remaining_qty_smallest}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="text-xs text-ink-muted">{t('prescriptions.units_note')}</p>
          </section>

          {/* THE DOCUMENT, AND THE WAY TO PUT IT ON PAPER. The sheet is rendered here and shown
              only by the printer (.receipt-print), so what prints is the same markup the screen
              holds - not a second drawing that can drift from it. */}
          <PrescriptionPrintSheet
            detail={detail}
            pharmacy={pharmacyName}
            patient={detail.customer_id ? (customerQuery.data?.name ?? null) : null}
            reference={detail.reference}
            paper="80mm"
          />

          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-4">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setTimeout(() => printPageBox('[data-rx-print]'), 80)}
            >
              {t('prescriptions.print')}
            </Button>
            {canEdit && !editing && (
              <>
                <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
                  {t('prescriptions.edit_header')}
                </Button>
                {canCancel && (
                  <Button
                    variant="danger"
                    size="sm"
                    disabled={cancelMut.isPending}
                    onClick={() => setConfirmCancel(true)}
                  >
                    {t('prescriptions.cancel_prescription')}
                  </Button>
                )}
              </>
            )}
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmCancel}
        onClose={() => setConfirmCancel(false)}
        onConfirm={() => {
          cancelMut.mutate();
          setConfirmCancel(false);
        }}
        pending={cancelMut.isPending}
        title={t('prescriptions.cancel_prescription')}
        message={t('confirm.cancel_prescription.body')}
        confirmLabel={t('prescriptions.cancel_prescription')}
        cancelLabel={t('users.cancel')}
      />
    </Modal>
  );
}

// ================================ Controlled-substance log ================================

function ControlledLogTab({
  branchId,
  onOpenDetail,
}: {
  branchId: string;
  onOpenDetail: (id: string) => void;
}) {
  const [medFilter, setMedFilter] = useState<MedOption | null>(null);
  const [medTerm, setMedTerm] = useState('');
  // THE QUESTIONS AN INSPECTOR ASKS. The register could be filtered by drug and by nothing else,
  // so "what did we dispense with no prescription, and when" - the first thing a controlled-
  // substance inspection asks - could not be put to the screen at all.
  const [unlinkedOnly, setUnlinkedOnly] = useState(false);
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const medQuery = useQuery({
    queryKey: ['controlled-med-search', medTerm],
    queryFn: () => searchMedications(medTerm),
    enabled: medTerm.trim().length >= 2 && !medFilter,
  });

  const listQuery = useQuery({
    queryKey: ['controlled-log', branchId, medFilter?.id, unlinkedOnly, dateFrom, dateTo],
    queryFn: () =>
      listControlledSubstanceLogPage(branchId, {
        ...(medFilter ? { medicationId: medFilter.id } : {}),
        unlinkedOnly,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
      }),
    enabled: !!branchId,
  });
  const rows: ControlledLogRow[] = listQuery.data?.rows ?? [];
  const total = listQuery.data?.total ?? 0;

  // THE DISPENSE AND THE DOCUMENT THAT AUTHORISED IT. The row carries `prescription_id`, and the
  // screen turned it into a boolean badge: an inspector could see that a prescription existed but
  // could not reach it, so the trace ended at the word «مرتبطة». The badge is now the way in.
  // THE THREE FACTS THE SERVICE ALREADY SENDS AND THE SCREEN THREW AWAY. `customer_name`,
  // `prescription_doctor_name` and `prescription_date` come back on every row - the service's own
  // comment says a register row that answers «10» and «linked prescription» answers none of the
  // questions an inspector asks - and the row drew only the boolean. The patient is who received a
  // controlled drug; the prescriber and the prescription's date are the authority it went out on.
  const rxCell = (r: ControlledLogRow) =>
    r.prescription_id ? (
      <div className="flex flex-col items-start gap-1">
        <Button
          size="sm"
          variant="outline"
          onClick={() => onOpenDetail(r.prescription_id as string)}
        >
          {t('controlled.open_rx')}
        </Button>
        {r.prescription_doctor_name ? (
          <span className="text-xs text-ink-muted">{r.prescription_doctor_name}</span>
        ) : null}
        {r.prescription_date ? (
          <span className="text-xs text-ink-faint">{formatDate(r.prescription_date)}</span>
        ) : null}
      </div>
    ) : (
      <Badge tone="neutral">{t('controlled.not_linked')}</Badge>
    );

  // A QUANTITY IS NOT A NUMBER. `quantity_dispensed` is counted in the smallest unit the product
  // splits into, and the unit's name travels with it for exactly that reason: «20» beside a
  // controlled drug is a number the reader has to guess the unit of.
  const qtyCell = (r: ControlledLogRow) => (
    <span className="tabular-nums text-ink">
      {r.quantity_dispensed}
      {r.unit_name ? <span className="ms-1 text-xs text-ink-muted">{r.unit_name}</span> : null}
    </span>
  );

  // WHOSE CONTROLLED DRUG IT WAS. A dispense with no prescription has no patient on record, and
  // that is a fact the register exists to state rather than a blank to leave ambiguous.
  const patientCell = (r: ControlledLogRow) =>
    r.customer_name ? (
      <span className="text-ink">{r.customer_name}</span>
    ) : (
      <span className="text-ink-muted">{t('controlled.patient_missing')}</span>
    );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Label className="text-xs text-ink-muted">{t('controlled.filter_medication')}</Label>
        {total > rows.length && (
          <p data-rx-window="" className="text-sm font-medium text-ink-muted">
            {t('prescriptions.window', { shown: rows.length, total })}
          </p>
        )}
        {medFilter ? (
          <div className="flex items-center gap-2 rounded-[var(--radius-md)] border border-border bg-panel px-3 py-1.5 text-sm">
            <span>{medFilter.trade_name_ar ?? medFilter.trade_name}</span>
            <button
              type="button"
              className="text-xs text-ink-muted hover:underline"
              onClick={() => setMedFilter(null)}
            >
              {t('controlled.clear_filter')}
            </button>
          </div>
        ) : (
          <div className="relative w-64">
            <Input
              className="h-11 precise:h-9"
              aria-label={t('controlled.filter_medication')}
              value={medTerm}
              onChange={(e) => setMedTerm(e.target.value)}
              placeholder={t('prescriptions.search_med')}
            />
            {medTerm.trim().length >= 2 && (medQuery.data ?? []).length > 0 && (
              <div className="absolute z-10 mt-1 max-h-40 w-full overflow-auto rounded-[var(--radius-md)] border border-border bg-panel shadow-lg">
                {(medQuery.data ?? []).map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    className="block w-full px-3 py-2 text-start text-sm hover:bg-primary-50"
                    onClick={() => {
                      setMedFilter(m);
                      setMedTerm('');
                    }}
                  >
                    {m.trade_name_ar ?? m.trade_name}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex items-center gap-2 text-sm text-ink">
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={unlinkedOnly}
            onChange={(e) => setUnlinkedOnly(e.target.checked)}
            aria-label={t('controlled.only_unlinked')}
          />
          {t('controlled.only_unlinked')}
        </label>
        <div className="flex flex-col gap-1">
          <Label className="text-xs text-ink-muted">{t('controlled.from')}</Label>
          <DateInput
            aria-label={t('controlled.from')}
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1">
          <Label className="text-xs text-ink-muted">{t('controlled.to')}</Label>
          <DateInput
            aria-label={t('controlled.to')}
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
        </div>
      </div>

      <Card>
        <CardContent className="pt-6">
          {/* THE SAME DEFECT ON THE LEGAL REGISTER: a failed read used to render «لا توجد قيود بعد»
              - an empty controlled-substance log is a statement an inspector reads as "nothing was
              dispensed", which is the worst possible way to report a dropped connection. */}
          {listQuery.isError ? (
            <div className="space-y-3 py-6 text-center">
              <p role="alert" className="text-sm font-medium text-danger">
                {formatApiErrorMessage(listQuery.error)}
              </p>
              <Button variant="outline" size="sm" onClick={() => void listQuery.refetch()}>
                {t('common.retry')}
              </Button>
            </div>
          ) : listQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : rows.length === 0 ? (
            <p className="py-6 text-center text-sm text-ink-muted">
              {unlinkedOnly || dateFrom || dateTo || medFilter
                ? t('controlled.empty_filtered')
                : t('controlled.empty')}
            </p>
          ) : (
            <>
              {/* THE REGISTER LOST ITS TWO LEGAL COLUMNS AT 390. Measured: the table was 443px
              wide inside a 340px card, its left edge sat at x=-102, and «التاريخ والوقت» was
              entirely off the screen while «وصفة مرتبطة» was cut in half - the date and the
              prescription link, the two facts an inspector asks for first. Below sm each dispense
              is a card carrying all seven facts; from sm up the table is unchanged. */}
              <ul className="space-y-2 sm:hidden" data-controlled-cards="">
                {rows.map((r) => (
                  <li key={r.id} className="rounded-[var(--radius-md)] border border-border p-3">
                    <p className="break-words font-medium text-ink">
                      {r.trade_name_ar ?? r.trade_name}
                    </p>
                    {/* ONE FACT PER LINE, AND A REFERENCE THAT CANNOT BREAK. In two columns at 390
                      «INV-20261218-0042» wrapped into three fragments and the time into two
                      («11:02» / «ص») - a number a pharmacist copies into a search came out as
                      three numbers, and the quantity sat unlabelled beside the drug name. */}
                    <dl className="mt-2 space-y-1 text-xs text-ink-muted">
                      <div className="flex gap-1">
                        <dt>{t('controlled.qty')}:</dt>
                        <dd>{qtyCell(r)}</dd>
                      </div>
                      <div className="flex gap-1">
                        <dt>{t('controlled.patient')}:</dt>
                        <dd>{patientCell(r)}</dd>
                      </div>
                      <div className="flex gap-1">
                        <dt>{t('controlled.batch')}:</dt>
                        <dd className="whitespace-nowrap font-mono text-ink">
                          <Ltr>{r.batch_number}</Ltr>
                        </dd>
                      </div>
                      <div className="flex gap-1">
                        <dt>{t('controlled.invoice')}:</dt>
                        <dd className="whitespace-nowrap font-mono text-ink">
                          <Ltr>{r.invoice_number}</Ltr>
                        </dd>
                      </div>
                      <div className="flex gap-1">
                        <dt>{t('controlled.dispensed_by')}:</dt>
                        <dd className="text-ink">{r.dispensed_by_name}</dd>
                      </div>
                      <div className="flex gap-1">
                        <dt>{t('controlled.date')}:</dt>
                        <dd className="whitespace-nowrap text-ink">
                          {formatDateTime(r.created_at)}
                        </dd>
                      </div>
                    </dl>
                    <div className="mt-2">{rxCell(r)}</div>
                  </li>
                ))}
              </ul>
              <div className="hidden sm:block">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-ink-muted">
                      <th className="p-2 text-start">{t('controlled.medication')}</th>
                      <th className="p-2 text-start">{t('controlled.batch')}</th>
                      <th className="p-2 text-start">{t('controlled.invoice')}</th>
                      <th className="p-2 text-start">{t('controlled.qty')}</th>
                      <th className="p-2 text-start">{t('controlled.patient')}</th>
                      <th className="p-2 text-start">{t('controlled.dispensed_by')}</th>
                      <th className="p-2 text-start">{t('controlled.linked_rx')}</th>
                      <th className="p-2 text-start">{t('controlled.date')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.id} className="border-b border-border/60">
                        <td className="p-2 font-medium text-ink">
                          {r.trade_name_ar ?? r.trade_name}
                        </td>
                        <td className="p-2 font-mono text-xs text-ink-muted">
                          <Ltr>{r.batch_number}</Ltr>
                        </td>
                        <td className="p-2 font-mono text-xs text-ink-muted">{r.invoice_number}</td>
                        <td className="p-2">{qtyCell(r)}</td>
                        <td className="p-2 text-xs">{patientCell(r)}</td>
                        <td className="p-2 text-ink-muted">{r.dispensed_by_name}</td>
                        <td className="p-2">{rxCell(r)}</td>
                        <td className="p-2 text-xs text-ink-faint">
                          {formatDateTime(r.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
