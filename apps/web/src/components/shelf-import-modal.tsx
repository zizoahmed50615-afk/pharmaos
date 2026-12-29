'use client';

import { Modal, Button, Label, Select, Field } from '@pharmaos/ui';
import { BranchReadFailedInline } from '@/components/branch-read-failed';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';

import { importShelfLocations, listInventoryBranches, type ShelfImportResult } from '@/lib/api';
import { LINES, counted } from '@/lib/arabic-count';
import { formatBytes } from '@/lib/format';
import { rejectCsv } from '@/lib/shelf-import-csv';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';

/** Mirrors SHELF_IMPORT_MAX_BYTES in apps/api/.../services/inventory_service.py. The server is
 *  the authority; this only saves the user a doomed upload. */
const MAX_BYTES = 2 * 1024 * 1024;

/** The first screenful of each list. A pilot pharmacy shelves thousands, and the rejection list
 *  that follows a bad sheet is not three rows: the screen shows a count, the head of the list,
 *  and a way to take the whole thing away as a file. */
const HEAD = 50;

const download = (name: string, text: string) => {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  // The anchor has to be IN the document for the click to be a user-activation download in
  // every engine; a detached one is a no-op in some, and the failure is silent.
  document.body.appendChild(a);
  a.click();
  a.remove();
  // Revoking in the same tick can cancel a download that has not started yet.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
};

/** The reason codes the route returns today, in words a person can act on. An unknown code is
 *  shown as itself rather than hidden: a new refusal rule must be visible, not swallowed. */
/** Every reason the route emits today (services/inventory_service.py: empty_key, invalid_shelf,
 *  empty_shelf, unknown_medication, duplicate_in_file). An unknown code is shown as itself rather
 *  than hidden: a new refusal rule must be visible, not swallowed. */
const REASON: Record<string, string> = {
  unknown_medication: t('inventory.shelf_reason_unknown'),
  invalid_shelf: t('inventory.shelf_reason_invalid_shelf'),
  empty_key: t('inventory.shelf_reason_empty_key'),
  empty_shelf: t('inventory.shelf_reason_empty_shelf'),
  duplicate_in_file: t('inventory.shelf_reason_duplicate'),
};

const Stat = ({ label, value }: { label: string; value: string }) => (
  <div className="rounded-[var(--radius-sm)] bg-surface-2 p-2 text-center">
    <p className="text-xs text-ink-muted">{label}</p>
    <p className="text-lg font-semibold tabular-nums text-ink">{value}</p>
  </div>
);

/**
 * Shelf import: the physical stocktake sheet, assigned in bulk.
 *
 * Two modes and they must not look alike. The preview runs with dry_run and writes nothing; the
 * execute is a separate, deliberate press that appears only after a preview of the SAME file
 * succeeded, and it reports the SERVER's numbers for its own call. The preview is a promise and
 * the execute is the fact: when they disagree the screen says so instead of showing the promise
 * as if it had happened. The execute button never holds focus on open - a person who presses
 * Enter by reflex must not write a stocktake they never read.
 */
