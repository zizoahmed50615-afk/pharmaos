'use client';

/**
 * Shortages (النواقص) — pharmacy/market tabs, status filters, bulk actions
 * (mark ordered / create PO / export supplier list) and the substitutes
 * modal (same active ingredient — always a pharmacist decision).
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import {
  bulkShortages,
  createItemForShortage,
  createShortage,
  createShortagePo,
  getShortageSubstitutes,
  listInventoryBranches,
  listShortages,
  listSuppliers,
  searchMedications,
  patchShortage,
  shortageAskAgain,
  shortagesExportCsvUrl,
  syncShortages,
  type MedOption,
  type ShortageItem,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { formatDate, formatDateTime, formatPercent } from '@/lib/format';
import { toast } from '@/lib/toast-store';
import { BranchReadFailed } from '@/components/branch-read-failed';
import { NoBranchState } from '@/components/no-branch-state';
import {
  ConfirmDialog,
  Badge,
  Button,
  buttonVariants,
  Card,
  CardContent,
  EmptyState,
  Input,
  Label,
  Modal,
  Select,
  Spinner,
} from '@pharmaos/ui';

const STATUSES = ['open', 'ordered', 'received', 'unavailable', 'cancelled'] as const;

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));
/** Strip-and-collapse, the same comparison the catalogue's name key makes first: two strings that
 *  differ only in spacing are the same name, and repeating one of them under the other says nothing. */
const collapsed = (v: string) => v.trim().replace(/\s+/g, ' ');

/** A count prints as a count: "10.000" is the column type, "10" is the number a person reads.
 *  Trailing zeros carry no information on screen; they carry the storage. */
function formatCount(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const raw = String(value);
  if (!raw.includes('.')) return raw;
  const trimmed = raw.replace(/0+$/, '').replace(/\.$/, '');
  return trimmed === '' ? '0' : trimmed;
}

