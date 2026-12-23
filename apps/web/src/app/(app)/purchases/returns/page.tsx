'use client';

/**
 * Purchase returns (مرتجعات المشتريات).
 *
 * The flow this screen exists for: a pharmacy hands a crate of expired or damaged
 * stock back to its distributor, and that reduces what it owes. Before this screen
 * the supplier ledger could only grow, so the return left the pharmacy carrying a
 * debt it did not have.
 *
 * Two states, and the difference is the whole point: a DRAFT moves nothing - not the
 * shelf, not the ledger - and POSTING takes the units out of the batch and reduces
 * the payable in one transaction. So the draft is the place to get the document
 * right, and posting is the button that says it is right.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  type Batch,
  cancelPurchaseReturn,
  createPurchaseReturn,
  listBatches,
  listInventoryBranches,
  listPurchaseReturns,
  listSuppliers,
  postPurchaseReturn,
  searchMedications,
  type MedOption,
  type PurchaseReturnSummary,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatDate, formatMoney, todayKey } from '@/lib/format';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { BranchReadFailed } from '@/components/branch-read-failed';
import {
  Badge,
  Button,
  Card,
  CardContent,
  Input,
  Label,
  Modal,
  Select,
  Spinner,
} from '@pharmaos/ui';

const onErr = (e: unknown) => toast.error(formatApiErrorMessage(e));

export default function PurchaseReturnsPage() {
  const canManage = useAuth((s) => s.hasPermission('purchases.create'));
  const qc = useQueryClient();

  const branchesQuery = useQuery({
    queryKey: ['inventory-branches'],
    queryFn: listInventoryBranches,
  });
  const branches = branchesQuery.data ?? [];
  const { branchId, selectBranch } = useSelectedBranch(branches);

  const suppliersQuery = useQuery({ queryKey: ['suppliers'], queryFn: listSuppliers });
  const suppliers = suppliersQuery.data ?? [];

  const returnsQuery = useQuery({
    queryKey: ['purchase-returns', branchId],
    queryFn: () => listPurchaseReturns(branchId),
    enabled: Boolean(branchId),
  });
  const rows = returnsQuery.data?.returns ?? [];

  const [supplierId, setSupplierId] = useState('');
  const [term, setTerm] = useState('');
  const [med, setMed] = useState<MedOption | null>(null);
  const [batchId, setBatchId] = useState('');
  const [quantity, setQuantity] = useState('');
  const [reason, setReason] = useState('');
  const [cancelFor, setCancelFor] = useState<PurchaseReturnSummary | null>(null);
  const [cancelReason, setCancelReason] = useState('');

  const medQuery = useQuery({
    queryKey: ['med-search', term],
    queryFn: () => searchMedications(term),
    enabled: term.trim().length >= 2,
  });

  const batchesQuery = useQuery({
    queryKey: ['batches', branchId, med?.id],
    queryFn: () => listBatches(branchId, { medicationId: med?.id }),
    enabled: Boolean(branchId && med),
  });
  const batches: Batch[] = (batchesQuery.data ?? []).filter((b) => Number(b.quantity) > 0);

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['purchase-returns', branchId] });
    void qc.invalidateQueries({ queryKey: ['batches', branchId, med?.id] });
  };

  const createMutation = useMutation({
    mutationFn: () =>
      createPurchaseReturn({
        branch_id: branchId,
        supplier_id: supplierId,
        return_date: todayKey(),
        reason: reason || null,
        lines: [{ batch_id: batchId, quantity }],
      }),
    onSuccess: () => {
      toast.success(t('purchase_returns.drafted'));
      setBatchId('');
      setQuantity('');
      setReason('');
      refresh();
    },
    onError: onErr,
  });

  const postMutation = useMutation({
    mutationFn: (id: string) => postPurchaseReturn(id),
    onSuccess: () => {
      toast.success(t('purchase_returns.posted'));
      refresh();
    },
    onError: onErr,
  });

  const cancelMutation = useMutation({
    mutationFn: (input: { id: string; reason: string }) =>
      cancelPurchaseReturn(input.id, input.reason),
    onSuccess: () => {
      toast.success(t('purchase_returns.cancelled'));
      setCancelFor(null);
      setCancelReason('');
      refresh();
    },
    onError: onErr,
  });

  const canDraft = supplierId !== '' && batchId !== '' && Number(quantity) > 0;

  if (branchesQuery.isError) {
    // A FAILED READ IS NOT AN EMPTY LIST. Without this the screen rendered as a branch screen
    // with no branch: the branch field empty and the list below it empty, both true of a
    // pharmacy whose branch read did not answer. Only a successful empty read may say that.
    return (
      <BranchReadFailed
        error={branchesQuery.error}
        onRetry={() => void branchesQuery.refetch()}
        title={t('purchase_returns.title')}
      />
    );
  }
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">{t('purchase_returns.title')}</h1>
        <div className="flex items-center gap-2">
          <Label htmlFor="returns-branch" className="text-xs">
            {t('inventory.branch')}
          </Label>
          <Select
            id="returns-branch"
            value={branchId}
            onChange={(e) => selectBranch(e.target.value)}
            aria-label={t('inventory.branch')}
          >
            {branches.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <p className="text-sm text-ink-muted">{t('purchase_returns.intro')}</p>

      {canManage && (
        <Card>
          <CardContent className="space-y-3">
            <h2 className="font-medium text-ink">{t('purchase_returns.new')}</h2>
            <div className="flex flex-wrap items-end gap-3">
              <div className="space-y-1">
                <Label htmlFor="returns-supplier">{t('purchase_returns.supplier')}</Label>
                <Select
                  id="returns-supplier"
                  aria-label={t('purchase_returns.supplier')}
                  value={supplierId}
                  onChange={(e) => setSupplierId(e.target.value)}
                >
                  <option value="">{t('common.not_selected')}</option>
                  {suppliers.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1">
                <Label htmlFor="returns-med">{t('purchase_returns.medication')}</Label>
                <Input
                  id="returns-med"
                  aria-label={t('purchase_returns.medication')}
                  value={med ? (med.trade_name_ar ?? med.trade_name) : term}
                  onChange={(e) => {
                    setMed(null);
                    setBatchId('');
                    setTerm(e.target.value);
                  }}
                />
                {!med && term.trim().length >= 2 && (
                  <div className="space-y-1">
                    {(medQuery.data ?? []).map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        className="block text-sm text-primary-700 underline"
                        onClick={() => {
                          setMed(m);
                          setTerm('');
                          setBatchId('');
                        }}
                      >
                        {m.trade_name_ar ?? m.trade_name}
                      </button>
                    ))}
                    {(medQuery.data ?? []).length === 0 && !medQuery.isLoading && (
                      <p className="text-sm text-ink-muted">
                        {t('purchase_returns.no_medication')}
                      </p>
                    )}
                  </div>
                )}
              </div>
              <div className="space-y-1">
                <Label htmlFor="returns-batch">{t('purchase_returns.batch')}</Label>
                <Select
                  id="returns-batch"
                  aria-label={t('purchase_returns.batch')}
                  value={batchId}
                  onChange={(e) => setBatchId(e.target.value)}
                  disabled={!med}
                >
                  <option value="">{t('common.not_selected')}</option>
                  {batches.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.batch_number} · {b.quantity} · {b.expiry_date}
                    </option>
                  ))}
                </Select>
                {med && batches.length === 0 && !batchesQuery.isLoading && (
                  <p className="text-sm text-ink-muted">{t('purchase_returns.no_batches')}</p>
                )}
              </div>
              <div className="space-y-1">
                <Label htmlFor="returns-qty">{t('purchase_returns.quantity')}</Label>
                <Input
                  id="returns-qty"
                  aria-label={t('purchase_returns.quantity')}
                  value={quantity}
                  onChange={(e) => setQuantity(e.target.value)}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="returns-reason">{t('purchase_returns.reason')}</Label>
                <Input
                  id="returns-reason"
                  aria-label={t('purchase_returns.reason')}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </div>
              <Button
                type="button"
                disabled={!canDraft || createMutation.isPending}
                onClick={() => createMutation.mutate()}
              >
                {t('purchase_returns.create')}
              </Button>
            </div>
            <p className="text-xs text-ink-muted">{t('purchase_returns.draft_hint')}</p>
          </CardContent>
        </Card>
      )}

      {returnsQuery.isLoading ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <p className="text-sm text-ink-muted">{t('purchase_returns.empty')}</p>
      ) : (
        <Card>
          <CardContent>
            <table className="w-full text-sm">
              <thead>
                <tr className="text-start text-xs text-ink-muted">
                  <th className="p-2 text-start">{t('purchase_returns.date')}</th>
                  <th className="p-2 text-start">{t('purchase_returns.supplier')}</th>
                  <th className="p-2 text-start">{t('purchase_returns.status')}</th>
                  <th className="p-2 text-end">{t('purchase_returns.total')}</th>
                  <th className="p-2" />
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} className="border-t border-border">
                    <td className="p-2 tabular-nums">{formatDate(row.return_date)}</td>
                    <td className="p-2">
                      {suppliers.find((s) => s.id === row.supplier_id)?.name ?? row.supplier_id}
                    </td>
                    <td className="p-2">
                      <Badge tone={row.status === 'posted' ? 'success' : 'neutral'}>
                        {row.status === 'posted'
                          ? t('purchase_returns.status_posted')
                          : row.status === 'cancelled'
                            ? t('purchase_returns.status_cancelled')
                            : t('purchase_returns.status_draft')}
                      </Badge>
                    </td>
                    <td className="p-2 text-end tabular-nums">
                      {formatMoney(row.total_amount, row.currency_code)}
                    </td>
                    <td className="p-2 text-end">
                      {canManage && row.status === 'draft' && (
                        <div className="flex justify-end gap-2">
                          <Button
                            type="button"
                            disabled={postMutation.isPending}
                            onClick={() => postMutation.mutate(row.id)}
                          >
                            {t('purchase_returns.post')}
                          </Button>
                          <Button
                            type="button"
                            variant="outline"
                            onClick={() => {
                              setCancelReason('');
                              setCancelFor(row);
                            }}
                          >
                            {t('purchase_returns.cancel')}
                          </Button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}

      <Modal
        open={cancelFor !== null}
        onClose={() => setCancelFor(null)}
        title={t('purchase_returns.cancel')}
      >
        <div className="space-y-3">
          <div className="space-y-1">
            <Label htmlFor="returns-cancel-reason">{t('purchase_returns.cancel_reason')}</Label>
            <Input
              id="returns-cancel-reason"
              aria-label={t('purchase_returns.cancel_reason')}
              value={cancelReason}
              onChange={(e) => setCancelReason(e.target.value)}
              autoFocus
            />
          </div>
          <div className="flex justify-end gap-2 border-t border-border pt-4">
            <Button type="button" variant="outline" onClick={() => setCancelFor(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              type="button"
              variant="danger"
              disabled={cancelReason.trim() === '' || cancelMutation.isPending}
              onClick={() =>
                cancelFor &&
                cancelMutation.mutate({ id: cancelFor.id, reason: cancelReason.trim() })
              }
            >
              {t('purchase_returns.cancel_submit')}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
