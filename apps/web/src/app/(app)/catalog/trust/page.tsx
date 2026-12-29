'use client';

/**
 * Catalog trust (ثقة الكاتلوج) — the two screens that let a pharmacist trust what
 * is in his catalog, without reading a single code or identifier:
 *
 *   1. مراجعة الصفوف المحجوزة — the rows the import held back, WHY each one was
 *      held, and one decision per row: add it (with the missing detail typed in),
 *      say it is a product already in the catalog, or set it aside with a reason.
 *   2. تغطية الكاتلوج — what the catalog holds, what it is missing, and how much of
 *      it can actually be sold at the counter today.
 *
 * Design rules this screen follows (owner's bar: the people using it may have
 * little computer experience):
 *   - Arabic first, plain words, no codes, no IDs, no table of technical columns.
 *   - One action per step: the button that adds the row also saves the typed
 *     detail, so there is never a separate "save" to remember.
 *   - A reason is always shown in words. A raw code that has no sentence falls back
 *     to a general sentence rather than leaking the code onto the screen.
 *   - Errors say what to do next, not what failed.
 */

import { Badge, Button, Card, CardContent, Input, Label, QueryState, Tabs } from '@pharmaos/ui';
import { BranchReadFailedInline } from '@/components/branch-read-failed';
import { formatAmount, formatDate, formatMoney } from '@/lib/format';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import { apiFetch, listInventoryBranches } from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { formatApiErrorMessage, t } from '@/lib/i18n';
import { useSelectedBranch } from '@/lib/use-selected-branch';
import { toast } from '@/lib/toast-store';

interface HeldRow {
  id: string;
  source_row: number;
  batch_code: string | null;
  source_ref: string | null;
  status: string;
  reason_code: string;
  internal_code: string | null;
  trade_name_en: string | null;
  trade_name_ar: string | null;
  manufacturer: string | null;
  scientific_name: string | null;
  existing_medication_id: string | null;
  existing_product: string | null;
  decision: string | null;
  decided_by_name: string | null;
  decided_at: string | null;
  decision_note: string | null;
}

interface HeldList {
  items: HeldRow[];
  total: number;
  // Sentences about the IMPORT rather than about one row - a file that carries no
  // barcodes at all is a fact about the file, and a reviewer who cannot see it sees
  // rows that all look individually acceptable.
  batch_notes?: { batch_code: string; note: string }[];
  counts: {
    held: number;
    accepted: number;
    rejected: number;
    by_reason: { reason_code: string; rows: number }[];
  };
}

interface CoverageItem {
  medication_id: string;
  trade_name: string;
  trade_name_ar: string | null;
  sellable_levels: number;
  identity_present: boolean;
  ingredient_present: boolean;
  barcode_present: boolean;
  price_present: boolean;
  packaging_present: boolean;
  saleable: boolean;
  missing: string[];
  missing_axes: string[];
  identity_verified: boolean;
  barcode_verified: boolean;
  price_verified: boolean;
}

interface ProvenanceEntry {
  /** The coverage gap code this field feeds, resolved by the API. */
  missing_code: string | null;
  state: string;
  source_kind: string;
  source_ref: string | null;
  source_url: string | null;
  recorded_at: string | null;
}

/** One product, with where each recorded value came from. */
interface CoverageFieldValue {
  /** The gap code this value answers, so a value and a gap cannot drift apart. */
  code: string;
  value: string;
  /** The record the value was read from. `product_record` is the product the list draws. */
  source: string;
}

interface CoverageItemDetail extends CoverageItem {
  provenance: Record<string, ProvenanceEntry>;
  values: CoverageFieldValue[];
}

interface CoverageSummary {
  products: number;
  saleable: number;
  not_saleable: number;
  saleable_pct: number;
  axes: Record<string, { present: number; missing: number; present_pct: number }>;
  gaps: { code: string; axis: string; products: number; pct: number }[];
}

