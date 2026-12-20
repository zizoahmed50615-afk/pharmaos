/**
 * Running the palette's four sources (plan item 10).
 *
 * The plan's requirement that shapes this file: "مصدر فشل أو تأخر: بقية المصادر
 * تُعرض، ويُذكر المصدر المتعذر بلا كسر اللوحة" - one source failing or hanging
 * must not take the panel down; the others still show and the failed one is
 * named. So every source runs independently (Promise.allSettled) and a failure
 * becomes a kind in `failed`, never an exception out of here.
 *
 * The API is injected. That keeps this module testable without a network, and it
 * keeps the decision about WHICH existing route backs each kind in one place
 * instead of spread through the component.
 */
import type { PaletteKind, PaletteResult, PaletteSource } from './command-sources';
import { PALETTE_MAX_PER_KIND, sourcesForRole } from './command-sources';

/** The slice of the API the palette needs: four existing reads, nothing new. */
export interface PaletteApi {
  /** /api/v1/pos/search - the POS's own medication search. */
  searchPos: (
    branchId: string,
    term: string,
  ) => Promise<Array<{ medication_id: string; trade_name: string; trade_name_ar: string | null }>>;
  /** /api/v1/medications?search= - the catalog's own search. */
  searchCatalog: (
    term: string,
  ) => Promise<Array<{ id: string; trade_name: string; trade_name_ar: string | null }>>;
  /** /api/v1/customers?search= - the customers screen's own search. */
  searchCustomers: (
    term: string,
  ) => Promise<Array<{ id: string; name: string; phone: string | null }>>;
  /** /api/v1/invoices/lookup - the returns screen's own invoice lookup. */
  lookupInvoice: (
    branchId: string,
    invoiceNumber: string,
  ) => Promise<{ invoice_id: string; invoice_number: string; status: string } | null>;
}

export interface PaletteSearchInput {
  role: string | null | undefined;
  term: string;
  branchId: string;
  api: PaletteApi;
}

export interface PaletteSearchOutput {
  results: PaletteResult[];
  /** Kinds that could not answer. The panel names them and shows the rest. */
  failed: PaletteKind[];
  /** Kinds that had more than the cap; the panel offers their screen instead. */
  truncated: PaletteKind[];
}

/**
 * An invoice lookup only makes sense for something that looks like an invoice
 * number. Without this the palette would ask the invoice route on every
 * keystroke of "para", and a 404 per letter is noise the pharmacist pays for.
 */
export function looksLikeInvoiceNumber(term: string): boolean {
  const trimmed = term.trim();
  return /^[0-9][0-9/-]{2,}$/.test(trimmed);
}

/** Which sources actually run for this term: permission first, then the guard. */
export function runnableSources(role: string | null | undefined, term: string): PaletteSource[] {
  const trimmed = term.trim();
  if (trimmed.length === 0) return [];
  return sourcesForRole(role).filter(
    (source) => source.kind !== 'invoices' || looksLikeInvoiceNumber(trimmed),
  );
}

const label = (trade: string, tradeAr: string | null) => tradeAr?.trim() || trade;

export async function searchPalette({
  role,
  term,
  branchId,
  api,
}: PaletteSearchInput): Promise<PaletteSearchOutput> {
  const trimmed = term.trim();
  const sources = runnableSources(role, trimmed);
  const failed: PaletteKind[] = [];
  const truncated: PaletteKind[] = [];
  if (sources.length === 0) return { results: [], failed, truncated };

  const settled = await Promise.allSettled(
    sources.map(async (source): Promise<PaletteResult[]> => {
      switch (source.kind) {
        case 'pos': {
          const rows = await api.searchPos(branchId, trimmed);
          return rows.map((row) => ({
            kind: 'pos',
            id: row.medication_id,
            title: label(row.trade_name, row.trade_name_ar),
            subtitle: '',
            href: '/pos',
          }));
        }
        case 'catalog': {
          const rows = await api.searchCatalog(trimmed);
          return rows.map((row) => ({
            kind: 'catalog',
            id: row.id,
            title: label(row.trade_name, row.trade_name_ar),
            subtitle: '',
            href: '/catalog',
          }));
        }
        case 'customers': {
          const rows = await api.searchCustomers(trimmed);
          return rows.map((row) => ({
            kind: 'customers',
            id: row.id,
            title: row.name,
            subtitle: row.phone ?? '',
            href: '/customers',
          }));
        }
        case 'invoices': {
          const invoice = await api.lookupInvoice(branchId, trimmed);
          if (!invoice) return [];
          return [
            {
              kind: 'invoices',
              id: invoice.invoice_id,
              title: invoice.invoice_number,
              subtitle: invoice.status,
              href: '/returns',
            },
          ];
        }
      }
    }),
  );

  const results: PaletteResult[] = [];
  settled.forEach((outcome, index) => {
    const source = sources[index];
    if (!source) return;
    if (outcome.status === 'rejected') {
      failed.push(source.kind);
      return;
    }
    const rows = outcome.value;
    if (rows.length > PALETTE_MAX_PER_KIND) truncated.push(source.kind);
    results.push(...rows.slice(0, PALETTE_MAX_PER_KIND));
  });

  return { results, failed, truncated };
}
