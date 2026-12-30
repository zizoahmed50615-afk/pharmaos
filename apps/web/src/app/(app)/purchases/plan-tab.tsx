'use client';

/**
 * The buying plan: what the purchasing engine recommends, why, and what a person decided.
 *
 * WHY THIS IS A TAB OF THE PURCHASES SCREEN AND NOT A SCREEN OF ITS OWN. It is the same subject as
 * the two tabs beside it - what the pharmacy is about to buy - and the owner reaches it where
 * orders and suppliers already are. The tab is addressable (?tab=plan), so a link, a reload and the
 * back button all land on it, the same way the other two do.
 *
 * WHAT EACH LINE OWES THE READER, because a recommendation nobody can judge is a number to be taken
 * on faith: what is on the shelf, what is already on order, what sold in the window the rule looked
 * at, the days of cover or the plain statement that there is no sales history, the reorder point it
 * was measured against, what it suggests and in which pack, and what that is worth.
 *
 * THE MONEY IS BLANKED BY THE SERVER, NOT HIDDEN BY THIS FILE. A caller without reports.financial
 * receives unit_cost: null and value: null, and the screen says so - it never re-derives a figure
 * the API withheld.
 */

import {
  Badge,
  Button,
  Card,
  CardContent,
  DataTable,
  Input,
  Label,
  Modal,
  QueryState,
  type DataTableColumn,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  ApiRequestError,
  decidePlanLine,
  getBuyingPlan,
  getReplenishmentPlan,
  listInventoryBranches,
  recordPlanRun,
  type PlanLine,
  type ReplenishmentRow,
} from '@/lib/api';
import { countedUnit } from '@/lib/arabic-count';
import { planLinesFrom } from '@/lib/plan-lines';
import { formatDate, formatMoney, formatQty } from '@/lib/format';
import { formatApiErrorMessage, getLocale, t } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { useSelectedBranch } from '@/lib/use-selected-branch';

/** The reason the rule gave, in the reader's language. An unknown code is named, never dropped. */
function reasonText(code: string): string {
  switch (code) {
    case 'below_reorder':
      return t('plan.reason_below_reorder');
    case 'expiring':
      return t('plan.reason_expiring');
    case 'out_of_stock_with_demand':
      return t('plan.reason_out_of_stock_with_demand');
    case 'overstock':
      return t('plan.reason_overstock');
    default:
      return `${t('plan.reason_unknown')} (${code})`;
  }
}

function statusText(line: PlanLine): string {
  if (line.decision === null) return t('plan.status_proposed');
  if (line.decision.action === 'reject') return t('plan.status_rejected');
  if (line.decision.action === 'change') return t('plan.status_changed');
  return t('plan.status_accepted');
}

function statusTone(line: PlanLine): 'neutral' | 'success' | 'warning' | 'danger' {
  if (line.decision === null) return 'neutral';
  if (line.decision.action === 'reject') return 'danger';
  if (line.decision.action === 'change') return 'warning';
  return 'success';
}