/**
 * Codes -> the sentence a pharmacist reads.
 *
 * Every lookup below is a literal t('…') in a switch rather than a map to a key:
 * the i18n gate can only verify keys it can see, and a dynamic key would either
 * fail the gate or ship an untranslated sentence. A code with no sentence falls
 * back to a general one, so a raw identifier can never reach the screen.
 */
function reasonText(code: string): string {
  switch (code) {
    case 'no_licence_holder':
      return t('trust.reason.no_licence_holder');
    case 'no_price':
      return t('trust.reason.no_price');
    case 'barcode_refused':
      return t('trust.reason.barcode_refused');
    case 'no_arabic_name':
      return t('trust.reason.no_arabic_name');
    case 'licence_holder_unregistered':
      return t('trust.reason.licence_holder_unregistered');
    case 'source_error':
      return t('trust.reason.source_error');
    case 'manual':
      return t('trust.reason.manual');
    default:
      return t('trust.reason.other');
  }
}

/** Fields whose value the product NAME carries, so a gap in them is a missing column rather than
 *  a fact nobody can read. Every row in the list prints its strength and its form inside the name -
 *  «أموكسيل 250 مجم 20 كبسولة» - so a chip saying «التركيز: 47» on that screen would be the same
 *  contradiction this screen was just fixed for, one size smaller: true about the schema, false
 *  about what the screen shows. */
const NAME_CARRIED_FIELDS = new Set(['identity.strength', 'identity.dosage_form']);

function gapText(code: string): string {
  switch (code) {
    case 'identity.trade_name_en':
      return t('trust.gap.name_en');
    case 'identity.trade_name_ar':
      return t('trust.gap.name_ar');
    case 'identity.scientific_name':
      return t('trust.gap.scientific_name');
    case 'identity.manufacturer':
      return t('trust.gap.manufacturer');
    case 'identity.classification':
      return t('trust.gap.classification');
    case 'identity.dosage_form':
      return t('trust.gap.dosage_form');
    case 'identity.strength':
      return t('trust.gap.strength');
    case 'identity.country_code':
      return t('trust.gap.country');
    case 'ingredient':
      return t('trust.gap.ingredient');
    case 'barcode':
      return t('trust.gap.barcode');
    case 'price':
      return t('trust.gap.price');
    case 'packaging':
      return t('trust.gap.packaging');
    default:
      return t('trust.gap.other');
  }
}

function axisText(axis: string): string {
  switch (axis) {
    case 'identity':
      return t('trust.axis.identity');
    case 'ingredient':
      return t('trust.axis.ingredient');
    case 'barcode':
      return t('trust.axis.barcode');
    case 'price':
      return t('trust.axis.price');
    case 'packaging':
      return t('trust.axis.packaging');
    default:
      return t('trust.gap.other');
  }
}

/** The refusals this screen can meet, each with what to do about it.
 *
 * formatApiErrorMessage prefers the server's own sentence, which is English; on an
 * Arabic-first screen that is the wrong text, so a known refusal is translated from
 * its code first and anything unknown falls back to the shared formatter. */
function trustError(error: unknown): string {
  switch ((error as { code?: string } | null)?.code) {
    case 'E-CAT-011':
      return t('trust.err.decided');
    case 'E-CAT-012':
      return t('trust.err.still_held');
    case 'E-CAT-013':
      return t('trust.err.already_in_catalog');
    case 'E-CAT-014':
      return t('trust.err.no_match');
    case 'E-VAL-001':
      return t('trust.err.check_fields');
    default:
      return formatApiErrorMessage(error);
  }
}

const displayName = (row: { trade_name: string; trade_name_ar: string | null }) =>
  row.trade_name_ar?.trim() ? row.trade_name_ar : row.trade_name;

