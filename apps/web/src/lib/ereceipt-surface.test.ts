/**
 * Wiring: the e-receipt state is on the two screens that must show it, and the
 * filter is answered by the server.
 *
 * The state itself is tested in ereceipt-state.test.ts. What is guarded here is
 * that a screen keeps using it: a column that answers "did the authority take
 * this receipt", a filter one click away, the sale-screen line at the moment the
 * paper is handed over, and a count that comes from the server's total rather
 * than from the rows this page happens to hold.
 *
 * Source scans, not renders: the failure being guarded is a deletion. A screen
 * that stops asking the question does not throw, it just goes quiet again.
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const read = (rel: string) => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');

const compliance = read('../app/(app)/compliance/page.tsx');
const pos = read('../app/(app)/pos/page.tsx');
const api = read('./api.ts');
const i18n = read('./i18n.ts');
const [arHalf = '', enHalf = ''] = i18n.split(/\n {2}en: \{/);

describe('compliance: the e-receipt column and filter', () => {
  it('column.the-table-says-what-the-authority-did', () => {
    expect(compliance).toContain("t('compliance.ereceipt_state')");
    expect(compliance).toContain('ereceiptTone(r.status)');
    // THE LABEL IS A LITERAL KEY PER STATE, NOT A TEMPLATE. The template form
    // (`t(`compliance.st_${status}`)`) is a key with no author: rename the dictionary entry and the
    // table renders the raw key, which check:dynamic-keys counted four of on af9ee765. The map is
    // where a new status has to be given a sentence, so the pin names the map's own lines.
    expect(compliance).toContain('ERECEIPT_STATE_LABEL[r.status]');
    expect(compliance).toContain("abandoned: t('compliance.st_abandoned')");
    expect(compliance).toContain("validated: t('compliance.st_validated')");
    // The reason, not only the state word: a row a human has to fix says why.
    // The reason goes through the view, which renders the Arabic sentence from the row's CODE and
    // sets the authority's own words apart as a quotation - the page no longer prints the API's
    // stored English sentence (2026-12-27).
    expect(compliance).toContain('ereceiptReasonView(r)');
    expect(compliance).toContain('<EreceiptReason reason={reason} />');
    expect(compliance).toContain('needsAttention(r.status)');
  });

  it('filter.not-accepted-is-one-click-and-answered-by-the-server', () => {
    expect(compliance).toContain('ERECEIPT_NOT_ACCEPTED');
    expect(compliance).toContain('ERECEIPT_ACCEPTED');
    // The query carries the filter to the API; a client-side sift would report
    // none for a branch whose unaccepted receipts are older than the page.
    // The call grew a second filter (the document type); what must not change is that the
    // status is carried to the API rather than sifted in the browser.
    expect(compliance).toContain('listEreceipts(branchId, {');
    expect(compliance).toContain("status: filter === 'all' ? undefined : filter");
    // The chip is a button in a group, not an entry inside a menu.
    expect(compliance).toContain('aria-pressed={filter === choice.value}');
  });

  it('reissue.the-action-exists-where-it-is-legal-and-says-what-it-keeps', () => {
    // The screen used to state the problem and offer nothing: the only repair route was the CLI.
    const modal = read('../components/ereceipt-reissue-modal.tsx');
    expect(api).toContain('export function reissueEreceipt');
    expect(api).toContain('/reissue');
    // Offered ONLY where the state makes it legal, with the reason on screen where it is not.
    expect(compliance).toContain("r.status === 'invalid'");
    expect(compliance).toContain("t('compliance.reissue_only_invalid')");
    // A re-issue is not an edit: the modal says the old row stays, asks for a reason and for
    // the person's own password.
    expect(modal).toContain('data-ereceipt-reissue-keeps-old=""');
    expect(modal).toContain("t('compliance.reissue_explainer')");
    expect(modal).toContain("t('compliance.reissue_reason')");
    expect(modal).toContain('type="password"');
    expect(modal).toContain('reason.trim().length < 3');
  });

  it('repair.a-refused-receipt-can-be-corrected-and-sent-again-from-here', () => {
    // The other repair, and the one that had no route at all: a refusal at submission used to be
    // a sentence with nothing beside it, because "correct the payload" is not a button.
    const modal = read('../components/ereceipt-reissue-modal.tsx');
    expect(api).toContain('export function repairEreceipt');
    expect(api).toContain('/repair');
    expect(compliance).toContain("r.status === 'rejected'");
    expect(compliance).toContain("t('compliance.repair')");
    expect(modal).toContain("t('compliance.repair_explainer')");
    expect(modal).toContain("t('compliance.repair_confirm')");
    // It says what the authority will hold afterwards: the same chain position, no earlier uuid.
    expect(modal).toContain("t('compliance.repair_done_body'");
  });

  it('permission.both-actions-are-hidden-from-someone-who-cannot-use-them', () => {
    // A button that ends in "permission denied" costs the pharmacist the password they typed to
    // reach it, and tells them nothing. The screen asks the same permission the route demands.
    expect(compliance).toContain('hasPermission(');
    expect(compliance).toContain('canEreceipt ?');
    expect(compliance).toContain("t('compliance.reissue_needs_permission')");
    expect(compliance).toContain("t('compliance.repair_needs_permission')");
  });

  it('result.the-outcome-of-an-attempt-is-on-the-screen-not-inferred', () => {
    // The uuid is the only handle anyone has on a document at the authority, so it is shown.
    const modal = read('../components/ereceipt-reissue-modal.tsx');
    expect(modal).toContain('data-ereceipt-result=""');
    expect(modal).toContain("t('compliance.reissue_done')");
    expect(modal).toContain("t('compliance.repair_done')");
    expect(modal).toContain('repaired.eta_uuid');
    expect(modal).toContain('reissued.eta_uuid');
  });

  it('cannot-issue.an-empty-table-cannot-read-as-a-clean-one', () => {
    // The table is queue rows, so a branch that cannot issue at all shows nothing. The
    // line states which of the two facts stops it, from the same branch configuration the
    // sale screen reads.
    expect(compliance).toContain('data-ereceipt-cannot-issue=""');
    expect(compliance).toContain("t('compliance.cannot_issue')");
    expect(compliance).toContain("'compliance.cannot_issue_not_enrolled'");
    expect(compliance).toContain("'compliance.cannot_issue_tax_profile'");
    expect(compliance).toContain('getSettings(branchId)');
    expect(compliance).toContain('getTaxProfile(branchId)');
  });

  it('reason-row.carries-the-next-attempt-when-the-row-is-backed-off', () => {
    expect(compliance).toContain('r.next_attempt_at');
    expect(compliance).toContain("t('compliance.next_attempt')");
    expect(compliance).toContain('formatDateTime(nextAttempt)');
    // The instant sits inside an Arabic sentence: it is isolated, or bidi reorders it.
    expect(compliance).toContain('<Ltr>{formatDateTime(nextAttempt)}</Ltr>');
  });

  it('count.the-number-comes-from-the-envelope-total', () => {
    expect(compliance).toContain('counted(total, RECEIPTS');
    expect(compliance).toContain('listQuery.data?.meta.total');
    expect(compliance).toContain('data-ereceipt-count=""');
  });
});

describe('sale screen: the state is not quieter than the paper', () => {
  it('done-panel.carries-the-paper-sentence', () => {
    expect(pos).toContain('isEreceiptUnsent(receiptData.ereceipt_state)');
    expect(pos).toContain('data-pos-ereceipt-state');
    expect(pos).toContain("t('receipt.ereceipt_not_sent')");
  });

  it('printed-paper.carries-the-same-band', () => {
    // The browser-printed receipt rendered no band at all, so a sale that never
    // reached ETA printed a document that looked finished.
    expect(pos).toContain('isEreceiptUnsent(receipt.ereceipt_state)');
    expect(pos).toContain('data-receipt-ereceipt=""');
    expect(pos).toContain("t('receipt.ereceipt_qr_missing')");
  });

  it('both-copies.use-the-same-key: one fact cannot drift into two sentences', () => {
    expect(pos.match(/t\('receipt\.ereceipt_not_sent'\)/g)).toHaveLength(2);
    expect(pos.match(/t\('receipt\.ereceipt_qr_missing'\)/g)).toHaveLength(2);
  });
});

describe('client type and request', () => {
  it('api.receipt-declares-the-state-the-server-sends', () => {
    const receipt = api.slice(
      api.indexOf('export interface InvoiceReceipt'),
      api.indexOf('export interface InvoiceReceipt') + 2500,
    );
    expect(receipt).toContain('ereceipt_state: string | null;');
    // The field the receipt response already carried and nothing declared.
    expect(api.slice(api.indexOf('export interface EReceiptRow'))).toContain('invalid_reasons');
  });

  it('type.a-credit-note-is-not-a-sale-on-this-screen', () => {
    // A returned sale is TWO rows under one invoice number: the receipt and the credit note
    // that reverses it. Without the type they are indistinguishable, and the screen that
    // answers "which sales did the authority not accept" shows the same sale twice.
    expect(api.slice(api.indexOf('export interface EReceiptRow'))).toContain(
      "document_type: 'receipt' | 'credit_note'",
    );
    const list = api.slice(
      api.indexOf('export function listEreceipts'),
      api.indexOf('export function drainEreceipts'),
    );
    expect(list).toContain("params.set('document_type'");
    // The column reads the field, and the badge tone separates a reversal at a glance.
    expect(compliance).toContain("r.document_type === 'credit_note'");
    expect(compliance).toContain('ERECEIPT_DOC_LABEL[r.document_type]');
    expect(compliance).toContain("credit_note: t('compliance.doc_credit_note')");
    expect(compliance).toContain("receipt: t('compliance.doc_receipt')");
    // And the filter is a server filter like the status one, not a client-side sift.
    expect(compliance).toContain('documentType: docFilter ===');
  });

  it('api.the-filter-reaches-the-request', () => {
    const list = api.slice(
      api.indexOf('export function listEreceipts'),
      api.indexOf('export function drainEreceipts'),
    );
    expect(list).toContain("params.set('status'");
    expect(list).toContain('apiFetchWithMeta');
  });
});

describe('dictionary text', () => {
  it('filter-and-receipt-keys.exist-in-both-languages', () => {
    for (const key of [
      'compliance.ereceipt_state',
      'compliance.filter_all',
      'compliance.filter_not_accepted',
      'compliance.filter_accepted',
      'compliance.empty_filtered',
      'compliance.cannot_issue',
      'compliance.cannot_issue_reason',
      'compliance.cannot_issue_not_enrolled',
      'compliance.cannot_issue_tax_profile',
      'compliance.next_attempt',
      'compliance.doc_type',
      'compliance.doc_receipt',
      'compliance.doc_credit_note',
      'compliance.doc_all',
      'compliance.doc_sales',
      'compliance.doc_returns',
      'compliance.reissue',
      'compliance.reissue_title',
      'compliance.reissue_explainer',
      'compliance.reissue_reason',
      'compliance.reissue_password',
      'compliance.reissue_confirm',
      'compliance.reissue_cancel',
      'compliance.reissuing',
      'compliance.reissue_only_invalid',
      'compliance.repair',
      'compliance.repair_title',
      'compliance.repair_explainer',
      'compliance.repair_confirm',
      'compliance.resending',
      'compliance.repair_done',
      'compliance.repair_done_body',
      'compliance.reissue_done',
      'compliance.reissue_done_body',
      'compliance.done_close',
      'compliance.reissue_needs_permission',
      'compliance.repair_needs_permission',
      'errors.E-ETA-006',
      'receipt.ereceipt_not_sent',
      'receipt.ereceipt_qr_missing',
    ]) {
      expect(arHalf.includes("'" + key + "':"), 'missing in ar: ' + key).toBe(true);
      expect(enHalf.includes("'" + key + "':"), 'missing in en: ' + key).toBe(true);
    }
  });
});