export function ShelfImportModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [branchId, setBranchId] = useState('');
  const [preview, setPreview] = useState<ShelfImportResult | null>(null);
  const [result, setResult] = useState<ShelfImportResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const branchesQuery = useQuery({
    queryKey: ['inv-branches'],
    queryFn: listInventoryBranches,
    enabled: open,
  });
  const branches = branchesQuery.data ?? [];
  const effectiveBranch = branchId || branches[0]?.id || '';

  const previewMut = useMutation({
    mutationFn: () => importShelfLocations(file as File, effectiveBranch, true),
    onSuccess: (data) => {
      setPreview(data);
      setResult(null);
      setError(null);
    },
    onError: (e) => {
      const message = formatApiErrorMessage(e);
      setError(message);
      toast.error(message);
    },
  });

  const applyMut = useMutation({
    mutationFn: () => importShelfLocations(file as File, effectiveBranch, false),
    onSuccess: (data) => {
      setResult(data);
      setError(null);
      // The count and its noun travel together: the four Arabic bands live in arabic-count, and a
      // numeral written next to a noun by hand is how "2 صنف" and "2 أصناف" both reached a screen.
      toast.success(t('inventory.shelf_imported_ok', { count: counted(data.applied, LINES) }));
      qc.invalidateQueries({ queryKey: ['inventory'] });
      qc.invalidateQueries({ queryKey: ['batches'] });
      qc.invalidateQueries({ queryKey: ['batch-report'] });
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
    if (chosen.size > MAX_BYTES) {
      const message = `${t('errors.E-VAL-001')} (${formatBytes(chosen.size)} > ${formatBytes(MAX_BYTES)})`;
      setError(message);
      toast.error(message);
      return;
    }
    // A new file invalidates both the previous preview and the previous result: an execute
    // reported against a sheet that is no longer loaded would be a lie about what was written.
    setFile(chosen);
    setPreview(null);
    setResult(null);
    setError(null);
  };

  const busy = previewMut.isPending || applyMut.isPending;
  const shown = result ?? preview;
  // THE FILE'S OWN ORDER, numerically, whichever mode answered. The two modes used to disagree
  // about the same file - the preview came back in read order and the execute came back sorted
  // as text (10, 100, 101, 102, 11) - so the order is settled here rather than trusted from the
  // response. A person fixing a spreadsheet works down it in order.
  const byRow = <T extends { row: number }>(rows: T[]): T[] =>
    [...rows].sort((a, b) => Number(a.row) - Number(b.row));
  const rejected = byRow(shown?.rejected ?? []);
  const validRows = byRow(shown?.valid ?? []);

  const close = () => {
    if (busy) return;
    setFile(null);
    setPreview(null);
    setResult(null);
    setError(null);
    onClose();
  };

  return (
    // THE DIALOG IS TALLER THAN A PHONE, so the phone decides the shape: the panel is capped at
    // the viewport (minus the overlay's padding), the header is the Modal's own and stays, only
    // the body scrolls, and the action row sits outside the scroll area. Measured before this:
    // at 390 the header was above the top edge and the footer below the bottom one, with no
    // visible route to preview or execute - the independent score's only high finding.
    <Modal
      open={open}
      onClose={close}
      title={t('inventory.shelf_import_title')}
      className="flex max-h-[var(--dialog-max-h)] max-w-2xl flex-col overflow-hidden"
    >
      <div className="flex min-h-0 flex-1 flex-col gap-4">
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pe-1">
          <p className="rounded-[var(--radius-sm)] bg-surface-2 p-2.5 text-xs leading-5 text-ink-muted">
            {t('inventory.shelf_import_hint')}
          </p>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label>{t('inventory.shelf_import_branch')}</Label>
              <Select
                aria-label={t('inventory.shelf_import_branch')}
                value={effectiveBranch}
                onChange={(e) => setBranchId(e.target.value)}
              >
                {branches.length === 0 && (
                  // A FAILED READ IS NOT A LIST THAT IS STILL COMING. The shelf import cannot name
                  // the branch it writes to, so the field says so instead of claiming to load.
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
            <Field label={t('inventory.shelf_import_pick')}>
              {(control) => (
                <div className="flex items-center gap-2">
                  <input
                    ref={fileRef}
                    id={control.id}
                    type="file"
                    accept=".xlsx,.xlsm"
                    className="hidden"
                    onChange={onFile}
                  />
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => fileRef.current?.click()}
                    disabled={busy}
                  >
                    {t('inventory.shelf_import_pick')}
                  </Button>
                  {file && (
                    <span className="truncate text-xs text-ink-muted" title={file.name}>
                      {file.name}
                    </span>
                  )}
                </div>
              )}
            </Field>
          </div>

          {error && (
            <p
              role="alert"
              className="whitespace-pre-line rounded-[var(--radius-sm)] border border-danger-border bg-danger-soft p-2.5 text-sm leading-6 text-danger-ink"
            >
              {error}
            </p>
          )}

          {shown && (
            <div className="space-y-3 rounded-[var(--radius-md)] border border-border p-3 text-sm">
              {preview && !result && (
                <p className="rounded-[var(--radius-sm)] bg-warning-soft p-2 text-xs leading-5 text-warning-ink">
                  {t('inventory.shelf_preview_note')}
                </p>
              )}
              {result && (
                <p className="rounded-[var(--radius-sm)] bg-success-soft p-2 text-xs leading-5 text-success-ink">
                  {/* The preview is a promise, the execute is the fact. Side by side, and when
                    they disagree the screen says so rather than showing the promise. */}
                  {t('inventory.shelf_executed_note', {
                    preview: preview?.valid_count ?? 0,
                    applied: result.applied,
                  })}
                </p>
              )}
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label={t('inventory.shelf_total')} value={String(shown.total)} />
                <Stat
                  label={result ? t('inventory.shelf_written') : t('inventory.shelf_would_write')}
                  value={String(result ? result.applied : shown.valid_count)}
                />
                <Stat label={t('inventory.shelf_rejected_count')} value={String(rejected.length)} />
                <Stat label={t('inventory.shelf_branch_rows')} value={String(validRows.length)} />
              </div>

              {validRows.length > 0 && (
                <div>
                  {/* The heading carries the same tense as the stat labels: after a successful
                    execute these rows are applied, not about to be. «ستُطبق» was left behind when
                    سيُكتب became كُتب, which is a rule applied where it was noticed. */}
                  <p className="mb-1 font-medium text-ink">
                    {result ? t('inventory.shelf_applied_rows') : t('inventory.shelf_valid_rows')}
                  </p>
                  <div className="max-h-40 overflow-y-auto rounded-[var(--radius-sm)] border border-border">
                    <table className="w-full text-xs">
                      <tbody>
                        {validRows.slice(0, HEAD).map((r) => (
                          <tr key={r.row} className="border-b border-border/60 last:border-0">
                            <td className="p-1.5 tabular-nums text-ink-muted">{r.row}</td>
                            <td className="p-1.5 text-ink">{r.trade_name_ar ?? r.trade_name}</td>
                            <td className="p-1.5 font-mono text-ink" dir="ltr">
                              {r.shelf}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {validRows.length > HEAD && (
                    <p className="mt-1 text-xs text-ink-muted">
                      {t('inventory.shelf_showing_of', { shown: HEAD, total: validRows.length })}
                    </p>
                  )}
                </div>
              )}

              {rejected.length > 0 && (
                <div>
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <p className="font-medium text-danger-ink">
                      {t('inventory.shelf_rejected_rows')} ({rejected.length})
                    </p>
                    {/* A list that only works at three rows fails the first real pharmacy: the
                      whole reject set leaves as a file the owner can fix and re-import. */}
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => download('shelf-import-rejected.csv', rejectCsv(rejected))}
                    >
                      {t('inventory.shelf_download_rejects')}
                    </Button>
                  </div>
                  <div className="max-h-40 overflow-y-auto rounded-[var(--radius-sm)] border border-border">
                    <table className="w-full text-xs">
                      <tbody>
                        {rejected.slice(0, HEAD).map((r) => (
                          <tr key={r.row} className="border-b border-border/60 last:border-0">
                            <td className="p-1.5 tabular-nums text-ink-muted">{r.row}</td>
                            <td className="p-1.5 text-ink">{r.key ?? '—'}</td>
                            <td className="p-1.5 text-ink-muted">{REASON[r.reason] ?? r.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {rejected.length > HEAD && (
                    <p className="mt-1 text-xs text-ink-muted">
                      {t('inventory.shelf_showing_of', { shown: HEAD, total: rejected.length })}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
          {result ? (
            <>
              {/* THE JOB OF THIS DIALOG IS NOW TO CLOSE. A blue «تنفيذ الاستيراد» that survives a
                  successful execute is a button offering to do the thing it already did, and
                  nothing on screen says whether a second press is safe or a duplicate. A new
                  file is a deliberate act, not a second press on the old one. */}
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setFile(null);
                  setPreview(null);
                  setResult(null);
                  setError(null);
                }}
              >
                {t('inventory.shelf_import_another')}
              </Button>
              <Button type="button" onClick={close}>
                {t('common.close')}
              </Button>
            </>
          ) : (
            <>
              <Button type="button" variant="ghost" onClick={close} disabled={busy}>
                {t('common.cancel')}
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => previewMut.mutate()}
                disabled={!file || !effectiveBranch || busy}
              >
                {t('inventory.shelf_preview')}
              </Button>
              {/* Present only once a preview of THIS file succeeded, and never focused on open:
                  the writing button is reached deliberately, not by pressing Enter. */}
              {preview && (
                <Button
                  type="button"
                  onClick={() => applyMut.mutate()}
                  disabled={busy || preview.valid_count === 0}
                >
                  {t('inventory.shelf_execute', { count: preview.valid_count })}
                </Button>
              )}
            </>
          )}
        </div>
      </div>
    </Modal>
  );
}
