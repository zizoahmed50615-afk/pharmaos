'use client';

import { Badge, Button, Input, Ltr, Modal, Spinner } from '@pharmaos/ui';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { listInvoices, type InvoiceSummary } from '@/lib/api';
import { formatDateTime, formatMoney } from '@/lib/format';
import { t } from '@/lib/i18n';
import { useDebouncedValue } from '@/lib/use-debounced-value';

/**
 * Reprint a past sale.
 *
 * The receipt used to exist only on the screen that had just made the sale: press
 * «بيع جديد» and the invoice row was still there in the database while nothing in the
 * product could reach it, so a customer asking for a copy of yesterday's purchase could
 * not be served at all — and an invoice is a legal document in Egypt.
 *
 * The paper in the customer's hand carries the invoice number, so that is the search
 * key and it matches on a fragment (the last four digits are usually all anyone has).
 * The list underneath is the branch's newest retail sales, for the case where nobody
 * has the paper: "the one I rang up an hour ago" is a normal request at a counter.
 *
 * A voided sale is listed, not hidden. The cashier asked for that invoice, and "it
 * exists and it is void" is an answer; an empty list would read as "no such sale".
 */
export function InvoiceReprintModal({
  branchId,
  onReprint,
  onClose,
}: {
  branchId: string;
  onReprint: (invoice: InvoiceSummary) => Promise<void> | void;
  onClose: () => void;
}) {
  const [term, setTerm] = useState('');
  const debounced = useDebouncedValue(term.trim(), 280);
  const [printingId, setPrintingId] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['pos-invoices', branchId, debounced],
    queryFn: () => listInvoices(branchId, { number: debounced || undefined, limit: 20 }),
  });

  const rows = q.data ?? [];

  return (
    <Modal open onClose={onClose} title={t('pos.invoices_title')} closeLabel={t('common.close')}>
      <div className="space-y-3">
        <p className="text-xs text-ink-muted">{t('pos.invoices_hint')}</p>
        <Input
          value={term}
          onChange={(e) => setTerm(e.target.value)}
          placeholder={t('pos.invoices_search')}
          aria-label={t('pos.invoices_search')}
          data-pos-invoice-search=""
          autoFocus
        />

        {q.isLoading ? (
          <div className="flex justify-center py-8">
            <Spinner />
          </div>
        ) : q.isError ? (
          <p className="py-6 text-center text-sm font-medium text-danger">
            {t('pos.invoices_failed')}
          </p>
        ) : rows.length === 0 ? (
          <p className="py-8 text-center text-sm text-ink-muted">{t('pos.invoices_empty')}</p>
        ) : (
          <ul className="divide-y divide-border" data-pos-invoice-rows="">
            {rows.map((row) => (
              <li
                key={row.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2"
                data-pos-invoice-row={row.invoice_number}
              >
                <div className="min-w-0">
                  <p className="text-sm font-semibold">
                    <Ltr>{row.invoice_number}</Ltr>
                  </p>
                  <p className="text-xs text-ink-muted">
                    {formatDateTime(row.created_at)}
                    {row.customer_name ? ` · ${row.customer_name}` : ''}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-sm tabular-nums">
                    {formatMoney(row.total, row.currency_code)}
                  </span>
                  {row.status !== 'completed' && (
                    <Badge tone="warning">{t('pos.invoices_not_completed')}</Badge>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    className="min-h-11"
                    disabled={printingId === row.id}
                    data-pos-invoice-print={row.invoice_number}
                    onClick={async () => {
                      setPrintingId(row.id);
                      try {
                        await onReprint(row);
                      } finally {
                        setPrintingId(null);
                      }
                    }}
                  >
                    {printingId === row.id ? t('pos.invoices_printing') : t('pos.invoices_print')}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Modal>
  );
}
