/**
 * One row of the POS name-search list: the thing a cashier chooses between.
 *
 * Why this is a component with its own test rather than a block of markup inside
 * page.tsx: the row could not draw a price for a week and no check failed. The
 * API never sent one, so the type was right and the row was right and the pair was
 * wrong together, and the harness fixture carried a price of its own so the screen
 * looked finished against invented data. The fields are in the contract now, and
 * this file is the other end of that chain: what the server sends is what the row
 * draws, proven by a render rather than by reading the source.
 *
 * What the row has to carry, and why each one earns its place:
 * - the name, because it is what the pharmacist typed;
 * - the price the till would charge, resolved on the server (the client never
 *   computes one: a client-side price eventually disagrees with the server that
 *   took the money) - this is the number the choice is made on;
 * - the strength and the INN, because they are what separates two rows whose trade
 *   names read almost the same (كونكور 5 مقابل كونكور 10, or two brands of the same
 *   molecule), and neither can be guessed from the name;
 * - the shelf slot and the on-hand count, because the box has to be reachable.
 *
 * Null means the catalogue does not say. A row with no strength on file shows no
 * strength - it must not inherit the row above it, and it must not say "0mg".
 */
import { Badge, Ltr } from '@pharmaos/ui';

import { formatMoney } from '@/lib/format';
import { t } from '@/lib/i18n';

/** The fields this row draws. A subset of the API's PosSearchItem, so the page can
 * hand over its hit object without a second shape to keep in step. */
export interface PosSearchRowHit {
  id: string;
  trade_name: string;
  trade_name_ar: string | null;
  shelf_location: string | null;
  on_hand: string;
  price: string | null;
  strength: string | null;
  scientific_name: string | null;
  match?: 'exact' | 'substring' | 'fuzzy';
}

export function PosSearchRow({
  hit,
  currency,
  active,
  onHover,
  onPick,
}: {
  hit: PosSearchRowHit;
  currency: string;
  active: boolean;
  onHover: () => void;
  onPick: () => void;
}) {
  const hasIdentity = Boolean(hit.strength) || Boolean(hit.scientific_name);
  return (
    <button
      type="button"
      data-pos-result={hit.id}
      className={`block w-full px-3 py-2 text-start text-sm ${
        active ? 'bg-primary-50 text-primary-700' : 'hover:bg-primary-50'
      }`}
      onMouseEnter={onHover}
      onClick={onPick}
    >
      {/* The name and the price share the first line, and the price sits at the
          far end of it: it is the number the choice is made on, so it gets the
          row's full width to itself rather than the 40px a fourth trailing
          track would leave it at 390. */}
      <span className="grid grid-cols-[1fr_auto] items-baseline gap-2">
        <span
          className={`min-w-0 ${Number(hit.on_hand) > 0 ? 'font-medium' : 'font-medium text-ink-muted'}`}
        >
          {hit.trade_name_ar ?? hit.trade_name}
        </span>
        <span
          className="whitespace-nowrap text-sm font-medium tabular-nums"
          data-pos-result-price=""
        >
          {/* An em dash, not a blank and not a zero: no packaging row exists to
              price, which is a different fact from a price of nothing. */}
          {hit.price === null ? '—' : formatMoney(hit.price, currency)}
        </span>
      </span>
      {/* Columns, not flowing text: the shelf badge and the stock figure sit in
          their own fixed tracks so the eye can read down them, instead of moving
          with the length of each name. */}
      <span className="mt-0.5 grid grid-cols-[1fr_auto_auto] items-center gap-2">
        <span className="flex min-w-0 flex-col">
          {hasIdentity && (
            <span className="min-w-0 text-xs text-ink-muted" data-pos-result-identity="">
              {/* ONE LTR ISLAND, not two inline runs in an RTL paragraph. Both values
                  are Latin, and as separate inline elements the RTL line put the
                  strength rightmost and dropped the INN onto the next line when the
                  pair did not fit - so at 390 the row read "1g" then
                  "Amoxicillin + Clavulanic acid", the ingredient after its own dose,
                  with the separator dangling at the end of a line. In an island the
                  pair is one run: the INN leads, the strength follows, and the line
                  wraps at a space with the separator travelling with its value
                  (non-breaking space after the dot, so it can never end a line). */}
              <Ltr className="block text-end">
                {hit.scientific_name}
                {hit.scientific_name && hit.strength && (
                  <span aria-hidden="true">{' ·\u00a0'}</span>
                )}
                {hit.strength}
              </Ltr>
            </span>
          )}
          {/* The tier, on the row itself. Exact hits carry nothing: the common
              case should not be decorated, and a badge on every row is a badge
              nobody reads. text-xs rather than an arbitrary size, because the
              arbitrary-value ratchet is a ceiling and not a budget. */}
          {hit.match === 'fuzzy' && (
            <span className="text-xs font-normal text-warning-ink" data-match="fuzzy">
              {t('pos.match_fuzzy')}
            </span>
          )}
          {hit.match === 'substring' && (
            <span className="text-xs font-normal text-ink-muted" data-match="substring">
              {t('pos.match_substring')}
            </span>
          )}
        </span>
        {/* Both trailing tracks are fixed width, so a longer cell - "no shelf" is
            longer than "A1", and "out of stock" is longer than "18" - cannot push
            its neighbours out of line. Measured before this: the no-shelf row's
            shelf cell sat 41px right of the other two. */}
        <span className="flex w-16 justify-center">
          {hit.shelf_location ? (
            <Badge tone="neutral" className="tabular-nums" title={t('inventory.shelf')}>
              {hit.shelf_location}
            </Badge>
          ) : (
            <Badge tone="neutral" className="whitespace-nowrap" title={t('inventory.no_location')}>
              {t('inventory.no_location')}
            </Badge>
          )}
        </span>
        <span className="flex w-20 justify-end">
          {Number(hit.on_hand) > 0 ? (
            <span className="text-xs tabular-nums text-ink-muted">{hit.on_hand}</span>
          ) : (
            <Badge tone="danger">{t('pos.out_of_stock')}</Badge>
          )}
        </span>
      </span>
    </button>
  );
}
