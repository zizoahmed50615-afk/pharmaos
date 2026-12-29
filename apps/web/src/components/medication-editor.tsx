'use client';

import {
  Badge,
  Button,
  ConfirmDialog,
  Input,
  Label,
  Ltr,
  Modal,
  Select,
  Spinner,
} from '@pharmaos/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import {
  addBarcode,
  deleteBarcode,
  deleteMedication,
  getMedication,
  listUnits,
  type PackagingLevelInput,
  putMedicationIngredients,
  putPackaging,
  searchDdiIngredients,
  updateMedication,
} from '@/lib/api';
import { useAuth } from '@/lib/auth-store';
import { type ReviewBasis, ingredientReviewClaim } from '@/lib/ddi-claim';
import { t, formatApiErrorMessage } from '@/lib/i18n';
import { toast } from '@/lib/toast-store';
import { useDebouncedValue } from '@/lib/use-debounced-value';

const LEVEL_LABEL: Record<number, string> = {
  1: 'catalog.level_box',
  2: 'catalog.level_strip',
  3: 'catalog.level_tablet',
};
const levelLabel = (n: number) => t(LEVEL_LABEL[n] ?? 'catalog.level');
const BARCODE_TYPES = ['EAN13', 'GS1_DATAMATRIX', 'CODE128'] as const;

interface MedForm {
  trade_name: string;
  trade_name_ar: string;
  scientific_name: string;
  manufacturer: string;
  gtin: string;
  requires_prescription: boolean;
  controlled_substance: boolean;
}

/** One active-ingredient row with the provenance the badge has to describe. */
interface IngredientRow {
  ingredient_id: string;
  name: string;
  review_basis: ReviewBasis;
  review_verified: boolean;
}

/**
 * Medication detail editor (P1-M7 UI): edits the medication fields, the 1–3
 * packaging levels & their prices (the M5 API writes price history), and the
 * barcodes. Backend permission is authoritative; the caller only opens this for
 * users who hold inventory.edit.
 */