function DecisionCard({
  row,
  canDecide,
  onDone,
}: {
  row: HeldRow;
  canDecide: boolean;
  onDone: () => void;
}) {
  const [manufacturer, setManufacturer] = useState(row.manufacturer ?? '');
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState('');

  const decide = useMutation({
    mutationFn: (body: { decision: string; corrections?: Record<string, string>; note?: string }) =>
      apiFetch(`/api/v1/catalog/quarantine/${row.id}/decision`, {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      toast.success(t('trust.review.done'));
      onDone();
    },
    onError: (error: unknown) => {
      // The refusal that matters most: this row is a product already on the shelf.
      // The card below already says so in words, so the message just points there.
      toast.error(trustError(error));
    },
  });

  const title = row.trade_name_ar?.trim() || row.trade_name_en || t('trust.review.unnamed');

  return (
    <Card>
      <CardContent className="space-y-3 pt-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-base font-semibold">{title}</span>
          <Badge tone="warning">{reasonText(row.reason_code)}</Badge>
        </div>

        {row.trade_name_en && row.trade_name_ar ? (
          <p className="text-sm text-ink-muted">{row.trade_name_en}</p>
        ) : null}

        {/* Where this row came from. A held row is not in the catalog yet, so it has
            no field provenance to show - the honest answer to "where did this come
            from" is the file and the line it was read from. */}
        <p className="text-xs text-ink-muted">
          {row.source_ref
            ? t('trust.review.origin', { source: row.source_ref, row: row.source_row })
            : t('trust.review.origin_unknown', { row: row.source_row })}
        </p>

        {row.existing_product ? (
          <p className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink">
            {t('trust.review.already_in_catalog', { name: row.existing_product })}
          </p>
        ) : null}

        {/* THE PARAGRAPH MUST MATCH THE BADGE. Every held row used to explain «اسم الشركة
            المصنعة غير مكتوب» whatever its reason, so a row held for a missing price told
            the pharmacist to type a manufacturer. A reason this screen cannot complete -
            a price, a barcode - is fixed in the file and re-imported, and says so. */}
        {!row.existing_product && row.reason_code !== 'no_licence_holder' ? (
          <p className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink">
            {t('trust.review.fix_the_file')}
          </p>
        ) : null}

        {!row.existing_product && row.reason_code === 'no_licence_holder' ? (
          <div className="space-y-1.5">
            <Label htmlFor={`maker-${row.id}`}>{t('trust.review.manufacturer_label')}</Label>
            <Input
              aria-label={t('trust.review.manufacturer_label')}
              id={`maker-${row.id}`}
              value={manufacturer}
              onChange={(event) => setManufacturer(event.target.value)}
              placeholder={t('trust.review.manufacturer_hint')}
              disabled={!canDecide || decide.isPending}
            />
            <p className="text-xs text-ink-muted">{t('trust.review.manufacturer_why')}</p>
          </div>
        ) : null}

        {rejecting ? (
          <div className="space-y-1.5">
            <Label htmlFor={`reason-${row.id}`}>{t('trust.review.reject_label')}</Label>
            <Input
              aria-label={t('trust.review.reject_label')}
              id={`reason-${row.id}`}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder={t('trust.review.reject_hint')}
              disabled={!canDecide || decide.isPending}
            />
          </div>
        ) : null}

        <div className="flex flex-wrap gap-2">
          {!rejecting && !row.existing_product && row.reason_code === 'no_licence_holder' ? (
            <Button
              type="button"
              disabled={!canDecide || decide.isPending || manufacturer.trim().length === 0}
              onClick={() =>
                decide.mutate({
                  decision: 'correct',
                  corrections: { manufacturer: manufacturer.trim() },
                })
              }
            >
              {t('trust.review.add_to_catalog')}
            </Button>
          ) : null}

          {!rejecting && row.existing_product ? (
            <Button
              type="button"
              disabled={!canDecide || decide.isPending}
              onClick={() => decide.mutate({ decision: 'same_product' })}
            >
              {t('trust.review.same_product')}
            </Button>
          ) : null}

          {!rejecting ? (
            <Button
              type="button"
              variant="outline"
              disabled={!canDecide || decide.isPending}
              onClick={() => setRejecting(true)}
            >
              {t('trust.review.reject')}
            </Button>
          ) : (
            <>
              <Button
                type="button"
                variant="danger"
                disabled={!canDecide || decide.isPending || reason.trim().length === 0}
                onClick={() => decide.mutate({ decision: 'reject', note: reason.trim() })}
              >
                {t('trust.review.reject_confirm')}
              </Button>
              <Button
                type="button"
                variant="ghost"
                disabled={decide.isPending}
                onClick={() => {
                  setRejecting(false);
                  setReason('');
                }}
              >
                {t('trust.cancel')}
              </Button>
            </>
          )}
        </div>

        {!canDecide ? (
          <p className="text-xs text-ink-muted">{t('trust.review.needs_owner')}</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function ReviewTab({ canDecide }: { canDecide: boolean }) {
  const qc = useQueryClient();
  const held = useQuery({
    queryKey: ['catalog-quarantine', 'quarantined'],
    queryFn: () => apiFetch<HeldList>('/api/v1/catalog/quarantine?status=quarantined&limit=50'),
  });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['catalog-quarantine'] });
    void qc.invalidateQueries({ queryKey: ['catalog-coverage'] });
  };

  const rows = held.data?.items ?? [];
  const heldCount = held.data?.counts.held ?? 0;

  return (
    <div className="space-y-4">
      {/* ONE ABSENCE, ONE STATEMENT. The headline card used to say "no row is held right now" and
          the empty state under it said the queue was empty - the same fact twice, in two boxes with
          different borders. The good news is the answer to the question this tab asks, so it is the
          state; the mechanic rides under it as the muted second line, for the reader who has never
          seen the tab, and the headline card is only drawn when there are rows to head. */}
      {heldCount > 0 && (
        <Card>
          <CardContent className="space-y-1 pt-4">
            <p className="text-lg font-semibold">
              {t('trust.review.headline', { count: heldCount })}
            </p>
            <p className="text-sm text-ink-muted">{t('trust.review.intro')}</p>
          </CardContent>
        </Card>
      )}

      <QueryState
        isLoading={held.isLoading}
        isError={held.isError}
        onRetry={() => void held.refetch()}
        isEmpty={rows.length === 0}
        emptyText={t('trust.review.empty')}
        emptyDescription={t('trust.review.intro')}
        errorText={t('trust.held.load_error')}
        retryLabel={t('common.retry')}
      >
        <div className="space-y-3">
          {/* WHAT THE FILE ITSELF GOT WRONG, ABOVE THE ROWS. A barcode gap belongs to the
              import, not to one product, so it is one sentence here instead of a held row
              per item. Without it the reviewer sees rows that each look acceptable and
              concludes the file was fine. */}
          {(held.data?.batch_notes ?? []).map((b) => (
            <p
              key={b.batch_code}
              className="rounded-md bg-warning-soft p-3 text-sm text-warning-ink"
            >
              {t('trust.review.batch_note', { file: b.batch_code, note: b.note })}
            </p>
          ))}
          {rows.map((row) => (
            <DecisionCard key={row.id} row={row} canDecide={canDecide} onDone={refresh} />
          ))}
        </div>
      </QueryState>
    </div>
  );
}

const PROVENANCE_STATES = ['verified', 'own', 'partial', 'conflict', 'placeholder'] as const;

/** Field name -> its sentence, written as literal keys so the i18n gate can check
 *  every one of them. Anything unrecognised gets a general sentence, never the raw
 *  identifier: this screen does not leak codes at people. */

/** Which coverage gap code a provenance field feeds.
 *
 *  The coverage view decides whether a VALUE is there; provenance explains where it
 *  came from. The API resolves the code for each field (one definition, next to the
 *  codes it names), so this screen keeps no table of its own and cannot drift from
 *  it. When the two disagree - the view says a field is missing while a provenance
 *  row exists - the view wins on presence and the row is shown as "the source had no
 *  value", because a row may not say a field is missing and present at the same time.
 */
function provenanceStateText(state: string): string {
  return PROVENANCE_STATES.includes(state as (typeof PROVENANCE_STATES)[number])
    ? t(`trust.prov.state.${state}`)
    : t('trust.prov.state.unknown');
}

function provenanceStateTone(state: string): 'success' | 'warning' | 'danger' | 'neutral' {
  if (state === 'verified' || state === 'own') return 'success';
  if (state === 'conflict') return 'danger';
  if (state === 'partial') return 'warning';
  return 'neutral';
}

function provenanceDate(iso: string | null): string {
  if (!iso) return '—';
  // A date a person reads, not a date the API stores. ISO on screen is the one format nobody in
  // this market parses at a glance, and "2026-12-18" is a database value wearing a label.
  return formatDate(iso);
}

/** One product row, with a panel that answers "where did this come from?".
 *  The detail is fetched only when opened: fifty products should not cost fifty
 *  provenance queries to look at a list. */
/** Every field the coverage view reports on, in the order a pharmacist reads them.
 *  One list, so the panel cannot show a field the count does not know about. */
const COVERAGE_FIELD_ORDER = [
  'identity.trade_name_en',
  'identity.trade_name_ar',
  'identity.scientific_name',
  'identity.manufacturer',
  'identity.classification',
  'identity.dosage_form',
  'identity.strength',
  'identity.country_code',
  'ingredient',
  'barcode',
  'price',
  'packaging',
] as const;

/** One product row, with a panel that answers "where did this come from?".
 *  The detail is fetched only when opened: fifty products should not cost fifty
 *  provenance queries to look at a list. */
function CoverageRow({ item, currency }: { item: CoverageItem; currency: string }) {
  const [open, setOpen] = useState(false);
  const detail = useQuery({
    queryKey: ['catalog-coverage', 'item', item.medication_id],
    queryFn: () =>
      apiFetch<CoverageItemDetail>(`/api/v1/catalog/coverage/items/${item.medication_id}`),
    enabled: open,
  });
  const missingShown = item.missing.filter((code) => !NAME_CARRIED_FIELDS.has(code));
  const entries = Object.entries(detail.data?.provenance ?? {});
  const valueOf = new Map((detail.data?.values ?? []).map((v) => [v.code, v]));
  // A provenance row is looked up by the gap code it feeds, so a value and the gap list can
  // only ever agree: the API resolves the code, the screen keeps no table of its own.
  const entryFor = (code: string) => entries.find(([, entry]) => entry.missing_code === code)?.[1];

  return (
    <div className="space-y-1 border-b border-border py-2 last:border-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{displayName(item)}</span>
        {item.saleable ? (
          <Badge tone="success">{t('trust.coverage.can_sell')}</Badge>
        ) : (
          <Badge tone="danger">{t('trust.coverage.cannot_sell')}</Badge>
        )}
        {item.saleable && !item.price_verified ? (
          <Badge tone="warning">{t('trust.coverage.unconfirmed')}</Badge>
        ) : null}
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(!open)}>
          {open ? t('trust.prov.hide') : t('trust.prov.toggle')}
        </Button>
      </div>
      <p className="text-sm text-ink-muted">
        {/* The row's sentence and the chip's label answer the same question, so a field whose gap is
            "no separate column" is not repeated here as a missing fact. Leaving it in made the row
            say «ينقصه: الشكل الدوائي، التركيز» two lines under a chip that had just explained those
            are carried by the name. */}
        {missingShown.length === 0
          ? t('trust.coverage.nothing_missing')
          : t('trust.coverage.missing_list', { list: missingShown.map(gapText).join('، ') })}
      </p>
      {open ? (
        <div className="space-y-1 rounded-md bg-surface p-3 text-sm">
          <QueryState
            isLoading={detail.isLoading}
            isError={detail.isError}
            onRetry={() => void detail.refetch()}
            isEmpty={!detail.data}
            emptyText={t('trust.prov.none')}
            errorText={t('trust.prov.load_error')}
            retryLabel={t('common.retry')}
          >
            <ul className="space-y-1">
              {COVERAGE_FIELD_ORDER.map((code) => {
                const value = valueOf.get(code);
                const entry = entryFor(code);
                // THE ROW SAYS WHAT THE LIST SAYS. When the field holds a value, the value is
                // printed here with the record it came from; the word for "nobody recorded it"
                // is used only when there is no value at all, which is the same test the count
                // uses. Two sentences about one product is how a trust screen loses trust.
                if (value) {
                  return (
                    <li key={code} className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{gapText(code)}</span>
                      <span className="break-all">
                        {code === 'price' ? (
                          // THE UNIT IS PART OF THE FIGURE. With the branch list unread the currency
                          // is unknown, and an amount printed without one is a number a reader will
                          // price in the wrong currency; the marker says which fact is missing.
                          currency ? (
                            formatMoney(Number(value.value), currency)
                          ) : (
                            <>
                              {formatAmount(Number(value.value))}
                              <span className="ms-1 text-xs text-ink-muted">
                                {t('trust.coverage.price_no_currency')}
                              </span>
                            </>
                          )
                        ) : (
                          value.value
                        )}
                      </span>
                      {entry ? (
                        <Badge tone={provenanceStateTone(entry.state)}>
                          {provenanceStateText(entry.state)}
                        </Badge>
                      ) : null}
                      {/* THE ROW'S OWN MARKER, CARRIED DOWN. The row above the panel badges this
                          product «السعر غير مؤكد» and the panel's price line said nothing about it -
                          a value with a source is not the same as a value that has been confirmed,
                          and the panel had no word for the difference. */}
                      {code === 'price' && !item.price_verified ? (
                        <Badge tone="warning">{t('trust.coverage.unconfirmed')}</Badge>
                      ) : null}
                      <span className="text-ink-muted">
                        {t('trust.prov.source', {
                          source: entry?.source_ref ?? t('trust.prov.from_product'),
                        })}
                      </span>
                      {entry ? (
                        <span className="text-ink-muted">
                          {t('trust.prov.recorded', { date: provenanceDate(entry.recorded_at) })}
                        </span>
                      ) : null}
                    </li>
                  );
                }
                return (
                  <li key={code} className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{gapText(code)}</span>
                    {entry ? (
                      <>
                        <Badge tone="neutral">{t('trust.prov.source_had_none')}</Badge>
                        <span className="text-ink-muted">
                          {t('trust.prov.source', {
                            source: entry.source_ref ?? entry.source_kind,
                          })}
                        </span>
                      </>
                    ) : NAME_CARRIED_FIELDS.has(code) ? (
                      <Badge tone="neutral">{t('trust.prov.no_field_badge')}</Badge>
                    ) : (
                      <Badge tone="neutral">{t('trust.prov.state.unknown')}</Badge>
                    )}
                    <span className="text-ink-muted">
                      {NAME_CARRIED_FIELDS.has(code)
                        ? t('trust.prov.carried_by_name')
                        : t('trust.prov.never_recorded')}
                    </span>
                  </li>
                );
              })}
            </ul>
          </QueryState>
          <p className="mt-2 border-t border-border pt-2 text-xs text-ink-muted">
            {t('trust.prov.unknown_hint')}
          </p>
        </div>
      ) : null}
    </div>
  );
}

function CoverageTab() {
  const [onlyMissing, setOnlyMissing] = useState<string | null>(null);
  // The price on this screen carries the same currency the list prints, from the same place:
  // the branch's own currency code, not a literal. A price without its unit is a number.
  const branchesQuery = useQuery({ queryKey: ['inv-branches'], queryFn: listInventoryBranches });
  const branches = branchesQuery.data ?? [];
  const { branchId } = useSelectedBranch(branches);
  const currency =
    branches.find((branch) => branch.id === branchId)?.currency_code ??
    branches[0]?.currency_code ??
    '';
  const summary = useQuery({
    queryKey: ['catalog-coverage', 'summary'],
    queryFn: () => apiFetch<CoverageSummary>('/api/v1/catalog/coverage'),
  });
  const items = useQuery({
    queryKey: ['catalog-coverage', 'items', onlyMissing],
    queryFn: () =>
      apiFetch<{ items: CoverageItem[]; total: number }>(
        `/api/v1/catalog/coverage/items?limit=50${onlyMissing ? `&missing=${encodeURIComponent(onlyMissing)}` : ''}`,
      ),
  });

  const data = summary.data;
  const list = items.data?.items ?? [];
  // THE HEADING STATES THE TOTAL THE CHIP PROMISED. The chip said «الباركود: 17» and the card it
  // opened was titled «أصناف ينقصها: الباركود» over seventeen rows with no total anywhere - a count
  // that opens a list and then stops counting. The number comes from the same summary the chip read.
  const chipCount = (code: string | null) =>
    code ? (data?.gaps.find((gap) => gap.code === code)?.products ?? null) : null;
  // ONE FAILURE, ONE SENTENCE. The summary and the list are the same read, so when it fails both
  // queries fail and this tab used to print the same sentence twice with two retry buttons, one
  // under the other. The top error owns the failure and its retry refetches both; the list's own
  // error is only its own when the summary came back.
  const retryCoverage = () => {
    void summary.refetch();
    void items.refetch();
  };

  return (
    <div className="space-y-4">
      {/* A PRICE WITHOUT ITS UNIT IS A NUMBER. The currency on this tab comes from the branch list,
          so a failed read printed every price bare - and nothing said why the unit had gone. */}
      {branchesQuery.isError && (
        <BranchReadFailedInline
          error={branchesQuery.error}
          onRetry={() => void branchesQuery.refetch()}
        />
      )}
      <QueryState
        isLoading={summary.isLoading}
        isError={summary.isError}
        onRetry={retryCoverage}
        isEmpty={!data}
        emptyText={t('trust.coverage.empty')}
        errorText={t('trust.coverage.load_error')}
        retryLabel={t('common.retry')}
      >
        {data ? (
          <div className="space-y-4">
            <Card>
              <CardContent className="grid gap-4 pt-4 sm:grid-cols-3">
                <div>
                  <p className="text-sm text-ink-muted">{t('trust.coverage.products')}</p>
                  <p className="text-2xl font-bold">{data.products}</p>
                </div>
                <div>
                  <p className="text-sm text-ink-muted">{t('trust.coverage.saleable')}</p>
                  <p className="text-2xl font-bold text-success">{data.saleable}</p>
                </div>
                <div>
                  <p className="text-sm text-ink-muted">{t('trust.coverage.not_saleable')}</p>
                  <p className="text-2xl font-bold text-danger">{data.not_saleable}</p>
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="space-y-2 pt-4">
                <p className="font-semibold">
                  {/* THE DENOMINATOR IS GONE. The five rows are axes and the eight chips are gap fields,
                      and the two sets overlap in three: بيانات الصنف and المادة الفعّالة are axes with no
                      chip, and بلد المنشأ, الشكل الدوائي, التركيز, التصنيف and الاسم بالعربية are chips with
                      no axis. «5 من 8» implied a subset that does not exist. */}
                  {t('trust.coverage.axes_title_count', {
                    axes: String(Object.keys(data.axes).length),
                  })}
                </p>
                {Object.entries(data.axes).map(([axis, value]) => (
                  <div
                    key={axis}
                    className="flex items-center justify-between gap-3 border-b border-border py-1.5 text-sm last:border-0"
                  >
                    <span>{axisText(axis)}</span>
                    <span className={value.missing > 0 ? 'text-danger' : 'text-success'}>
                      {value.missing > 0
                        ? t('trust.coverage.axis_missing', {
                            present: value.present,
                            missing: value.missing,
                          })
                        : t('trust.coverage.axis_all', { present: value.present })}
                    </span>
                  </div>
                ))}
              </CardContent>
            </Card>

            <Card>
              <CardContent className="space-y-2 pt-4">
                <p className="font-semibold">{t('trust.coverage.gaps_title')}</p>
                <p className="text-xs text-ink-muted">{t('trust.coverage.gaps_hint')}</p>
                <div className="flex flex-wrap gap-2">
                  {data.gaps.map((gap) =>
                    // A CHIP THAT FILTERS TO EVERYTHING IS NOT A FILTER. For the two fields the product
                    // name carries, every product is affected, so pressing one produced a heading that
                    // said «أصناف ينقصها: الشكل الدوائي (47 من 47)» - telling a pharmacist forty-seven
                    // items lack a form when every one of them prints it in its name. They state their
                    // number and do not open a list.
                    NAME_CARRIED_FIELDS.has(gap.code) ? (
                      // THREE PROPERTIES CARRY THIS DISTINCTION AND THEY MUST MOVE TOGETHER: the border is
                      // the muted `--border` against the chips' `--primary`, the fill is `--surface` against
                      // the page, and there is no shadow. Darken the border for an unrelated reason and the
                      // label becomes indistinguishable from the six buttons beside it, silently. It is a
                      // span, not a button, so it cannot be focused, pressed or announced as a control.
                      <span
                        key={gap.code}
                        className="inline-flex h-9 items-center rounded-[var(--radius-sm)] border border-border bg-surface px-3 text-xs text-ink-muted"
                      >
                        {t('trust.coverage.gap_no_field', {
                          what: gapText(gap.code),
                          count: gap.products,
                        })}
                      </span>
                    ) : (
                      <Button
                        key={gap.code}
                        type="button"
                        variant={onlyMissing === gap.code ? 'primary' : 'outline'}
                        size="sm"
                        onClick={() => setOnlyMissing(onlyMissing === gap.code ? null : gap.code)}
                      >
                        {t('trust.coverage.gap_chip', {
                          what: gapText(gap.code),
                          count: gap.products,
                        })}
                      </Button>
                    ),
                  )}
                </div>
              </CardContent>
            </Card>
          </div>
        ) : null}
      </QueryState>

      {summary.isError ? null : (
        <QueryState
          isLoading={items.isLoading && !summary.isError}
          isError={items.isError && !summary.isError}
          onRetry={() => void items.refetch()}
          isEmpty={list.length === 0}
          emptyText={t('trust.coverage.items_empty')}
          errorText={t('trust.coverage.list_load_error')}
          retryLabel={t('common.retry')}
        >
          <Card>
            <CardContent className="space-y-2 pt-4">
              <p className="font-semibold">
                {/* TWO HEADINGS, ONE RULE: a block says how much of the thing it is showing. The default
                  card named a list and gave no number over 47 rows, and the axis table below is titled
                  «ما ينقص الكتالوج» while carrying five axes against eight gap fields - so a reader
                  could not tell either block's scope from its own words. */}
                {onlyMissing
                  ? t('trust.coverage.items_filtered_count', {
                      what: gapText(onlyMissing),
                      shown: String(list.length),
                      total: String(chipCount(onlyMissing) ?? items.data?.total ?? list.length),
                    })
                  : t('trust.coverage.items_title_count', {
                      shown: String(list.length),
                      total: String(items.data?.total ?? list.length),
                    })}
              </p>
              {list.map((item) => (
                <CoverageRow key={item.medication_id} item={item} currency={currency} />
              ))}
            </CardContent>
          </Card>
        </QueryState>
      )}
    </div>
  );
}

export default function CatalogTrustPage() {
  const canDecide = useAuth((state) => state.hasPermission('catalog.approve'));
  const [tab, setTab] = useState<'review' | 'coverage'>('review');

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold">{t('trust.title')}</h1>
        <p className="text-sm text-ink-muted">{t('trust.subtitle')}</p>
      </div>
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { value: 'review', label: t('trust.tab.review') },
          { value: 'coverage', label: t('trust.tab.coverage') },
        ]}
      />
      {tab === 'review' ? <ReviewTab canDecide={canDecide} /> : <CoverageTab />}
    </div>
  );
}

// THE FAMILY WENT WITH IT. This switch was the only reader of the 14 trust.prov.field.* keys, and
// nothing on this screen calls it: the page renders no provenance field labels, so the sentences
// were only ever reachable from a function no one ran. The tip's note offered two honest fixes -
// call it, or delete the family with it - and the catalog lane owns the dictionary decision, so
// the switch and its 28 dictionary lines (14 keys, both languages) are gone together. A key that
// exists to keep a dead switch compiling is not a translation, it is a receipt for one.