export function PlanTab() {
  const queryClient = useQueryClient();
  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const { branchId } = useSelectedBranch(branchesQuery.data ?? []);
  const currency =
    (branchesQuery.data ?? []).find((branch) => branch.id === branchId)?.currency_code ?? 'EGP';

  const planQuery = useQuery({
    queryKey: ['buying-plan', branchId],
    queryFn: () => getBuyingPlan(branchId),
    enabled: branchId !== '',
  });

  // The buyer's question - "what should I order now" - answered by the engine, not by the last
  // decision somebody recorded. The recorded run below is what a person decided on a day.
  const liveQuery = useQuery({
    queryKey: ['replenishment-plan', branchId],
    queryFn: () => getReplenishmentPlan(branchId),
    enabled: branchId !== '',
  });

  const [editing, setEditing] = useState<PlanLine | null>(null);
  const [quantity, setQuantity] = useState('');
  const [rejecting, setRejecting] = useState<PlanLine | null>(null);
  const [reason, setReason] = useState('');

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ['buying-plan', branchId] });
  };

  const decide = useMutation({
    mutationFn: (input: {
      line: PlanLine;
      action: 'accept' | 'change' | 'reject';
      accepted_qty?: string | null;
      reason?: string | null;
    }) =>
      decidePlanLine(input.line.id, {
        action: input.action,
        accepted_qty: input.accepted_qty ?? null,
        reason: input.reason ?? null,
      }),
    onSuccess: (_data, input) => {
      toast.success(
        input.action === 'reject'
          ? t('plan.toast_rejected')
          : input.action === 'change'
            ? t('plan.toast_changed')
            : t('plan.toast_accepted'),
      );
      setEditing(null);
      setRejecting(null);
      invalidate();
    },
    onError: (error: unknown) => {
      const code = error instanceof ApiRequestError ? error.code : 'E-SYS-001';
      const localized = formatApiErrorMessage({ code });
      toast.error(localized === `errors.${code}` ? t('purch.generic_error') : localized);
    },
  });

  const plan = planQuery.data;
  const lines = plan?.lines ?? [];

  const columns: DataTableColumn<PlanLine>[] = [
    {
      key: 'item',
      header: t('plan.col_item'),
      width: 'w-1/4',
      cell: (line) => (
        <div className="space-y-1">
          <div className="font-medium text-ink">
            {line.medication_name_ar ?? line.medication_name}
          </div>
          <div className="text-sm text-ink-muted">{line.packaging_name_ar ?? ''}</div>
          {line.supplier_name ? (
            <div className="text-sm text-ink-muted">{line.supplier_name}</div>
          ) : null}
        </div>
      ),
    },
    {
      key: 'reason',
      header: t('plan.col_reason'),
      width: 'w-1/6',
      // A PILL IS ONE LINE HIGH. The reason is a sentence in Arabic and the column is narrow, so the
      // label wraps - and a rounded-full box two lines tall draws an ellipse whose ends cut through the
      // text (frame at 1440, 28 Dec). A chip that wraps is rounded-md and starts at the reading edge.
      cell: (line) => (
        <Badge tone="neutral" className="rounded-md whitespace-normal text-start leading-5">
          {reasonText(line.reason_code)}
        </Badge>
      ),
    },
    {
      key: 'stock',
      header: t('plan.col_stock'),
      align: 'end',
      width: 'w-1/6',
      cell: (line) => (
        <div className="space-y-1 text-sm">
          <div className="numeric">{formatQty(line.on_hand_qty)}</div>
          {Number(line.on_order_qty ?? 0) > 0 ? (
            <div className="text-ink-muted">
              {t('plan.in_transit', { qty: formatQty(line.on_order_qty) })}
            </div>
          ) : null}
          {line.reorder_point !== null ? (
            <div className="text-ink-muted">{formatQty(line.reorder_point)}</div>
          ) : null}
        </div>
      ),
    },
    {
      key: 'demand',
      header: t('plan.col_demand'),
      align: 'end',
      width: 'w-1/6',
      cell: (line) => (
        <div className="space-y-1 text-sm">
          <div className="numeric">{formatQty(line.sold_qty_window)}</div>
          <div className="text-ink-muted">
            {line.days_of_cover === null
              ? t('plan.no_history')
              : t('plan.cover_days', { days: formatQty(line.days_of_cover) })}
          </div>
          {/* The comparison, in the line's own pack: what the rule said, what was bought, what
              the shelf gave up in the window the line named. This is what makes the engine
              checkable rather than trusted. */}
          {/* THE PREVIOUS RUN'S OUTCOME IS ONE FACT, LABELLED, NOT THREE MORE NUMBERS. Unlabelled, its
              «مقترح 45» sat beside the row's own «المقترح 45» and read as a duplicate of a column two
              cells away (frame at 1440, 28 Dec). One muted line with a name in front says what it is. */}
          <div className="text-ink-muted">
            {t('plan.previous_run')}{' '}
            {t('plan.outcome_recommended', { qty: formatQty(line.outcome.recommended_qty) })} ·{' '}
            {t('plan.outcome_purchased', { qty: formatQty(line.outcome.purchased_qty) })} ·{' '}
            {t('plan.outcome_sold', { qty: formatQty(line.outcome.sold_qty) })}
          </div>
        </div>
      ),
    },
    {
      key: 'suggested',
      header: t('plan.col_suggested'),
      align: 'end',
      width: 'w-1/8',
      cell: (line) => (
        <div className="space-y-1 text-sm">
          <div className="numeric font-medium">{formatQty(line.suggested_qty)}</div>
          {line.decision?.accepted_qty ? (
            <div className="text-ink-muted">{formatQty(line.decision.accepted_qty)}</div>
          ) : null}
        </div>
      ),
    },
    {
      key: 'value',
      header: t('plan.col_value'),
      align: 'end',
      width: 'w-1/8',
      cell: (line) =>
        line.value === null ? (
          <span className="text-sm text-ink-muted">{t('plan.value_unknown')}</span>
        ) : (
          <span className="numeric whitespace-nowrap">{formatMoney(line.value, currency)}</span>
        ),
    },
    {
      key: 'status',
      header: t('plan.col_status'),
      width: 'w-1/6',
      cell: (line) => (
        <div className="space-y-1 text-sm">
          <Badge tone={statusTone(line)}>{statusText(line)}</Badge>
          {line.decision?.decided_by_name ? (
            <div className="text-ink-muted">
              {t('plan.decided_by', { name: line.decision.decided_by_name })}
            </div>
          ) : null}
          {line.outcome.state === 'closed' ? (
            <div className="text-ink-muted">
              {t('plan.window_closed', { date: formatDate(line.outcome.window_end) })}
            </div>
          ) : null}
        </div>
      ),
    },
    {
      key: 'actions',
      header: t('plan.col_actions'),
      width: 'w-1/6',
      headerNowrap: true,
      cell: (line) =>
        line.decision !== null ? (
          <span className="text-sm text-ink-muted">{t('plan.decided')}</span>
        ) : (
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              onClick={() => decide.mutate({ line, action: 'accept' })}
              disabled={decide.isPending}
            >
              {t('plan.accept')}
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                setQuantity(line.suggested_qty ?? '');
                setEditing(line);
              }}
            >
              {t('plan.change')}
            </Button>
            {/* REJECT KEEPS THE ROW'S OWN HIERARCHY: accept is the filled primary, change is the
                outline that edits the proposal, and reject is the one action a buyer regrets - so it
                carries the danger ink without a fill. Body-weight text in the same grey as the copy
                around it reads as disabled, which is the worst of both. */}
            <Button
              size="sm"
              variant="ghost"
              className="text-danger-ink hover:bg-danger-soft"
              onClick={() => {
                setReason('');
                setRejecting(line);
              }}
            >
              {t('plan.reject')}
            </Button>
          </div>
        ),
    },
  ];

  const live = liveQuery.data;
  const population = live?.meta?.population ?? 0;
  const needsAction = live?.meta?.total ?? 0;

  // THE BUYER'S NUMBER, per line, in the pack the row names. The engine says why the product is on
  // the page and what the shelf and the window look like; how much to buy is the person's call until
  // the engine has a rule for it, and whatever they set is recorded beside the engine's figures.
  const [quantities, setQuantities] = useState<Record<string, string>>({});
  // Set when a record succeeds, so the history below stops calling itself "the last recorded run" and
  // says what it now is: the plan this person just saved, waiting for a decision.
  const [justRecorded, setJustRecorded] = useState(false);

  const record = useMutation({
    mutationFn: () => {
      return recordPlanRun({
        branch_id: branchId,
        rule_name: live?.meta.rule_name ?? '',
        rule_version: live?.meta.rule_version ?? '',
        as_of: live?.meta.as_of_day ?? null,
        lines: planLinesFrom(live?.rows ?? [], quantities),
      });
    },
    onSuccess: (recorded) => {
      toast.success(t('plan.record_toast', { lines: String(recorded.lines) }));
      setQuantities({});
      setJustRecorded(true);
      invalidate();
      void liveQuery.refetch();
    },
    onError: (error: unknown) => {
      const code = error instanceof ApiRequestError ? error.code : 'E-SYS-001';
      const localized = formatApiErrorMessage({ code });
      toast.error(localized === `errors.${code}` ? t('purch.generic_error') : localized);
    },
  });

  const liveRows = live?.rows ?? [];
  const quantified = planLinesFrom(liveRows, quantities).length;

  const liveColumns: DataTableColumn<ReplenishmentRow>[] = [
    {
      key: 'item',
      header: t('plan.live_col_item'),
      width: 'w-1/4',
      cell: (row) => (
        <div className="space-y-1">
          <div className="font-medium text-ink">{row.trade_name_ar ?? row.trade_name}</div>
          {row.shelf_location ? (
            <div className="text-sm text-ink-muted">{row.shelf_location}</div>
          ) : null}
        </div>
      ),
    },
    {
      key: 'why',
      header: t('plan.live_col_why'),
      width: 'w-1/6',
      cell: (row) => (
        <div className="flex flex-wrap gap-1">
          {/* THE LIVE TABLE'S CHIP TOO. The recorded table got this on the first pass and this one did
              not, so the frame showed one fixed chip and one pill: measured at 1440, the live chip was
              27px high with a border-radius of calc(infinity*1px) - rounded-full - while its text sat
              3px inside it top and bottom. The text was never clipped; the ends of a fully round pill
              at this size are what reads as an ellipse. Same fix, same reason. */}
          {row.reasons.map((code) => (
            <Badge key={code} tone="neutral" className="rounded-md whitespace-normal text-start leading-5">
              {reasonText(code)}
            </Badge>
          ))}
        </div>
      ),
    },
    {
      key: 'stock',
      header: t('plan.live_col_stock'),
      align: 'end',
      width: 'w-1/6',
      cell: (row) => (
        <div className="space-y-1 text-sm">
          <div className="numeric">{formatQty(row.sellable_quantity)}</div>
          {Number(row.on_order_quantity) > 0 ? (
            <div className="text-ink-muted">
              {t('plan.in_transit', { qty: formatQty(row.on_order_quantity) })}
            </div>
          ) : null}
        </div>
      ),
    },
    {
      key: 'demand',
      header: t('plan.live_col_demand'),
      align: 'end',
      width: 'w-1/6',
      cell: (row) => (
        <div className="space-y-1 text-sm">
          <div className="numeric">{formatQty(row.sold_units)}</div>
          <div className="text-ink-muted">
            {row.days_of_cover === null
              ? t('plan.no_history')
              : t('plan.cover_days', { days: formatQty(row.days_of_cover) })}
          </div>
        </div>
      ),
    },
    {
      key: 'pack',
      header: t('plan.live_col_pack'),
      width: 'w-1/6',
      cell: (row) => (
        <div className="space-y-1 text-sm">
          <div>{row.purchase_pack_name ?? t('plan.pack_none')}</div>
          {/* WHERE THE PACK CAME FROM. "3 boxes" is a number the buyer cannot argue with; "3 boxes,
              assumed largest pack" is one they can. */}
          {row.purchase_pack_source === 'assumed_largest' ? (
            <div className="text-ink-muted">{t('plan.pack_assumed')}</div>
          ) : null}
        </div>
      ),
    },
    {
      key: 'qty',
      header: t('plan.live_col_qty'),
      align: 'end',
      width: 'w-1/8',
      cell: (row) =>
        row.purchase_packaging_id === null ? (
          <span className="text-sm text-ink-muted">{t('plan.pack_none')}</span>
        ) : (
          <Input
            aria-label={`${t('plan.live_col_qty')} ${row.trade_name_ar ?? row.trade_name}`}
            inputMode="decimal"
            value={quantities[row.medication_id] ?? ''}
            onChange={(event) =>
              setQuantities((previous) => ({
                ...previous,
                [row.medication_id]: event.target.value,
              }))
            }
          />
        ),
    },
  ];

  return (
    <div className="space-y-4">
      {/* THE LIVE PLAN, AND OUT OF HOW MANY. A count without its population reads as "this many
          products in this pharmacy"; the population is what turns it into "12 of 840". And an empty
          plan says which kind of empty it is: 0 of 0 is an untracked catalogue, 0 of 840 is a good
          morning.

          A STRIP, NOT A PANEL. This card holds a title and one sentence, and it was drawing a hundred
          pixels of empty box around them - at 1440 it read as a panel waiting for figures that do not
          exist. There is no breakdown missing: the breakdown is the table directly beneath, and for a
          one-line plan the table is one line too. So the title and the count sit on one row and the
          card's height follows its content. The count sentence stays - it is the only thing on the card
          that tells a buyer whether to look at the table at all. */}
      <Card>
        <CardContent className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-3">
          <p className="text-sm font-medium text-ink">{t('plan.live_title')}</p>
          {liveQuery.isLoading ? (
            <p className="text-sm text-ink-muted">{t('plan.live_loading')}</p>
          ) : liveQuery.isError ? (
            // A FAILURE THAT IS PAINTED AND NOT ANNOUNCED IS A FAILURE A SCREEN READER NEVER HEARS.
            // role="alert" is the whole fix: the sentence appears on screen, so it must appear in the
            // accessibility tree as a change, not as text that was always there. This was the last of
            // the nineteen the announced-errors gate was built for (todo-01MA8JKWNMYF15FWN9XPG4308W).
            <p role="alert" className="text-sm text-ink-muted">
              {formatApiErrorMessage({
                code:
                  liveQuery.error instanceof ApiRequestError
                    ? liveQuery.error.code
                    : 'E-SYS-001',
              })}
            </p>
          ) : population === 0 ? (
            <p className="text-sm text-ink-muted">{t('plan.live_none_tracked')}</p>
          ) : needsAction === 0 ? (
            <p className="text-sm text-ink-muted">
              {t('plan.live_nothing_needed', { population: String(population) })}
            </p>
          ) : (
            <p className="text-sm text-ink-muted">
              {t('plan.live_count', {
                total: String(needsAction),
                population: String(population),
              })}
            </p>
          )}
        </CardContent>
      </Card>

      {liveQuery.isSuccess && liveRows.length > 0 ? (
        <Card>
        <CardContent className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 py-3">
            <p className="mb-2 text-sm text-ink-muted">{t('plan.record_hint')}</p>
            <DataTable
              columns={liveColumns}
              rows={liveRows}
              rowKey={(row) => row.medication_id}
              caption={t('plan.live_title')}
            />
            <div className="mt-3 flex items-center justify-end gap-3">
              <span className="text-sm text-ink-muted">
                {t('plan.record_count', { count: String(quantified) })}
              </span>
              <Button
                disabled={quantified === 0 || record.isPending}
                onClick={() => record.mutate()}
              >
                {t('plan.record_action')}
              </Button>
            </div>
          </CardContent>
        </Card>
      ) : null}

      <p className="text-sm font-medium text-ink">
        {justRecorded ? t('plan.history_title_after_record') : t('plan.history_title')}
      </p>

      {plan?.run ? (
        <p className="text-sm text-ink-muted">
          {t('plan.rule_line', { rule: plan.run.rule_name, version: plan.run.rule_version })}
          {' — '}
          <span className="numeric">{plan.count}</span> {t('plan.items_label')}
        </p>
      ) : null}

      <Card>
        <CardContent>
          <QueryState
            isLoading={branchesQuery.isLoading || planQuery.isLoading}
            isError={planQuery.isError}
            onRetry={() => void planQuery.refetch()}
            isEmpty={!planQuery.isLoading && !planQuery.isError && lines.length === 0}
            emptyText={t('plan.empty_title')}
            emptyDescription={t('plan.empty_body')}
            errorText={formatApiErrorMessage({
              code: planQuery.error instanceof ApiRequestError ? planQuery.error.code : 'E-SYS-001',
            })}
            retryLabel={t('common.retry')}
          >
            <DataTable
              columns={columns}
              rows={lines}
              rowKey={(line) => line.id}
              caption={t('plan.tab')}
            />
          </QueryState>
        </CardContent>
      </Card>

      <Modal data-dialog-purchases-plan-change
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={t('plan.change_title')}
      >
        <div className="space-y-4">
          <p className="text-sm text-ink-muted">
            {t('plan.change_body', {
              // The unit is part of the count, not a token after it: Arabic agrees the noun with
              // the number, and "5 علبة" is the wrong word for five. countedUnit builds the phrase.
              suggested: countedUnit(
                Number(editing?.suggested_qty ?? 0),
                editing?.packaging_name_ar ?? '',
                getLocale(),
              ),
            })}
          </p>
          <div className="space-y-1">
            <Label htmlFor="plan-qty">{t('plan.qty_label')}</Label>
            <Input
              id="plan-qty"
              inputMode="decimal"
              value={quantity}
              onChange={(event) => setQuantity(event.target.value)}
            />
          </div>
          <div data-dialog-actions="" className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setEditing(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              onClick={() => {
                if (editing === null) return;
                decide.mutate({ line: editing, action: 'change', accepted_qty: quantity });
              }}
              disabled={decide.isPending || quantity.trim() === ''}
            >
              {t('plan.change_confirm')}
            </Button>
          </div>
        </div>
      </Modal>

      <Modal data-dialog-purchases-plan-reject
        open={rejecting !== null}
        onClose={() => setRejecting(null)}
        title={t('plan.reject_title')}
      >
        <div className="space-y-4">
          <p className="text-sm text-ink-muted">{t('plan.reject_body')}</p>
          <div className="space-y-1">
            <Label htmlFor="plan-reason">{t('plan.reason_label')}</Label>
            <Input
              id="plan-reason"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
          </div>
          <div data-dialog-actions="" className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setRejecting(null)}>
              {t('common.cancel')}
            </Button>
            <Button
              onClick={() => {
                if (rejecting === null) return;
                decide.mutate({ line: rejecting, action: 'reject', reason });
              }}
              disabled={decide.isPending || reason.trim() === ''}
            >
              {t('plan.reject_confirm')}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
