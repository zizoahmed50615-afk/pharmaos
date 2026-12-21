'use client';

import { Modal, Button, Label, Select, Spinner } from '@pharmaos/ui';
import { BranchReadFailedInline } from '@/components/branch-read-failed';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';

import {
  catalogImportTemplateUrl,
  importCatalog,
  listInventoryBranches,
  type CatalogImportReport,
  type CatalogRejectedRow,
} from '@/lib/api';
import { canApply, isAborted } from '@/lib/catalog-import-outcome';
import { formatCount } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

// Mirrors CATALOG_IMPORT_MAX_BYTES in apps/api/.../services/catalog_io_service.py.
// The server is the authority; this only saves the user a doomed upload.
const MAX_IMPORT_BYTES = 25 * 1024 * 1024;

/** Which spreadsheet column a rejection is about — the reason code names the
 *  rule, the user needs the column to go and fix the cell. */
/**
 * HOW MANY REJECTED ROWS EACH SHAPE DRAWS. The phone draws blocks and the wide screen draws a
 * table, and the remainder line under each must be computed from the count that shape actually
 * rendered - not from one shared constant, which is how a thirty-row file came to be reconciled
 * as twenty-nine at 390.
 */
const PHONE_REJECTED_SHOWN = 2;
const TABLE_REJECTED_SHOWN = 3;

const REJECT_COLUMN: Record<string, string> = {
  empty_name: 'trade_name_en',
  trade_name_too_long: 'trade_name_en',
  bad_price: 'price_egp',
  empty_price: 'price_egp',
  zero_price: 'price_egp',
  invalid_shelf: 'shelf_location',
  missing_expiry: 'expiry_date',
  bad_expiry: 'expiry_date',
  expired_batch: 'expiry_date',
  missing_batch_number: 'batch_number',
  batch_number_too_long: 'batch_number',
  duplicate_batch_in_file: 'batch_number',
  bad_quantity: 'quantity',
  bad_purchase_price: 'purchase_price',
  bad_reorder_point: 'reorder_point',
  bad_min_stock_level: 'min_stock_level',
  bad_max_stock_level: 'max_stock_level',
  branch_mismatch: 'branch',
  bad_requires_prescription: 'requires_prescription',
  bad_controlled_substance: 'controlled_substance',
};

/** Every reason a rejected row carries: one row can fail several independent
 *  checks (a bad price AND an unreadable flag cell), so the payload sends a
 *  list and the first one stays in `reason` for older callers. */
const reasonsOf = (r: CatalogRejectedRow): string[] => r.reasons ?? [r.reason];

/** The spreadsheet columns a row's reasons point at, deduped, for the column cell. */
const columnsOf = (r: CatalogRejectedRow): string =>
  Array.from(
    new Set(
      reasonsOf(r)
        .map((x) => REJECT_COLUMN[x])
        .filter(Boolean),
    ),
  ).join(', ') || '—';

/**
 * Catalog import (super_admin only): branch + file, PREVIEW (dry_run) first —
 * the button that writes stays disabled until one preview succeeded — then
 * apply. Follows the license-upload file-input and medication-editor modal
 * conventions (CLAUDE.md UX rule: never the browser's default dialogs).
 */
