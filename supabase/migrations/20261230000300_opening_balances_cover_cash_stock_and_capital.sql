-- 20261230000300_opening_balances_cover_cash_stock_and_capital.sql
--
-- PART 5 / 5.14. The plan's row: opening balances for CASH, STOCK and CAPITAL, recorded as
-- OPERATIONAL data rather than as ledger entries (their entries are 11.9, after the double-entry
-- ledger exists). The table this widens was built for the two party sides only -
-- chk_opening_balances_side allowed ('customer', 'supplier') - so the three the plan names could not
-- be recorded at all: a pharmacy switching to PharmaOS could state what its customers owe and what
-- it owes its distributors, and had nowhere to state the cash in its safe, the stock on its shelves,
-- or the capital those two represent.
--
-- WHY ONE TABLE AND NOT A SECOND ONE. The states are the same states: a claim until an approver
-- signs it, locked once the branch has traded past it, reversible only as a recorded document. A
-- second table would be a second copy of that machine, and the first screen to read only one of them
-- would show half a balance sheet.
--
-- WHAT IS DIFFERENT FOR THE THREE NEW SIDES, and it is the whole point of the row: approving them
-- posts NO ledger entries. There is no cash account, no stock account and no capital account in this
-- tree until 11.3/11.9, and inventing rows in the customer or supplier ledger to hold them would put
-- a figure nobody owes into a statement somebody reads. So `lines` is empty for these sides and the
-- figure is `total_amount`: one number per side, approved by a person, readable by every report that
-- asks, and posted nowhere until the ledger exists.

ALTER TABLE opening_balances
    DROP CONSTRAINT IF EXISTS chk_opening_balances_side;

ALTER TABLE opening_balances
    ADD CONSTRAINT chk_opening_balances_side
    CHECK (side IN ('customer', 'supplier', 'cash', 'stock', 'capital'));

COMMENT ON COLUMN opening_balances.lines IS
    'The claim per party for the customer and supplier sides: [{"party_id": ..., "amount": ...}]. '
    'EMPTY for the operational sides (cash, stock, capital): they name no party, and their figure '
    'is total_amount alone.';

COMMENT ON COLUMN opening_balances.side IS
    'customer | supplier (party claims, posted to their ledgers on approval) | cash | stock | '
    'capital (operational figures, posted nowhere until 11.9; capital must equal cash + stock + '
    'customer - supplier when it is approved).';