export default function ShortagesPage() {
  const canEdit = useAuth((s) => s.hasPermission('inventory.edit'));
  // POS "customer asked" is a cashier action — the manual add form follows
  // the same create rule (inventory.edit OR sales.create). ONE hook call:
  // an `||` between two useAuth() calls is a conditional hook (the second
  // call vanishes when the first is true) and breaks the Rules of Hooks.
  const canCreate = useAuth(
    (s) => s.hasPermission('inventory.edit') || s.hasPermission('sales.create'),
  );
  const [kind, setKind] = useState<'pharmacy' | 'market'>('pharmacy');
  const [status, setStatus] = useState<string>('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [subsFor, setSubsFor] = useState<ShortageItem | null>(null);
  const [poFor, setPoFor] = useState<string[] | null>(null);
  const [orderFor, setOrderFor] = useState<string[] | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [linkFor, setLinkFor] = useState<ShortageItem | null>(null);

  const branchesQuery = useQuery({ queryKey: ['sh-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  // The branch the user last worked in, not simply the first one in the list.
  const { branchId, selectBranch } = useSelectedBranch(branches);

  const queryClient = useQueryClient();
  const listQuery = useQuery({
    queryKey: ['shortages', branchId, kind, status],
    queryFn: () => listShortages(branchId, { kind, status: status || undefined, limit: 100 }),
    enabled: !!branchId,
  });
  const rows = listQuery.data?.items ?? [];
  // THE WINDOW IS A FACT. The list asks for 100 and the API answers with the whole count; without this
  // the screen shows 100 rows and says nothing about the other 140, so a pharmacist reading the bottom
  // of the page believes the list is finished. No pager: a shortage list is worked down, not browsed,
  // and the export below already carries every row.
  const total = listQuery.data?.total ?? 0;
  // TWO KINDS, BRANCHED ON THE FACT: a status filter hides rows, nothing else does.
  const filteredOut = status !== '';

  // the page fires the auto-sync on open when permitted — never via GET;
  // the ref guard keeps it to ONE run per branch without a lint disable
  const syncMut = useMutation({
    mutationFn: () => syncShortages(branchId),
    onSuccess: (r) => {
      if (r.rows_affected > 0) toast.info(`${t('shortages.synced')}: ${r.rows_affected}`);
      queryClient.invalidateQueries({ queryKey: ['shortages', branchId] });
    },
    onError: onErr,
  });
  const syncedBranch = useRef('');
  useEffect(() => {
    if (canEdit && branchId && syncedBranch.current !== branchId) {
      syncedBranch.current = branchId;
      syncMut.mutate();
    }
  }, [canEdit, branchId, syncMut]);

  const [bulkConfirm, setBulkConfirm] = useState<{
    action: 'mark_unavailable' | 'cancel';
    count: number;
  } | null>(null);
  // A WRITE THAT FAILED HAS TO SAY SO WHERE THE WRITE WAS. A toast is gone in three seconds and the
  // pharmacist is left with a list that looks unchanged; the bar keeps the sentence until the next act.
  const [bulkError, setBulkError] = useState<string | null>(null);
  const bulkMut = useMutation({
    mutationFn: (input: { ids: string[]; action: string; supplierId?: string }) =>
      bulkShortages(branchId, input.ids, input.action, input.supplierId),
    onSuccess: (r) => {
      toast.success(`${t('shortages.bulk_done')}: ${r.updated}`);
      setBulkError(null);
      setSelected(new Set());
      queryClient.invalidateQueries({ queryKey: ['shortages', branchId] });
    },
    // ONE SENTENCE, IN ONE PLACE. The bar states the refusal; a toast on top of it says the same thing
    // twice and is gone in three seconds, which is the worse half of both.
    onError: (e: unknown) => setBulkError(formatApiErrorMessage(e, 'shortages.bulk_failed')),
  });

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (branchesQuery.isLoading) {
    return (
      <div className="flex justify-center py-16">
        <Spinner />
      </div>
    );
  }
  if (branchesQuery.isError) {
    // A FAILED READ IS NOT AN EMPTY LIST. Without this the screen fell through to the branch
    // list's empty state and told the pharmacy it had no branch - over a database that did not
    // answer - and offered to create one. Only a successful empty read may say that.
    return (
      <BranchReadFailed
        error={branchesQuery.error}
        onRetry={() => void branchesQuery.refetch()}
        title={t('shortages.title')}
      />
    );
  }
  if (branches.length === 0) {
    // THE SCREEN KEEPS ITS NAME WHEN IT HAS NO BRANCH. Returning the state on its own left a centred
    // box with no title, and the shell's tab was the only thing naming the page; the heading stays in
    // the frame, the shape the prescriptions page uses on its failed-read path.
    return (
      <div className="mx-auto max-w-6xl space-y-4">
        <h1 className="text-2xl font-bold text-ink">{t('shortages.title')}</h1>
        <NoBranchState className="my-8" />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('shortages.title')}</h1>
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

      <div className="flex flex-wrap items-center gap-2">
        {(['pharmacy', 'market'] as const).map((k) => (
          <button
            key={k}
            /* 44px, because these two tabs choose which shortage list you are looking at and a
               pharmacist switches them constantly. 38px was under the floor by any rule. */
            className={`min-h-11 rounded-md px-3 py-2 text-sm ${kind === k ? 'bg-primary-600 text-[var(--on-primary)]' : 'bg-surface text-ink-muted'}`}
            onClick={() => {
              setKind(k);
              setSelected(new Set());
            }}
          >
            {t(`shortages.tab_${k}`)}
          </button>
        ))}
        <Select className="w-40" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t('shortages.all_statuses')}</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`shortages.status_${s}`)}
            </option>
          ))}
        </Select>
        <div className="flex-1" />
        {canCreate && rows.length > 0 && (
          <Button onClick={() => setAddOpen(true)}>{t('shortages.add_item')}</Button>
        )}
        {/* A DOWNLOAD IS A LINK, NOT A BUTTON INSIDE A LINK. The anchor was wrapped around a <Button>, which is
            a button element inside an anchor: two focusable stops for one control, and a press that lands on the
            inner element or the outer one depending on where the finger falls. The anchor now carries the
            button's own classes, so it looks and measures the same and is one control. */}
        <a
          href={shortagesExportCsvUrl(branchId, kind)}
          download
          className={buttonVariants({ variant: 'outline' })}
        >
          {t('stocktake.export_csv')}
        </a>
      </div>

      {selected.size > 0 && canEdit && (
        <Card>
          <CardContent className="flex flex-wrap items-center gap-2 p-3">
            <span className="text-sm text-ink-muted">
              {t('shortages.selected')}: {selected.size}
            </span>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setOrderFor([...selected])}
              disabled={kind !== 'pharmacy'}
            >
              {t('shortages.mark_ordered')}
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setPoFor([...selected])}
              disabled={kind !== 'pharmacy'}
            >
              {t('shortages.create_po')}
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setBulkConfirm({ action: 'mark_unavailable', count: selected.size })}
            >
              {t('shortages.mark_unavailable')}
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => bulkMut.mutate({ ids: [...selected], action: 'mark_received' })}
            >
              {t('shortages.mark_received')}
            </Button>
            <Button
              size="sm"
              variant="danger"
              onClick={() => setBulkConfirm({ action: 'cancel', count: selected.size })}
            >
              {t('shortages.cancel')}
            </Button>
            {kind !== 'pharmacy' && (
              <span className="basis-full text-xs text-ink-muted">
                {t('shortages.bulk_pharmacy_only')}
              </span>
            )}
            {bulkError && (
              <p role="alert" className="basis-full text-sm text-danger">
                {bulkError}
              </p>
            )}
            <ConfirmDialog
              open={bulkConfirm !== null}
              onClose={() => setBulkConfirm(null)}
              onConfirm={() => {
                if (bulkConfirm) bulkMut.mutate({ ids: [...selected], action: bulkConfirm.action });
                setBulkConfirm(null);
              }}
              pending={bulkMut.isPending}
              title={
                bulkConfirm?.action === 'cancel'
                  ? t('shortages.cancel')
                  : t('shortages.mark_unavailable')
              }
              message={t('confirm.shortage_bulk.body').replace(
                '{count}',
                String(bulkConfirm?.count ?? 0),
              )}
              confirmLabel={
                bulkConfirm?.action === 'cancel'
                  ? t('shortages.cancel')
                  : t('shortages.mark_unavailable')
              }
              cancelLabel={t('users.cancel')}
            />
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="p-0">
          {listQuery.isError ? (
            <div className="flex flex-col items-center gap-3 py-6">
              {/* THE SENTENCE NAMES ITS SUBJECT. The API's own code for a failed read is E-SYS-001,
                  whose message is the same generic line every screen uses, so the subject has to be
                  the page's - and the API's detail is worth showing only when it is not that generic. */}
              <p role="alert" className="text-center text-sm text-danger">
                <span className="block font-semibold">{t('shortages.load_failed')}</span>
                {formatApiErrorMessage(listQuery.error) !== t('errors.E-SYS-001') && (
                  <span className="mt-1 block text-xs">
                    {formatApiErrorMessage(listQuery.error)}
                  </span>
                )}
              </p>
              {/* AN INSTRUCTION WITH NOTHING TO PRESS IS WORSE THAN A BARE ERROR: the sentence tells a
                  pharmacist to try again and the screen gave them no way to. */}
              <Button variant="outline" size="sm" onClick={() => listQuery.refetch()}>
                {t('shortages.retry')}
              </Button>
            </div>
          ) : listQuery.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : rows.length === 0 ? (
            <EmptyState
              compact
              title={filteredOut ? t('shortages.empty_filtered') : t('shortages.empty_title')}
              description={
                filteredOut ? t('shortages.empty_filtered_desc') : t('shortages.empty_desc')
              }
              action={
                canCreate && !filteredOut ? (
                  <Button size="sm" onClick={() => setAddOpen(true)}>
                    {t('shortages.add_item')}
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-ink-muted">
                  <th className="w-8 p-2" />
                  <th className="p-2 text-start">{t('shortages.col_name')}</th>
                  <th className="p-2 text-start">{t('shortages.col_status')}</th>
                  <th className="p-2 text-start">{t('shortages.col_qty')}</th>
                  {/* At 390 the table ran past the card and the ACT column - the one control
                      this screen exists to offer - was clipped by the viewport edge. Two facts
                      go before the act does: how many people asked, and who asked. The act
                      column stays on screen at every width. */}
                  {kind === 'market' && (
                    <th className="hidden p-2 text-start sm:table-cell">
                      {t('shortages.col_asks')}
                    </th>
                  )}
                  <th className="hidden p-2 text-start sm:table-cell">
                    {t('shortages.col_customer')}
                  </th>
                  <th className="p-2 text-start">{t('shortages.col_actions')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} data-sh-row="" className="border-b border-border">
                    <td className="p-1.5 align-middle sm:p-2">
                      {/* THE BOX IS 13 PX; THE TARGET IS NOT. Hit-tested, the selection box measured
                          13x13 at both widths - the smallest control on the screen, on the one column
                          a person aims at with a thumb while holding a customer's request. The label
                          is the target (44 px, the touch floor) and the box stays the size a checkbox
                          should be, so the table does not grow a row of buttons. */}
                      <label className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center">
                        <input
                          type="checkbox"
                          aria-label={t('shortages.select_row').replace('{name}', row.name_text)}
                          checked={selected.has(row.id)}
                          onChange={() => toggle(row.id)}
                          disabled={row.status !== 'open' && row.status !== 'ordered'}
                        />
                      </label>
                    </td>
                    <td className="break-words p-1.5 sm:p-2">
                      {row.name_text}

                      {/* WHO TO CALL BACK, AND HOW MANY TIMES THEY ASKED. These two facts lived only in
                          columns that are `hidden sm:table-cell`, so at 390 the phone number - the reason
                          the row exists at all - was not on the page, and neither was the count. Below sm
                          the row carries its own second line instead: the same facts, in the composition
                          the phone has room for. */}
                      {kind === 'market' && (row.customer_name || row.customer_phone) && (
                        <span className="mt-0.5 block text-xs text-ink-muted sm:hidden">
                          {[row.customer_name, row.customer_phone].filter(Boolean).join(' · ')}
                        </span>
                      )}
                      {kind === 'market' && row.ask_count > 1 && (
                        <span className="mt-0.5 block text-xs text-ink-muted sm:hidden">
                          {t('shortages.asks_count').replace('{count}', String(row.ask_count))}
                        </span>
                      )}
                      {/* WHO TOOK THE CALL, AND WHEN. Without these two the row is a name on a list
                          rather than a record of a request: two staff who both spoke to the same
                          customer had no way to tell which row was whose, or how old it is. */}
                      {row.created_at && (
                        <>
                          {/* The phone gets the date; the desktop gets the minute. A full date-time in a
                              390 row wraps onto three lines and pushes the product name off the top of
                              the row it belongs to - the fact is the day and the person, and the minute
                              is what a desktop has room for. */}
                          <span className="mt-0.5 block text-xs text-ink-faint sm:hidden">
                            {t('shortages.recorded_by')
                              .replace('{who}', row.created_by_name ?? '—')
                              .replace('{when}', formatDate(row.created_at))}
                          </span>
                          <span className="mt-0.5 hidden text-xs text-ink-faint sm:block">
                            {t('shortages.recorded_by')
                              .replace('{who}', row.created_by_name ?? '—')
                              .replace('{when}', formatDateTime(row.created_at))}
                          </span>
                        </>
                      )}
                      {/* WHICH PRODUCT THIS ROW BECAME. A row typed from a customer's words carries
                          what they said in name_text; once it is linked, the row also carries the
                          catalogue item's name, and the two are only the same string by accident. A
                          pharmacist reading a queue needs to know the row now points at a real
                          product - and that the link came from the request rather than from a
                          catalogue row that was born with an item. */}
                      {row.medication_id &&
                        row.medication_name &&
                        (row.source === 'manual' || row.source === 'customer_request') && (
                          <span className="mt-0.5 block text-xs text-ink-muted">
                            {collapsed(row.medication_name) === collapsed(row.name_text)
                              ? t('shortages.linked_to_catalog')
                              : t('shortages.linked_from_request').replace(
                                  '{name}',
                                  row.medication_name,
                                )}
                          </span>
                        )}
                    </td>
                    <td className="p-1.5 sm:p-2">
                      {/* TWO STATES, ONE PLACE. The auto-sync flag used to sit under the product name
                          while the row's status sat here, so one row stated two kinds of state in two
                          columns and a pharmacist reading down the status column saw half of them. */}
                      <div className="flex flex-wrap items-center gap-1">
                        <Badge
                          tone={
                            row.status === 'received'
                              ? 'success'
                              : row.status === 'open'
                                ? 'warning'
                                : row.status === 'cancelled'
                                  ? 'danger'
                                  : 'neutral'
                          }
                        >
                          {t(`shortages.status_${row.status}`)}
                        </Badge>
                        {row.suppress_auto_resync && (
                          <Badge tone="neutral">{t('shortages.auto_suppressed')}</Badge>
                        )}
                      </div>
                    </td>
                    {/* A shortage quantity is a COUNT OF PACKS, the same unit as the 300 on the
                        inventory tab. The API returns "10.000" because the column is numeric(3dp);
                        three decimals is a storage type leaking onto a screen. Formatted for what
                        it is: a count prints as a count, and a fractional quantity (if partial
                        packs ever make one) prints trimmed, never padded. */}
                    <td className="p-1.5 tabular-nums sm:p-2">{formatCount(row.qty_needed)}</td>
                    {kind === 'market' && (
                      <td className="hidden p-2 tabular-nums sm:table-cell">{row.ask_count}</td>
                    )}
                    <td className="hidden p-2 text-xs text-ink-muted sm:table-cell">
                      {row.customer_name ?? '—'}
                      {row.customer_phone ? ` · ${row.customer_phone}` : ''}
                    </td>
                    {/* ONE CONTROL PER ACT PER STATE. A row tied to a catalogue item offers
                        substitutes; a name-only row offers nothing to press, because the API
                        cannot yet attach a catalogue item to an existing shortage (PATCH
                        /shortages has no medication_id). An empty cell would read as "nothing
                        here matters", which is the opposite of true for the row a customer is
                        standing behind - so the row says WHY it has no act instead of showing
                        nothing. Absence is never a result. */}
                    <td className="p-1.5 align-top sm:p-2">
                      <div className="flex flex-wrap items-center gap-1">
                        {row.medication_id ? (
                          <Button
                            size="sm"
                            variant="outline"
                            /* 44px on the phone: hit-tested, the row's acts measured 60x36 at 390 -
                               under the touch floor, on the controls the screen is for. */
                            className="min-h-11 whitespace-normal sm:min-h-0 sm:whitespace-nowrap"
                            onClick={() => setSubsFor(row)}
                          >
                            {t('shortages.substitutes')}
                          </Button>
                        ) : canEdit ? (
                          <Button
                            size="sm"
                            variant="outline"
                            className="min-h-11 whitespace-normal sm:min-h-0 sm:whitespace-nowrap"
                            onClick={() => setLinkFor(row)}
                          >
                            {t('shortages.link_item')}
                          </Button>
                        ) : (
                          <span className="block max-w-30 text-xs text-ink-muted">
                            {t('shortages.no_catalog_item')}
                          </span>
                        )}
                        {kind === 'market' && row.status === 'unavailable' && canEdit && (
                          <Button
                            size="sm"
                            variant="outline"
                            className="min-h-11 whitespace-normal sm:min-h-0 sm:whitespace-nowrap"
                            onClick={async () => {
                              try {
                                await shortageAskAgain(branchId, row.id);
                                queryClient.invalidateQueries({
                                  queryKey: ['shortages', branchId],
                                });
                              } catch (e) {
                                onErr(e);
                              }
                            }}
                          >
                            {t('shortages.asked_again')}
                          </Button>
                        )}
                      </div>
                      {!row.medication_id && canEdit && (
                        <span className="mt-0.5 hidden text-xs text-ink-muted sm:block">
                          {t('shortages.no_catalog_item')}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={7} className="p-6 text-center text-ink-muted">
                      {t('shortages.empty')}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
          {!listQuery.isError && !listQuery.isLoading && total > rows.length && (
            <p data-sh-window="" className="border-t border-border p-3 text-xs text-ink-muted">
              {t('shortages.window')
                .replace('{shown}', String(rows.length))
                .replace('{total}', String(total))}
            </p>
          )}
        </CardContent>
      </Card>

      {subsFor && (
        <SubstitutesModal branchId={branchId} item={subsFor} onClose={() => setSubsFor(null)} />
      )}
      {addOpen && (
        <AddItemModal branchId={branchId} defaultKind={kind} onClose={() => setAddOpen(false)} />
      )}
      {linkFor && (
        <LinkItemModal branchId={branchId} item={linkFor} onClose={() => setLinkFor(null)} />
      )}
      {orderFor && (
        <SupplierPickerModal
          title={t('shortages.mark_ordered')}
          onPick={(supplierId) => {
            bulkMut.mutate({ ids: orderFor, action: 'mark_ordered', supplierId });
            setOrderFor(null);
          }}
          onClose={() => setOrderFor(null)}
        />
      )}
      {poFor && (
        <SupplierPickerModal
          title={t('shortages.create_po')}
          onPick={(supplierId) => {
            try {
              createShortagePo(branchId, poFor, supplierId)
                .then((r) => {
                  toast.success(`${t('shortages.po_created')}: ${r.po_number}`);
                  setSelected(new Set());
                  queryClient.invalidateQueries({ queryKey: ['shortages', branchId] });
                })
                .catch(onErr);
            } catch (e) {
              onErr(e);
            }
            setPoFor(null);
          }}
          onClose={() => setPoFor(null)}
        />
      )}
    </div>
  );
}

function SubstitutesModal({
  branchId,
  item,
  onClose,
}: {
  branchId: string;
  item: ShortageItem;
  onClose: () => void;
}) {
  const subsQuery = useQuery({
    queryKey: ['sh-subs', branchId, item.id],
    queryFn: () => getShortageSubstitutes(branchId, item.id),
  });
  const subs = subsQuery.data?.items ?? [];

  return (
    <Modal open onClose={onClose} title={t('shortages.substitutes')}>
      <div className="space-y-3">
        <div className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink">
          {t('shortages.substitute_warning')}
        </div>
        {subsQuery.isLoading ? (
          <Spinner />
        ) : subs.length === 0 ? (
          <p className="text-sm text-ink-muted">{t('shortages.no_substitutes')}</p>
        ) : (
          <table className="w-full text-sm">
            {/* THE NUMBER NEEDS ITS NAME. `on_hand` printed as a bare figure beside the medicine, so a
                pharmacist could not tell packs from units - the same defect as money without its unit. */}
            <thead>
              <tr className="border-b border-border text-xs text-ink-muted">
                <th className="p-2 text-start">{t('shortages.substitute_col')}</th>
                <th className="p-2 text-start">{t('shortages.substitute_ingredient')}</th>
                <th className="p-2 text-start">{t('shortages.substitute_match')}</th>
                <th className="p-2 text-end">{t('shortages.col_available_units')}</th>
              </tr>
            </thead>
            <tbody>
              {subs.map((s) => (
                <tr key={s.medication_id} className="border-b border-border">
                  <td className="p-2">{s.name}</td>
                  <td className="p-2 text-xs text-ink-muted">
                    {s.scientific_name}
                    {s.strength || s.dosage_form ? (
                      <span className="ms-1">
                        · {[s.strength, s.dosage_form].filter(Boolean).join(' ')}
                      </span>
                    ) : null}
                  </td>
                  <td className="p-2">
                    {s.match === 'needs_review' ? (
                      <div>
                        <Badge tone="warning">{t('shortages.substitute_needs_review')}</Badge>
                        {/* WHY IT NEEDS REVIEW, IN WORDS. The reason lived only in a `title=`, and a
                            touch screen has no hover: at 390 the pharmacist saw a warning chip and no
                            reason for it. */}
                        {s.reason_key ? (
                          <span className="mt-0.5 block text-xs text-ink-muted">
                            {t(s.reason_key)}
                          </span>
                        ) : null}
                      </div>
                    ) : null}
                  </td>
                  <td className="p-2 text-end tabular-nums">{s.on_hand}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="flex justify-end">
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function SupplierPickerModal({
  title,
  onPick,
  onClose,
}: {
  title: string;
  onPick: (supplierId: string) => void;
  onClose: () => void;
}) {
  const suppliersQuery = useQuery({ queryKey: ['sh-suppliers'], queryFn: listSuppliers });
  const [supplierId, setSupplierId] = useState('');
  const suppliers = suppliersQuery.data ?? [];

  return (
    <Modal open onClose={onClose} title={title}>
      <div className="space-y-3">
        <div className="space-y-1">
          <Label>{t('shortages.supplier')}</Label>
          <Select
            aria-label={t('shortages.supplier')}
            value={supplierId}
            onChange={(e) => setSupplierId(e.target.value)}
          >
            <option value="">{t('common.not_selected')}</option>
            {suppliers.map((s: { id: string; name: string }) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
          <Button disabled={!supplierId} onClick={() => onPick(supplierId)}>
            {t('common.ok')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ---------------- link a free-text shortage to a catalogue item ----------------

/**
 * A shortage recorded from a name the catalogue did not have could never be counted, ordered or
 * matched to substitutes: PATCH /shortages had no medication_id, so the row was stuck. This dialog
 * is the missing act - search the catalogue, pick the item, and the row becomes a real shortage.
 * The requested name stays on the row: it is what the customer said, and the link is what makes it
 * actionable.
 */
function LinkItemModal({
  branchId,
  item,
  onClose,
}: {
  branchId: string;
  item: ShortageItem;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  // Adding to the catalogue is a catalogue write, not a shortage write: a cashier records what the
  // customer asked for but does not decide what the pharmacy stocks. The API enforces it; the screen
  // says it, because a button that answers 403 is a button that lied about what it would do.
  const canAddItem = useAuth((st) => st.hasPermission('inventory.add'));
  const [term, setTerm] = useState('');
  const searchQuery = useQuery({
    queryKey: ['sh-link-search', term],
    queryFn: () => searchMedications(term.trim()),
    enabled: term.trim().length >= 2,
  });
  const results = searchQuery.data ?? [];
  // A MISMATCH IS A QUESTION, NOT A REFUSAL. When the chosen item's name does not match what the
  // customer said, the API says so with the score; the pharmacist decides, and the decision is recorded.
  const [mismatch, setMismatch] = useState<{ id: string; message: string } | null>(null);
  const lastPick = useRef<string | null>(null);
  const mut = useMutation({
    mutationFn: (vars: { medicationId: string; override: boolean }) =>
      patchShortage(branchId, item.id, {
        medicationId: vars.medicationId,
        overrideNameMismatch: vars.override,
      }),
    onSuccess: () => {
      toast.success(t('shortages.linked'));
      queryClient.invalidateQueries({ queryKey: ['shortages', branchId] });
      onClose();
    },
    onError: (e: unknown) => {
      const details =
        typeof e === 'object' && e !== null ? (e as { details?: unknown }).details : undefined;
      const reason =
        typeof details === 'object' && details !== null
          ? (details as { reason?: unknown }).reason
          : undefined;
      const lastId = lastPick.current;
      if (reason === 'medication_name_mismatch' && lastId) {
        // THE REASON, NOT THE CODE. `formatApiErrorMessage` falls back to «بيانات غير صالحة. راجع
        // الحقول» for E-VAL-001, which tells a pharmacist nothing about why this link was refused.
        // The score the API sent is the sentence: it says how far apart the two names are.
        const score =
          typeof details === 'object' && details !== null
            ? (details as { score?: unknown }).score
            : undefined;
        // The score is a percentage, and a percentage is written by the formatter that owns the
        // sign and the precision - not glued together here, where a locale change cannot reach it.
        const pct = typeof score === 'number' ? formatPercent(score * 100, 0) : '—';
        setMismatch({
          id: lastId,
          message: t('shortages.link_mismatch').replace('{score}', pct),
        });
        return;
      }
      onErr(e);
    },
  });

  // THE EMPTY RESULT IS THE COMMON CASE, NOT THE EDGE: a shortage written from a free-text name is a
  // customer asking for something the catalogue does not stock. Saying "no match" and offering only
  // «إغلاق» left the pharmacist with nowhere to go, and the row stayed uncountable - which is the
  // defect this dialog exists to close, reached through the fix for it.
  const createMut = useMutation({
    mutationFn: () => createItemForShortage(branchId, item.id),
    onSuccess: (res) => {
      // THREE OUTCOMES, NOT TWO. An item can be created, an existing item can be linked, or the
      // request can be folded into a shortage the branch already had for that medicine - and the
      // third one changes what the pharmacist should do next, because there is nothing to add.
      toast.success(
        (res.merged_shortage_id
          ? t('shortages.item_merged')
          : res.created
            ? t('shortages.item_created')
            : t('shortages.item_linked_existing')
        ).replace('{name}', res.medication_name),
      );
      queryClient.invalidateQueries({ queryKey: ['shortages', branchId] });
      queryClient.invalidateQueries({ queryKey: ['sh-link-search'] });
      onClose();
    },
    onError: onErr,
  });

  return (
    <Modal open onClose={onClose} title={t('shortages.link_title')}>
      <div className="space-y-3">
        <p className="text-sm text-ink-muted">{t('shortages.link_hint')}</p>
        <div className="rounded-md border border-border px-3 py-2 text-sm">{item.name_text}</div>
        <div className="space-y-1">
          <Label>{t('shortages.item_search')}</Label>
          <Input
            aria-label={t('shortages.item_search')}
            autoFocus
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            placeholder={t('shortages.item_search_placeholder')}
          />
        </div>
        {term.trim().length >= 2 &&
          (searchQuery.isLoading ? (
            <div className="flex justify-center p-3">
              <Spinner />
            </div>
          ) : results.length === 0 ? (
            <div className="space-y-2 rounded-md border border-border p-3">
              <p className="text-sm text-ink-muted">{t('shortages.no_results')}</p>
              {canAddItem ? (
                <>
                  <p className="text-sm">{t('shortages.no_item_hint')}</p>
                  <Button
                    className="min-h-11"
                    disabled={createMut.isPending}
                    onClick={() => createMut.mutate()}
                  >
                    {t('shortages.no_item_action').replace('{name}', item.name_text)}
                  </Button>
                </>
              ) : (
                <p className="text-sm text-ink-muted">{t('shortages.no_item_permission')}</p>
              )}
            </div>
          ) : (
            <ul className="max-h-64 overflow-auto rounded-[var(--radius-md)] border border-border">
              {results.map((m) => (
                <li key={m.id}>
                  <button
                    type="button"
                    className="block min-h-11 w-full border-s-2 border-s-transparent px-3 py-2 text-start text-sm hover:border-s-primary-600 hover:bg-primary-50 focus-visible:border-s-primary-600 focus-visible:outline-2 focus-visible:outline-primary-500"
                    disabled={mut.isPending}
                    onClick={() => {
                      lastPick.current = m.id;
                      setMismatch(null);
                      mut.mutate({ medicationId: m.id, override: false });
                    }}
                  >
                    {m.trade_name_ar ?? m.trade_name}
                  </button>
                </li>
              ))}
            </ul>
          ))}
        {mismatch && (
          <div className="space-y-2 rounded-md border border-warning bg-warning-soft p-3 text-sm text-warning-ink">
            <p>{mismatch.message}</p>
            <Button
              size="sm"
              onClick={() => {
                const id = mismatch.id;
                setMismatch(null);
                mut.mutate({ medicationId: id, override: true });
              }}
            >
              {t('shortages.link_anyway')}
            </Button>
          </div>
        )}
        <div className="flex justify-end">
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ---------------- add-item form (page-level manual entry) ----------------

function AddItemModal({
  branchId,
  defaultKind,
  onClose,
}: {
  branchId: string;
  defaultKind: 'pharmacy' | 'market';
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<'pharmacy' | 'market'>(defaultKind);
  // smart default: a market entry is usually a customer request; a pharmacy
  // entry is usually a staff-noticed stockout
  const [source, setSource] = useState<'manual' | 'customer_request'>(
    defaultKind === 'market' ? 'customer_request' : 'manual',
  );
  const [term, setTerm] = useState('');
  const [picked, setPicked] = useState<MedOption | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [qty, setQty] = useState('1');
  const [customerName, setCustomerName] = useState('');
  const [customerPhone, setCustomerPhone] = useState('');
  const [notes, setNotes] = useState('');

  // catalog search only helps when ≥2 chars; free text stays available
  const searchQuery = useQuery({
    queryKey: ['sh-item-search', term],
    queryFn: () => searchMedications(term.trim()),
    enabled: picked === null && term.trim().length >= 2,
  });
  const results = searchQuery.data ?? [];
  const freeName = picked === null ? term.trim() : '';

  const [submitError, setSubmitError] = useState<string | null>(null);
  const mut = useMutation({
    mutationFn: () =>
      createShortage({
        branchId,
        kind,
        source,
        medicationId: picked?.id,
        nameText: picked ? undefined : freeName,
        qtyNeeded: qty.trim() || '1',
        customerName: customerName.trim() || undefined,
        customerPhone: customerPhone.trim() || undefined,
        notes: notes.trim() || undefined,
      }),
    onSuccess: () => {
      toast.success(t('shortages.added'));
      queryClient.invalidateQueries({ queryKey: ['shortages', branchId] });
      onClose();
    },
    // Same rule as the bulk bar: the dialog states the refusal and does not also toast it.
    onError: (e: unknown) => setSubmitError(formatApiErrorMessage(e, 'shortages.add_failed')),
  });

  const needsPhone = customerName.trim() !== '' && customerPhone.trim() === '';
  const canSubmit = (picked !== null || freeName.length >= 2) && !needsPhone;

  return (
    <Modal open onClose={onClose} title={t('shortages.add_title')}>
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <Label>{t('shortages.kind')}</Label>
            <Select
              aria-label={t('shortages.kind')}
              value={kind}
              onChange={(e) => {
                const k = e.target.value as 'pharmacy' | 'market';
                setKind(k);
                setSource(k === 'market' ? 'customer_request' : 'manual');
              }}
            >
              <option value="pharmacy">{t('shortages.tab_pharmacy')}</option>
              <option value="market">{t('shortages.tab_market')}</option>
            </Select>
          </div>
          <div className="space-y-1">
            <Label>{t('shortages.source')}</Label>
            <Select
              aria-label={t('shortages.source')}
              value={source}
              onChange={(e) => setSource(e.target.value as 'manual' | 'customer_request')}
            >
              <option value="manual">{t('shortages.source_manual')}</option>
              <option value="customer_request">{t('shortages.source_customer')}</option>
            </Select>
          </div>
        </div>

        {picked ? (
          <div className="flex items-center justify-between rounded-md border border-border px-3 py-2 text-sm">
            <span>{picked.trade_name_ar ?? picked.trade_name}</span>
            <Button size="sm" variant="ghost" onClick={() => setPicked(null)}>
              ✕
            </Button>
          </div>
        ) : (
          <div className="relative space-y-1">
            <Label>{t('shortages.item_search')}</Label>
            <Input
              aria-label={t('shortages.item_search')}
              autoFocus
              value={term}
              onChange={(e) => {
                setTerm(e.target.value);
                setSearchOpen(true);
              }}
              onFocus={() => setSearchOpen(true)}
              placeholder={t('shortages.item_search_placeholder')}
            />
            {searchOpen && term.trim().length >= 2 && (
              <div className="absolute z-10 mt-1 w-full overflow-hidden rounded-[var(--radius-md)] border border-border bg-panel shadow-lg">
                {searchQuery.isLoading ? (
                  <div className="flex justify-center p-3">
                    <Spinner />
                  </div>
                ) : results.length === 0 ? (
                  <p className="px-3 py-2 text-sm text-ink-muted">
                    {t('shortages.item_free_hint')}
                  </p>
                ) : (
                  results.map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      className="block min-h-11 w-full border-s-2 border-s-transparent px-3 py-2 text-start text-sm hover:border-s-primary-600 hover:bg-primary-50 focus-visible:border-s-primary-600 focus-visible:outline-2 focus-visible:outline-primary-500"
                      onClick={() => {
                        setPicked(m);
                        setSearchOpen(false);
                      }}
                    >
                      {m.trade_name_ar ?? m.trade_name}
                    </button>
                  ))
                )}
              </div>
            )}
            {term.trim().length > 0 && term.trim().length < 2 && (
              <p className="text-xs text-ink-faint">{t('shortages.item_free_hint')}</p>
            )}
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <Label>{t('shortages.col_qty')}</Label>
            <Input
              aria-label={t('shortages.col_qty')}
              className="tabular-nums"
              inputMode="decimal"
              value={qty}
              onChange={(e) => setQty(e.target.value)}
            />
          </div>
          {/* WHO TO CALL BACK IS NOT BEHIND A SWITCH. These two fields used to render only when
              المصدر was «طلب عميل», so the form a pharmacist opens from the pharmacy list had
              nowhere to write the name and number of the person waiting - the two facts the row
              exists for. They are always here now; a staff-noticed stockout leaves them empty. */}
          <div className="space-y-1">
            <Label>{t('shortages.customer_name')}</Label>
            <Input
              aria-label={t('shortages.customer_name')}
              value={customerName}
              onChange={(e) => setCustomerName(e.target.value)}
            />
          </div>
        </div>
        <div className="space-y-1">
          <Label>{t('shortages.customer_phone')}</Label>
          <Input
            aria-label={t('shortages.customer_phone')}
            aria-required={customerName.trim() !== ''}
            aria-invalid={needsPhone || undefined}
            value={customerPhone}
            onChange={(e) => setCustomerPhone(e.target.value)}
          />
          {/* A NAME WITH NO NUMBER IS A CUSTOMER NOBODY CAN CALL - the state this screen exists to
              prevent. The field is optional only while there is no name; once a name is typed the
              number is what makes the callback possible, and the sentence is also the reason the
              submit is disabled rather than a silent refusal. */}
          {needsPhone && <p className="text-xs text-danger">{t('shortages.phone_required')}</p>}
        </div>
        {/* THE HINT'S WORK IS DONE THE MOMENT A NAME IS TYPED. It exists to explain why two callback
            fields are on the staff-noticed path at all; once the refusal is showing, the product is
            already saying the same thing in red, and two sentences about one requirement read as noise. */}
        {source === 'manual' && !needsPhone && (
          <p className="text-xs text-ink-faint">{t('shortages.customer_optional_hint')}</p>
        )}
        <div className="space-y-1">
          <Label>{t('shortages.notes')}</Label>
          <Input
            aria-label={t('shortages.notes')}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </div>

        {submitError && (
          <p role="alert" className="text-sm text-danger">
            {submitError}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
          <Button
            data-sh-add-submit=""
            disabled={!canSubmit || mut.isPending}
            onClick={() => mut.mutate()}
          >
            {mut.isPending ? <Spinner /> : t('shortages.add_item')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