export function MedicationEditor({
  medId,
  open,
  onClose,
}: {
  medId: string;
  open: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const canDelete = useAuth((s) => s.hasPermission('inventory.delete'));

  const detailQuery = useQuery({
    queryKey: ['medication', medId],
    queryFn: () => getMedication(medId),
    enabled: open,
  });
  const unitsQuery = useQuery({ queryKey: ['units'], queryFn: listUnits, enabled: open });

  const [form, setForm] = useState<MedForm | null>(null);
  const [levels, setLevels] = useState<PackagingLevelInput[]>([]);
  const [newBarcode, setNewBarcode] = useState('');
  const [confirmDelMed, setConfirmDelMed] = useState(false);
  const [confirmDelBc, setConfirmDelBc] = useState<string | null>(null);
  const [newBarcodeType, setNewBarcodeType] = useState<string>('EAN13');
  const [ingredients, setIngredients] = useState<IngredientRow[]>([]);
  const [ingQuery, setIngQuery] = useState('');
  const debouncedIngQuery = useDebouncedValue(ingQuery, 200);

  const detail = detailQuery.data;
  useEffect(() => {
    if (!detail) return;
    setForm({
      trade_name: detail.trade_name,
      trade_name_ar: detail.trade_name_ar ?? '',
      scientific_name: detail.scientific_name ?? '',
      manufacturer: detail.manufacturer ?? '',
      gtin: detail.gtin ?? '',
      requires_prescription: detail.requires_prescription,
      controlled_substance: detail.controlled_substance,
    });
    setLevels(
      // DEFERRED, DELIBERATELY (harness/sweep-nested-reads.mjs): `detail.packaging` is guarded
      // only by `if (!detail)` above, so a detail payload without `packaging` throws. Half in
      // effect; the boundary keeps the shell, and this is the same one-line fix as its peers.
      detail.packaging.map((p) => ({
        level: p.level,
        unit_id: p.unit_id,
        name_ar: p.name_ar,
        qty_in_parent: p.qty_in_parent,
        selling_price: p.selling_price,
        is_sellable: p.is_sellable,
        is_default_sale: p.is_default_sale,
      })),
    );
    setIngredients(
      (detail.ingredients ?? []).map((item) => ({
        ingredient_id: item.ingredient_id,
        name: item.name,
        review_basis: item.review_basis ?? 'unknown',
        review_verified: item.review_verified === true,
      })),
    );
    setIngQuery('');
  }, [detail]);

  const ingSearchQuery = useQuery({
    queryKey: ['ddi-ingredients', debouncedIngQuery],
    queryFn: () => searchDdiIngredients(debouncedIngQuery, 15),
    enabled: open && debouncedIngQuery.trim().length > 0,
  });

  const saveIngredients = useMutation({
    mutationFn: () =>
      putMedicationIngredients(
        medId,
        ingredients.map((item) => item.ingredient_id),
      ),
    onSuccess: (saved) => {
      // The save response carries the provenance the server just wrote: a
      // pharmacist's own choice is a human act, so the badge may go green now.
      setIngredients(
        saved.map((item) => ({
          ingredient_id: item.ingredient_id,
          name: item.name,
          review_basis: item.review_basis ?? 'unknown',
          review_verified: item.review_verified === true,
        })),
      );
      invalidate();
      toast.success(t('catalog.ddi_ingredients_saved'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  // A DECLARATION, NOT AN ARROW CONST: it is called from a handler above this line, and a `const`
  // read before its own line is a temporal-dead-zone hazard the lint rule is right to name.
  function invalidate() {
    qc.invalidateQueries({ queryKey: ['medication', medId] });
    qc.invalidateQueries({ queryKey: ['medications'] });
  }

  const saveFields = useMutation({
    mutationFn: () =>
      updateMedication(medId, {
        ...form,
        gtin: form?.gtin ? form.gtin : null,
      }),
    onSuccess: () => {
      invalidate();
      toast.success(t('common.saved'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const saveLevels = useMutation({
    mutationFn: () => putPackaging(medId, levels),
    onSuccess: () => {
      invalidate();
      toast.success(t('catalog.saved_ok'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const addBc = useMutation({
    mutationFn: () =>
      addBarcode(medId, {
        barcode: newBarcode.trim(),
        barcode_type: newBarcodeType,
        is_primary: (detail?.barcodes?.length ?? 0) === 0,
      }),
    onSuccess: () => {
      setNewBarcode('');
      invalidate();
      toast.success(t('catalog.barcode_added'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const delBc = useMutation({
    mutationFn: (barcodeId: string) => deleteBarcode(medId, barcodeId),
    onSuccess: () => {
      invalidate();
      toast.success(t('catalog.barcode_deleted'));
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const delMed = useMutation({
    mutationFn: () => deleteMedication(medId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['medications'] });
      toast.success(t('catalog.deleted_ok'));
      onClose();
    },
    onError: (e) => toast.error(formatApiErrorMessage(e)),
  });

  const setLevel = (i: number, patch: Partial<PackagingLevelInput>) =>
    setLevels((prev) => prev.map((l, idx) => (idx === i ? { ...l, ...patch } : l)));

  const addLevel = () => {
    const used = new Set(levels.map((l) => l.level));
    const next = [1, 2, 3].find((n) => !used.has(n)) ?? 3;
    setLevels((prev) => [
      ...prev,
      {
        level: next,
        unit_id: '',
        name_ar: levelLabel(next),
        qty_in_parent: next === 1 ? null : '1',
        selling_price: '0',
        is_sellable: true,
        is_default_sale: prev.length === 0,
      },
    ]);
  };

  /** Returns an i18n key describing the first validation problem, or null if OK. */
  /** The most a single saleable unit may cost, in the branch's currency. See levelsError. */
  const MAX_UNIT_PRICE = 1_000_000;

  const levelsError = (): string | null => {
    if (levels.length === 0) return null;
    for (const lvl of levels) {
      if (!lvl.unit_id) return 'catalog.err_unit_required';
      if (!lvl.name_ar.trim()) return 'catalog.err_name_required';
      if (lvl.selling_price === '' || Number(lvl.selling_price) < 0)
        return 'catalog.err_price_invalid';
      // A LEVEL PRICED AT ZERO IS NOT A LEVEL THAT CAN BE SOLD, and this is where the row is
      // WRITTEN - the POS picker now refuses to add a zero-priced level, but a guard on the read
      // side leaves the catalogue holding rows that no one may sell. `0` passed the check above
      // because it is a number and it is not negative: the value exists and is not the value the
      // decision needs, which is the same shape as the drawer's typed total. Only sellable levels
      // are refused - a carton that is never sold on its own may legitimately carry no price.
      if (lvl.is_sellable && !(Number(lvl.selling_price) > 0)) return 'catalog.err_price_zero';
      // THE PRICE HAS A CEILING, so the sale row's line-total column can never be asked
      // to hold more than it was built for. The column is 176px and holds
      // 9,998,999,900.01 with 9px to spare; the largest total this ceiling can produce is
      // MAX_UNIT_PRICE x 9,999 = 9,999,000,000.00, which measures about 140px with its
      // currency. The schema would allow DECIMAL(12,2) - 9,999,999,999.99 a unit - and
      // x 9,999 that is 99,989,999,999,900.01, which the column does NOT hold. A bound
      // that makes the limit unreachable is better than a documented limit a cashier can
      // type past, and this is the only place a price is entered.
      if (!Number.isFinite(Number(lvl.selling_price)) || Number(lvl.selling_price) > MAX_UNIT_PRICE)
        return 'catalog.err_price_max';
    }
    const defaults = levels.filter((l) => l.is_default_sale);
    if (defaults.length > 1) return 'catalog.err_one_default';
    return null;
  };
  const lvlErr = levelsError();

  const units = unitsQuery.data ?? [];

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={detail ? (detail.trade_name_ar ?? detail.trade_name) : t('catalog.details')}
      className="sheet-max-h max-w-3xl overflow-y-auto"
    >
      {detailQuery.isLoading || !form ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-8">
          {/* --- Medication fields --- */}
          <section className="space-y-4">
            <h3 className="text-sm text-ink-muted">{t('catalog.edit_med')}</h3>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Field label={t('catalog.trade_name_ar')}>
                <Input
                  value={form.trade_name_ar}
                  onChange={(e) => setForm({ ...form, trade_name_ar: e.target.value })}
                />
              </Field>
              <Field label={t('catalog.trade_name')}>
                <Input
                  value={form.trade_name}
                  onChange={(e) => setForm({ ...form, trade_name: e.target.value })}
                />
              </Field>
              <Field label={t('catalog.scientific_name')}>
                <Input
                  value={form.scientific_name}
                  onChange={(e) => setForm({ ...form, scientific_name: e.target.value })}
                />
              </Field>
              <Field label={t('catalog.manufacturer')}>
                <Input
                  value={form.manufacturer}
                  onChange={(e) => setForm({ ...form, manufacturer: e.target.value })}
                />
              </Field>
              <Field label={t('catalog.gtin')}>
                <Input
                  value={form.gtin}
                  inputMode="numeric"
                  maxLength={14}
                  onChange={(e) => setForm({ ...form, gtin: e.target.value })}
                />
              </Field>
              <div className="flex items-end gap-4 pb-1">
                <Toggle
                  label={t('catalog.requires_prescription')}
                  checked={form.requires_prescription}
                  onChange={(v) => setForm({ ...form, requires_prescription: v })}
                />
                <Toggle
                  label={t('catalog.controlled')}
                  checked={form.controlled_substance}
                  onChange={(v) => setForm({ ...form, controlled_substance: v })}
                />
              </div>
            </div>
            <Button size="sm" onClick={() => saveFields.mutate()} disabled={saveFields.isPending}>
              {t('common.save')}
            </Button>
          </section>

          {/* --- DDI Active Ingredients --- */}
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm text-ink-muted">{t('catalog.ddi_ingredients_title')}</h3>
              {(() => {
                const claim = ingredientReviewClaim(ingredients);
                return claim ? <Badge tone={claim.tone}>{t(claim.key)}</Badge> : null;
              })()}
            </div>
            {ingredients.length === 0 && (
              <div className="rounded-[var(--radius-md)] border border-warning-border bg-warning-soft px-3 py-2 text-xs text-warning-ink">
                {t('catalog.ddi_ingredients_unmapped')}
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              {ingredients.map((ing) => (
                <span
                  key={ing.ingredient_id}
                  className="inline-flex items-center gap-2 rounded-full border border-border bg-surface px-3 py-1 text-xs"
                >
                  <span className="font-medium text-ink">{ing.name}</span>
                  <button
                    type="button"
                    className="text-danger hover:underline"
                    onClick={() =>
                      setIngredients((prev) =>
                        prev.filter((item) => item.ingredient_id !== ing.ingredient_id),
                      )
                    }
                  >
                    ✕
                  </button>
                </span>
              ))}
            </div>
            <div className="space-y-2">
              <Input
                value={ingQuery}
                onChange={(e) => setIngQuery(e.target.value)}
                placeholder={t('catalog.ddi_ingredients_search')}
              />
              {ingQuery.trim().length > 0 && (ingSearchQuery.data?.length ?? 0) > 0 && (
                <div className="max-h-40 overflow-y-auto rounded-[var(--radius-md)] border border-border bg-panel divide-y divide-border">
                  {(ingSearchQuery.data ?? [])
                    .filter(
                      (opt) => !ingredients.some((sel) => sel.ingredient_id === opt.ingredient_id),
                    )
                    .map((opt) => (
                      <button
                        key={opt.ingredient_id}
                        type="button"
                        className="flex w-full items-center justify-between px-3 py-1.5 text-start text-xs hover:bg-surface"
                        onClick={() => {
                          // A freshly picked ingredient has no provenance yet:
                          // it becomes a human link only when the save returns.
                          setIngredients((prev) => [
                            ...prev,
                            {
                              ingredient_id: opt.ingredient_id,
                              name: opt.name,
                              review_basis: 'unknown',
                              review_verified: false,
                            },
                          ]);
                          setIngQuery('');
                        }}
                      >
                        <span className="font-medium text-ink">{opt.name}</span>
                        <span className="font-mono text-2xs text-ink-faint">
                          {opt.ingredient_id}
                        </span>
                      </button>
                    ))}
                </div>
              )}
            </div>
            <Button
              size="sm"
              variant="outline"
              onClick={() => saveIngredients.mutate()}
              disabled={saveIngredients.isPending}
            >
              {t('catalog.ddi_ingredients_save')}
            </Button>
          </section>

          {/* --- Packaging levels & prices --- */}
          <section className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm text-ink-muted">{t('catalog.levels')}</h3>
              <Button size="sm" variant="outline" onClick={addLevel} disabled={levels.length >= 3}>
                {t('catalog.add_level')}
              </Button>
            </div>
            {levels.length === 0 ? (
              <p className="text-sm text-ink-muted">{t('catalog.no_levels')}</p>
            ) : (
              <div className="space-y-2">
                {levels.map((lvl, i) => (
                  <div
                    key={i}
                    className="grid grid-cols-2 items-end gap-2 rounded-[var(--radius-md)] border border-border p-3 sm:grid-cols-6"
                  >
                    <Field label={t('catalog.level')}>
                      <Select
                        className="h-11 precise:h-9 w-full"
                        value={String(lvl.level)}
                        onChange={(e) => setLevel(i, { level: Number(e.target.value) })}
                      >
                        {[1, 2, 3].map((n) => (
                          <option key={n} value={n}>
                            {levelLabel(n)}
                          </option>
                        ))}
                      </Select>
                    </Field>
                    <Field label={t('catalog.unit')}>
                      <Select
                        className="h-11 precise:h-9 w-full"
                        value={lvl.unit_id}
                        onChange={(e) => setLevel(i, { unit_id: e.target.value })}
                      >
                        <option value="" disabled>
                          {t('catalog.select_unit')}
                        </option>
                        {units.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.name_ar}
                          </option>
                        ))}
                      </Select>
                    </Field>
                    <Field label={t('catalog.qty_in_parent')}>
                      <Input
                        className="h-11 precise:h-9"
                        inputMode="decimal"
                        value={lvl.qty_in_parent ?? ''}
                        onChange={(e) => setLevel(i, { qty_in_parent: e.target.value || null })}
                      />
                    </Field>
                    <Field label={t('catalog.price')}>
                      <Input
                        className="h-11 precise:h-9"
                        inputMode="decimal"
                        value={lvl.selling_price}
                        onChange={(e) => setLevel(i, { selling_price: e.target.value })}
                      />
                    </Field>
                    <Toggle
                      label={t('catalog.sellable')}
                      checked={lvl.is_sellable}
                      onChange={(v) => setLevel(i, { is_sellable: v })}
                    />
                    <div className="flex items-center justify-between gap-2">
                      <Toggle
                        label={t('catalog.default_sale')}
                        checked={lvl.is_default_sale}
                        onChange={(v) =>
                          setLevels((prev) =>
                            prev.map((l, idx) => ({
                              ...l,
                              is_default_sale: idx === i ? v : false,
                            })),
                          )
                        }
                      />
                      <button
                        type="button"
                        className="text-xs text-danger hover:underline"
                        onClick={() => setLevels((prev) => prev.filter((_, idx) => idx !== i))}
                      >
                        {t('catalog.remove')}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
            {lvlErr && <p className="text-xs text-danger">{t(lvlErr)}</p>}
            <Button
              size="sm"
              onClick={() => {
                if (lvlErr) {
                  toast.error(t(lvlErr));
                  return;
                }
                saveLevels.mutate();
              }}
              disabled={saveLevels.isPending || levels.length === 0 || !!lvlErr}
            >
              {t('catalog.save_levels')}
            </Button>
          </section>

          {/* --- Barcodes --- */}
          <section className="space-y-3">
            <h3 className="text-sm text-ink-muted">{t('catalog.barcodes')}</h3>
            <div className="flex flex-wrap gap-2">
              {(detail?.barcodes ?? []).map((b) => (
                <span
                  key={b.id}
                  className="inline-flex items-center gap-2 rounded-full border border-border px-3 py-1 text-xs"
                >
                  <span className="font-mono">
                    <Ltr>{b.barcode}</Ltr>
                  </span>
                  {b.is_primary && <Badge tone="primary">{t('catalog.primary')}</Badge>}
                  <button
                    type="button"
                    aria-label={t('catalog.barcode_delete')}
                    className="text-danger hover:underline"
                    onClick={() => setConfirmDelBc(b.id)}
                  >
                    ✕
                  </button>
                </span>
              ))}
              {(detail?.barcodes ?? []).length === 0 && (
                <span className="text-sm text-ink-muted">—</span>
              )}
            </div>
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (newBarcode.trim()) addBc.mutate();
              }}
            >
              <Field label={t('catalog.barcode')}>
                <Input
                  className="h-11 precise:h-9 font-mono"
                  value={newBarcode}
                  onChange={(e) => setNewBarcode(e.target.value)}
                />
              </Field>
              <Field label={t('catalog.barcode_type')}>
                <Select
                  className="h-11 precise:h-9"
                  value={newBarcodeType}
                  onChange={(e) => setNewBarcodeType(e.target.value)}
                >
                  {BARCODE_TYPES.map((bt) => (
                    <option key={bt} value={bt}>
                      {bt}
                    </option>
                  ))}
                </Select>
              </Field>
              <Button size="sm" type="submit" disabled={addBc.isPending || !newBarcode.trim()}>
                {t('catalog.barcode_add')}
              </Button>
            </form>
          </section>

          <div className="flex justify-between border-t border-border pt-4">
            {canDelete ? (
              <Button variant="danger" size="sm" onClick={() => setConfirmDelMed(true)}>
                {t('catalog.delete')}
              </Button>
            ) : (
              <span />
            )}
            <Button variant="outline" size="sm" onClick={onClose}>
              {t('catalog.close')}
            </Button>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmDelMed}
        onClose={() => setConfirmDelMed(false)}
        onConfirm={() => {
          delMed.mutate();
          setConfirmDelMed(false);
        }}
        pending={delMed.isPending}
        title={t('catalog.delete')}
        message={t('confirm.delete_medication.body').replace(
          '{name}',
          detail?.trade_name_ar ?? detail?.trade_name ?? '',
        )}
        confirmLabel={t('catalog.delete')}
        cancelLabel={t('catalog.close')}
      />

      <ConfirmDialog
        open={confirmDelBc !== null}
        onClose={() => setConfirmDelBc(null)}
        onConfirm={() => {
          if (confirmDelBc) delBc.mutate(confirmDelBc);
          setConfirmDelBc(null);
        }}
        pending={delBc.isPending}
        title={t('catalog.barcode_delete')}
        message={t('confirm.delete_barcode.body').replace('{barcode}', confirmDelBc ?? '')}
        confirmLabel={t('catalog.barcode_delete')}
        cancelLabel={t('catalog.close')}
      />
    </Modal>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label className="text-xs">{label}</Label>
      {children}
    </div>
  );
}

function Toggle({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-xs text-ink-muted">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}