export function CatalogImportModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [branchId, setBranchId] = useState('');
  const [report, setReport] = useState<CatalogImportReport | null>(null);
  const [showHelp, setShowHelp] = useState(false);
  // One successful execution per file — re-running the same file would double
  // the batch quantities (the DB deliberately has no batch-number uniqueness).
  const [applied, setApplied] = useState(false);
  // The server's own message, kept on screen (a toast vanishes before the
  // user can read a long reason, and 'E-VAL-001' told them nothing).
  const [error, setError] = useState<string | null>(null);

  const branchesQuery = useQuery({
    queryKey: ['inv-branches'],
    queryFn: listInventoryBranches,
    enabled: open,
  });
  const branches = branchesQuery.data ?? [];
  const effectiveBranch = branchId || branches[0]?.id || '';

  const previewMut = useMutation({
    mutationFn: () => importCatalog(file as File, effectiveBranch, true),
    onSuccess: (data) => {
      setReport(data);
      setError(null);
      if (data.rejected.length === 0) toast.success(t('catalog.import_preview') + ' ✓');
    },
    onError: (e) => {
      const message = formatApiErrorMessage(e);
      setError(message);
      toast.error(message);
    },
  });

  const applyMut = useMutation({
    mutationFn: () => importCatalog(file as File, effectiveBranch, false),
    onSuccess: (data) => {
      setReport(data);
      if (isAborted(data)) {
        // all-or-nothing: nothing was written — the report lists every failing row
        toast.error(t('catalog.import_aborted'));
        return;
      }
      setApplied(true);
      toast.success(t('catalog.import_result_ok'));
      qc.invalidateQueries({ queryKey: ['medications'] });
      qc.invalidateQueries({ queryKey: ['inventory'] });
      qc.invalidateQueries({ queryKey: ['inv-branches'] });
    },
    onError: (e) => {
      const message = formatApiErrorMessage(e);
      setError(message);
      toast.error(message);
    },
  });

  const onFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const chosen = e.target.files?.[0];
    e.target.value = '';
    if (!chosen) return;
    if (chosen.size > MAX_IMPORT_BYTES) {
      const message = `${t('errors.E-VAL-001')} (${(chosen.size / 1024 / 1024).toFixed(1)} MB > ${(
        MAX_IMPORT_BYTES /
        1024 /
        1024
      ).toFixed(0)} MB)`;
      setError(message);
      toast.error(message);
      return;
    }
    setError(null);
    setFile(chosen);
    setReport(null); // a new file invalidates the previous preview
    setApplied(false);
  };

  const busy = previewMut.isPending || applyMut.isPending;
  // Execute stays locked until a PREVIEW of the CURRENT file succeeded (and
  // only once per file) — never a blind write.
  // A PREVIEW WITH NOTHING TO WRITE IS NOT AN ACTION. Measured in the failed state at 390:
  // thirty rows rejected, «أدوية جديدة 0», «أدوية قائمة ستُحدَّث 0», and «تنفيذ الاستيراد»
  // was still the filled primary - a button that would import nothing, offered as the one
  // thing to do next on the screen whose message is that nothing can be imported.
  const nothingToWrite =
    report !== null &&
    report.outcome === 'preview' &&
    (report.to_create ?? 0) + (report.to_update ?? 0) === 0;
  const canApplyNow = report !== null && canApply(report) && !nothingToWrite && !applied;
  const canPreview = file !== null && effectiveBranch !== '';

  const close = () => {
    if (busy) return;
    setFile(null);
    setReport(null);
    onClose();
  };

  return (
    <Modal open={open} onClose={close} title={t('catalog.import_title')} className="max-w-2xl">
      <div className="space-y-4">
        {/* always visible (operational note from review): a large import holds
            inventory row locks for minutes — schedule it for quiet hours */}
        <p className="rounded-[var(--radius-sm)] bg-warning-soft p-2.5 text-xs leading-5 text-warning-ink">
          ⚠ {t('catalog.import_timing_warning')}
        </p>
        {/* THE PREVIEW IS A PROMISE, THE EXECUTE IS THE FACT. Measured on the first completed-import
            shoot: after a real import the dialog painted exactly what it painted before one - the
            same numbers, the same filled button, and a toast that had already faded - so the state
            could not be told from the preview by anyone reading the frame. The shelf import already
            says this in words (shelf-import-modal); this is the same sentence for the same state. */}
        {applied && (
          <p
            role="status"
            className="rounded-[var(--radius-sm)] bg-success-soft p-2 text-xs leading-5 text-success-ink"
          >
            {t('catalog.import_result_ok')}
          </p>
        )}
        {/* A CONTROL ON A TOUCH WIDTH IS 44px IN ITS SMALLER DIMENSION. Measured on set11: this
            disclosure was 96x22, the only control in the pack under 44, and it sits in a dialog
            that is opened on a phone. The row grows to the floor; the words keep their size. */}
        <button
          type="button"
          className="flex min-h-11 w-full items-center gap-1 rounded-md text-start text-sm font-medium text-primary-600 hover:underline"
          onClick={() => setShowHelp((v) => !v)}
        >
          {showHelp ? '▾' : '▸'} {t('catalog.import_help_title')}
        </button>
        {showHelp && (
          <div className="space-y-2 rounded-[var(--radius-md)] bg-surface p-3 text-sm leading-6 text-ink-muted">
            <p>{t('catalog.import_help_body')}</p>
            <a
              href={catalogImportTemplateUrl()}
              className="inline-block font-medium text-primary-600 hover:underline"
              onClick={(e) => e.stopPropagation()}
            >
              {t('catalog.import_template')} ↓
            </a>
          </div>
        )}

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label>{t('catalog.import_branch')}</Label>
            <Select
              aria-label={t('catalog.import_branch')}
              value={effectiveBranch}
              onChange={(e) => setBranchId(e.target.value)}
            >
              {branches.length === 0 && (
                // A FAILED READ IS NOT A LIST THAT IS STILL COMING. This option said «جارٍ التحميل»
                // forever when the branch read answered 500, so the import form sat there looking
                // busy with its one required field empty and nothing to press.
                <option value="">
                  {branchesQuery.isError ? t('branch_read.option') : t('common.loading_short')}
                </option>
              )}
              {branches.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </Select>
            {branchesQuery.isError && (
              <BranchReadFailedInline
                error={branchesQuery.error}
                onRetry={() => void branchesQuery.refetch()}
              />
            )}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label>{t('catalog.import_file_label')}</Label>
            <div className="flex items-center gap-2">
              <input
                ref={fileRef}
                type="file"
                accept=".xlsx,.xlsm,.csv"
                className="hidden"
                onChange={onFile}
              />
              <Button
                type="button"
                variant="outline"
                onClick={() => fileRef.current?.click()}
                disabled={busy}
              >
                {t('catalog.import_pick_file')}
              </Button>
              {file && (
                <span className="truncate text-xs text-ink-muted" title={file.name}>
                  {file.name}
                </span>
              )}
            </div>
          </div>
        </div>

        {error && (
          <p
            role="alert"
            className="whitespace-pre-line rounded-[var(--radius-sm)] border border-danger-border bg-danger-soft p-2.5 text-sm leading-6 text-danger-ink"
          >
            {error}
          </p>
        )}

        {report && (
          <div className="space-y-3 rounded-[var(--radius-md)] border border-border p-3 text-sm">
            {report.outcome === 'preview' && (
              <p className="rounded-[var(--radius-sm)] bg-warning-soft p-2 text-xs text-warning-ink">
                {t('catalog.import_dry_note')}
              </p>
            )}
            {/* THE TILES GO WHEN THEY ALL SAY ZERO. Measured at 390 on a file where every row was
                rejected: «أدوية جديدة 0 / أدوية قائمة ستُحدَّث 0 / تشغيلات ستُضاف 0 / إجمالي الكمية 0»
                took 120px above the rejected table, and the table's body was pushed out of the
                dialog's view - the screen said thirty rows were rejected and named none of them.
                Four zeroes carry no information the rejection line does not already carry, so the
                space goes to the rows that do. */}
            {!(nothingToWrite && report.rejected.length > 0) && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {(report.outcome === 'preview' ? report.to_create : report.created) !==
                  undefined && (
                  <Stat
                    label={
                      applied
                        ? t('catalog.import_will_create_done')
                        : t('catalog.import_will_create')
                    }
                    value={String(report.outcome === 'preview' ? report.to_create : report.created)}
                  />
                )}
                {(report.outcome === 'preview' ? report.to_update : report.updated) !==
                  undefined && (
                  <Stat
                    label={
                      applied
                        ? t('catalog.import_will_update_done')
                        : t('catalog.import_will_update')
                    }
                    value={String(report.outcome === 'preview' ? report.to_update : report.updated)}
                  />
                )}
                <Stat
                  label={applied ? t('catalog.import_batches_done') : t('catalog.import_batches')}
                  value={String(report.batches)}
                />
                {(report.batches_skipped ?? 0) > 0 && (
                  <Stat
                    label={t('catalog.import_batches_skipped')}
                    value={String(report.batches_skipped)}
                  />
                )}
                <Stat
                  label={
                    applied ? t('catalog.import_qty_total_done') : t('catalog.import_qty_total')
                  }
                  value={`${formatCount(Number(report.quantity_total))} ${t('catalog.unit_box')}`}
                />
              </div>
            )}
            {(report.requires_prescription_defaulted ?? 0) > 0 && (
              <p className="rounded-[var(--radius-sm)] bg-warning-soft p-2 text-xs leading-5 text-warning-ink">
                {t('catalog.import_rx_defaulted')}: {report.requires_prescription_defaulted}
              </p>
            )}
            {(report.flag_mismatch_count ?? 0) > 0 && (
              <p className="rounded-[var(--radius-sm)] bg-warning-soft p-2 text-xs leading-5 text-warning-ink">
                {t('catalog.import_flag_mismatch')}: {report.flag_mismatch_count}
              </p>
            )}
            {report.rejected.length > 0 && (
              <div>
                <p className="mb-1 font-medium text-danger-ink">
                  {t('catalog.import_rejected')} (
                  {/* THE COUNT AND ITS "+" ARE ONE RUN. "50+" in an Arabic line can print as "+50" - the
                      sign is a neutral and takes the paragraph's direction - so the pair is isolated and
                      reads as the one number it is. */}
                  <span dir="ltr" className="inline-block [unicode-bidi:isolate]">
                    {report.rejected.length}
                    {report.rejected.length >= 50 ? '+' : ''}
                  </span>
                  )
                </p>
                {/* THE REMAINDER IS DRAWN WHERE THE READER IS, WHICH IS NOT UNDER THE LAST CARD.
                    Measured on set12 at 390: the line existed in the DOM, computed correctly, and
                    sat below the second card inside a dialog body that scrolls - so the frame showed
                    thirty rejected, two cards, and nothing about the other twenty-eight. A count a
                    reader has to scroll to find is a count that is not on the screen. It sits under
                    the heading now, above the cards, and each shape states its own number. */}
                {report.rejected.length > PHONE_REJECTED_SHOWN && (
                  <p className="mb-1 text-xs text-ink-muted md:hidden">
                    {t('catalog.import_rejected_more', {
                      n: String(report.rejected.length - PHONE_REJECTED_SHOWN),
                    })}
                  </p>
                )}
                {report.rejected.length > TABLE_REJECTED_SHOWN && (
                  <p className="mb-1 hidden text-xs text-ink-muted md:block">
                    {t('catalog.import_rejected_more', {
                      n: String(report.rejected.length - TABLE_REJECTED_SHOWN),
                    })}
                  </p>
                )}
                <p className="mb-1 text-xs leading-5 text-ink-muted">
                  {/* Rows per reason. A row can carry more than one reason, so these
                      counts can add up past the ROW count printed above — the number
                      above the table stays the number of rejected rows. */}
                  {/* NO PER-REASON COUNTS. The line read «30 × الكمية ... · 30 × اكتب التاريخ ...»,
                      which reads as a multiplier rather than as "thirty rows broke this", and the
                      count is already stated once in the heading above. What a reader needs from
                      this line is which reasons exist; the number is above it. */}
                  {Array.from(new Set(report.rejected.flatMap((r) => reasonsOf(r)))).map(
                    (reason) => (
                      <span key={reason} className="inline-block">
                        {`${t(`catalog.reject.${reason}`)}${
                          REJECT_COLUMN[reason] ? ` (${REJECT_COLUMN[reason]})` : ''
                        }`}
                        <span aria-hidden> · </span>
                      </span>
                    ),
                  )}
                </p>
                <div className="space-y-1.5 md:hidden">
                  {report.rejected.slice(0, PHONE_REJECTED_SHOWN).map((r, i) => (
                    <div
                      key={`${r.row}-b-${i}`}
                      className="rounded-[var(--radius-sm)] border border-border p-2 text-xs"
                    >
                      <p className="font-medium">
                        <span dir="ltr">{r.row}</span>
                        {' · '}
                        <span dir="auto">{r.trade_name ?? '—'}</span>
                      </p>
                      <p className="mt-0.5 text-ink-muted" dir="ltr">
                        {t('catalog.import_column')}: {columnsOf(r)}
                      </p>
                      <p className="mt-0.5 text-ink-muted">
                        {t('catalog.import_reason')}:{' '}
                        {reasonsOf(r)
                          .map((x) => t(`catalog.reject.${x}`))
                          .join(' · ')}
                      </p>
                    </div>
                  ))}
                  {/* THE REMAINDER IS TOTAL MINUS WHAT IS ON SCREEN. This paragraph used to sit
                      outside both branches and subtract a fixed three, while the phone draws two
                      blocks: at 390 the heading said «صفوف مرفوضة (30)», two blocks rendered, and
                      the line said twenty-seven more - twenty-nine against thirty, one short in
                      the one place a pharmacist reconciles the file. */}
                </div>
                <div className="hidden rounded-[var(--radius-sm)] border border-border md:block">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-ink-muted">
                        <th className="p-1.5 text-start">{t('catalog.import_row')}</th>
                        <th className="p-1.5 text-start">{t('catalog.import_name')}</th>
                        <th className="p-1.5 text-start">{t('catalog.import_column')}</th>
                        <th className="p-1.5 text-start">{t('catalog.import_reason')}</th>
                      </tr>
                    </thead>
                    {/* ON A PHONE THE TABLE SHOWS THE FIRST THREE AND SAYS HOW MANY MORE.
                        Measured at 390 with thirty rejected rows: one row was 243px tall because the
                        reason wraps in a 390 dialog, so even the first row ran past the scroll box's
                        edge and the screen named none of the thirty. Three rows and a count is the
                        phone shape; the full table is what a wide screen gets. */}
                    {/* ON A PHONE THIS IS NOT A FOUR-COLUMN TABLE. Measured at 390: the «الاسم»
                        header measured zero wide, so the row number sat under «الصف», the name under
                        «العمود», the columns under «السبب», and the actual reason was crushed into
                        forty pixels - one word per line - with no header above it. The state that
                        exists to say which column to fix named the wrong one. Below md each rejected
                        row is a block at full width; from md up it stays a table. */}
                    <tbody className="max-md:hidden">
                      {report.rejected.slice(0, TABLE_REJECTED_SHOWN).map((r, i) => (
                        <tr key={`${r.row}-${i}`} className="border-b border-border/60">
                          <td className="p-1.5" dir="ltr">
                            {r.row}
                          </td>
                          <td className="max-w-40 break-words p-1.5">{r.trade_name ?? '—'}</td>
                          <td className="p-1.5 font-mono text-xs text-ink-muted" dir="ltr">
                            {columnsOf(r)}
                          </td>
                          <td className="p-1.5 text-ink-muted">
                            {reasonsOf(r)
                              .map((x) => t(`catalog.reject.${x}`))
                              .join(' · ')}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}

        {/* THE ACTIONS DO NOT SCROLL AWAY. Measured in the failed state at 390 with thirty
            rejected rows: the dialog is 812 tall, its body scrolls, and «إلغاء» and
            «تنفيذ الاستيراد» were below the fold - the one state where somebody needs to leave
            or retry is the state where the way out was invisible. Sticky against the bottom of
            the scroll area, reaching the panel's own edges so it reads as a footer. */}
        <div className="sticky bottom-0 -mx-6 -mb-6 mt-2 flex items-center justify-end gap-2 border-t border-border bg-panel px-6 py-3">
          {busy && <Spinner />}
          {/* THE WAY OUT CHANGES WHEN THE WRITE HAS HAPPENED. Measured on set12's completed import:
              the dialog still offered «إلغاء» and «معاينة» after it had written thirty rows, so the
              only enabled exit said a word that one state earlier meant "do not import" and now read
              as "cancel what I just did", beside a button inviting a re-preview of an import that has
              already run. Executed: the dismiss is «إغلاق» and the preview is not offered. */}
          <Button variant="outline" onClick={close} disabled={busy}>
            {applied ? t('common.close') : t('users.cancel')}
          </Button>
          {!applied && (
            <Button
              variant="outline"
              onClick={() => previewMut.mutate()}
              disabled={!canPreview || busy}
            >
              {previewMut.isPending ? t('catalog.import_previewing') : t('catalog.import_preview')}
            </Button>
          )}
          <Button onClick={() => applyMut.mutate()} disabled={!canApplyNow || busy}>
            {applyMut.isPending ? t('catalog.import_applying') : t('catalog.import_apply')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[var(--radius-sm)] bg-surface p-2">
      <p className="text-xs text-ink-muted">{label}</p>
      <p className="font-semibold text-ink" dir="ltr">
        {value}
      </p>
    </div>
  );
}
