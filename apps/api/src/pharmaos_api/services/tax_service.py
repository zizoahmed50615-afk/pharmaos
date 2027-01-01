"""VAT computation per tax_profile (P2-M6).

Resolution: branch -> country -> tax_profile (seeded in core_schema; EG defaults
to 14% standard, medicine exempt). Prices are VAT-INCLUSIVE (Egyptian retail):
the customer-facing total equals the sum of shelf prices, and VAT is EXTRACTED
from that gross rather than added on top. CLAUDE.md: every invoice carries the
tax VALUES at issue time (a snapshot), so the caller persists the per-line rate
and amount plus the invoice total — this service only computes.
"""

import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_CENTS = Decimal("0.01")
_HUNDRED = Decimal(100)


@dataclass(frozen=True)
class TaxProfile:
    name: str
    vat_rate: Decimal  # standard rate (non-medicine)
    medicine_vat_rate: Decimal | None  # medicine rate; None = exempt (0%)
    einvoice_system: str | None  # 'eta_ereceipt' | 'zatca' | None


async def resolve_for_branch(session: AsyncSession, branch_id: uuid.UUID) -> TaxProfile | None:
    """The effective tax profile for a branch (via its country). None when the
    branch/country has no profile configured — the sale then applies 0% VAT."""
    row = (await session.execute(text("""
                SELECT tp.name, tp.vat_rate, tp.medicine_vat_rate, tp.einvoice_system
                FROM branches b
                JOIN countries c ON c.code = b.country_code AND NOT c.is_deleted
                JOIN tax_profiles tp ON tp.id = c.tax_profile_id AND NOT tp.is_deleted
                WHERE b.id = :b AND NOT b.is_deleted
                """).bindparams(b=branch_id))).first()
    if row is None:
        return None
    return TaxProfile(
        name=row[0],
        vat_rate=Decimal(row[1]),
        medicine_vat_rate=Decimal(row[2]) if row[2] is not None else None,
        einvoice_system=row[3],
    )


def rate_for(profile: TaxProfile | None, *, is_medicine: bool) -> Decimal:
    """VAT rate for a line. No profile -> 0. A medicine follows medicine_vat_rate
    when the profile sets one, else 0 (exempt — the Egyptian default where the
    column is NULL). Non-medicine SKUs use the standard vat_rate."""
    if profile is None:
        return Decimal(0)
    if is_medicine:
        return profile.medicine_vat_rate if profile.medicine_vat_rate is not None else Decimal(0)
    return profile.vat_rate


def split_inclusive(gross: Decimal, rate: Decimal) -> tuple[Decimal, Decimal]:
    """Split a VAT-INCLUSIVE gross amount into (net, vat) at `rate` percent.
    vat = gross * rate / (100 + rate), rounded to cents; net = gross - vat.
    rate <= 0 -> the whole amount is net and vat is zero (exempt)."""
    gross = gross.quantize(_CENTS, rounding=ROUND_HALF_UP)
    if rate <= 0:
        return gross, Decimal("0.00")
    vat = (gross * rate / (_HUNDRED + rate)).quantize(_CENTS, rounding=ROUND_HALF_UP)
    return (gross - vat), vat


# ---------------------------------------------------------------------------
# THE ONE TAX FUNCTION (plan ٣.١ / ٣.٣ / ٣.٩)
# ---------------------------------------------------------------------------
#
# The same question had three answers in this tree: the Z report summed
# `invoices.tax_amount` for a day, the inspection bundle summed the same column for
# a period and did not know returns existed, and the receipt printed its own
# breakdown by rate. Three computations agree only by luck, and a pharmacy files
# ONE number with the Tax Authority.
#
# So there is one function. Everything below reads the per-line snapshot the sale
# already writes (`invoice_items.tax_rate` / `tax_amount`, `return_items` the same),
# which is the only place the rate that was actually charged is recorded. A header
# total is the sum of its lines by construction, so the three callers cannot drift:
# the Z asks for one day, the bundle for a period, the receipt for one invoice.
#
# Returns are their own component rather than a subtraction folded into sales: a
# month with a credit note must print a returns line, not a net figure that hides
# that a return happened (plan ٣.٣).


@dataclass(frozen=True)
class RateTotal:
    """One VAT rate's share of a period, sales and returns kept apart."""

    rate: Decimal
    sales_net: Decimal
    sales_vat: Decimal
    returns_net: Decimal
    returns_vat: Decimal

    @property
    def net_vat(self) -> Decimal:
        return self.sales_vat - self.returns_vat


@dataclass(frozen=True)
class VatTotals:
    """The period's (or the invoice's) VAT, from one place.

    `net_vat` is output VAT less the VAT on returns — the figure the Z prints.
    `input_vat` is what the period's received purchase orders recorded, which is
    zero on every order written before input VAT was captured (plan ٥.٧); it is
    returned as its own number so a reader can see it is zero rather than assume it was netted away.
    """

    sales_net: Decimal
    sales_vat: Decimal
    returns_net: Decimal
    returns_vat: Decimal
    input_vat: Decimal
    by_rate: tuple[RateTotal, ...]
    standard_rate: Decimal | None
    medicine_rate: Decimal | None

    @property
    def net_vat(self) -> Decimal:
        return self.sales_vat - self.returns_vat

    @property
    def net_due(self) -> Decimal:
        return self.net_vat - self.input_vat

    def rate_class(self, rate: Decimal) -> str:
        """What the settings call this rate: medicine, standard, or neither.

        The class is read from the branch's tax profile, never assumed: a branch
        that charges 14% on medicines too has no medicine rate, and a rate that
        matches neither column is a rate somebody typed on a line — named as
        `other` rather than guessed into one of the two.
        """
        if self.medicine_rate is not None and rate == self.medicine_rate:
            return "medicine"
        if self.standard_rate is not None and rate == self.standard_rate:
            return "standard"
        if rate == 0:
            return "exempt"
        return "other"


# TWO STATEMENTS, NOT ONE WITH A HOLE IN IT (30 Dec 2026). This was a single literal with a
# `{scope}` placeholder filled by `.format()`, and the scope it filled was itself built from
# literals - so nothing was injected and the query was safe. But a scan cannot tell a literal
# fragment from a runtime value, and the rule it enforces ("runtime values reach SQL only as
# bound params") is worth more than this query's brevity: the shape that is safe by inspection is
# the shape that stays safe when someone later puts a column name in that hole. The two scopes are
# written out, and the caller picks one by name.
_SALES_BY_RATE_BY_INVOICE = """
SELECT ii.tax_rate,
       COALESCE(SUM(ii.line_total - ii.tax_amount), 0) AS net,
       COALESCE(SUM(ii.tax_amount), 0) AS vat
FROM invoice_items ii
JOIN invoices i ON i.id = ii.invoice_id
WHERE i.branch_id = :b AND i.id = :i AND NOT i.is_deleted AND NOT ii.is_deleted
GROUP BY ii.tax_rate
ORDER BY ii.tax_rate
"""

_SALES_BY_RATE_BY_RANGE = """
SELECT ii.tax_rate,
       COALESCE(SUM(ii.line_total - ii.tax_amount), 0) AS net,
       COALESCE(SUM(ii.tax_amount), 0) AS vat
FROM invoice_items ii
JOIN invoices i ON i.id = ii.invoice_id
WHERE i.branch_id = :b AND NOT i.is_deleted AND i.status = 'completed'
  AND NOT ii.is_deleted AND i.business_day BETWEEN :f AND :t
GROUP BY ii.tax_rate
ORDER BY ii.tax_rate
"""

_RETURNS_BY_RATE = """
SELECT ri.tax_rate,
       COALESCE(SUM(ri.line_total - ri.tax_amount), 0) AS net,
       COALESCE(SUM(ri.tax_amount), 0) AS vat
FROM return_items ri
JOIN returns r ON r.id = ri.return_id
WHERE r.branch_id = :b AND NOT r.is_deleted AND NOT ri.is_deleted
  AND r.business_day BETWEEN :f AND :t
GROUP BY ri.tax_rate
ORDER BY ri.tax_rate
"""

_INPUT_VAT = """
SELECT COALESCE(SUM(tax_amount), 0)
FROM purchase_orders
WHERE branch_id = :b AND NOT is_deleted
  AND status IN ('received', 'partially_received')
  AND order_date BETWEEN :f AND :t
"""


async def vat_totals(
    session: AsyncSession,
    *,
    branch_id: uuid.UUID,
    date_from: object | None = None,
    date_to: object | None = None,
    invoice_id: uuid.UUID | None = None,
    with_purchases: bool = False,
) -> VatTotals:
    """The VAT for one day, one period, or one invoice — computed once.
    Exactly one of the two scopes is used:
         * `invoice_id` — that invoice's own lines (the receipt's breakdown);
         * `date_from`/`date_to` — every completed invoice and every credit note whose
           `business_day` falls in the range (the Z report, the inspection bundle).

       `business_day` and not `created_at`: a sale rung up at 00:30 belongs to the
       shift it was rung up in, and that is the day the report filed it under.
    """
    if invoice_id is not None:
        sales_statement = _SALES_BY_RATE_BY_INVOICE
        params: dict[str, object] = {"b": branch_id, "i": invoice_id}
    elif date_from is not None and date_to is not None:
        sales_statement = _SALES_BY_RATE_BY_RANGE
        params = {"b": branch_id, "f": date_from, "t": date_to}
    else:
        raise ValueError("vat_totals needs an invoice_id or a date range")

    sales_rows = (await session.execute(text(sales_statement), params)).all()
    sales_by_rate = {
        Decimal(str(r[0])): (Decimal(str(r[1])), Decimal(str(r[2]))) for r in sales_rows
    }

    returns_by_rate: dict[Decimal, tuple[Decimal, Decimal]] = {}
    input_vat = Decimal("0.00")
    if invoice_id is None:
        returns_rows = (
            await session.execute(
                text(_RETURNS_BY_RATE), {"b": branch_id, "f": date_from, "t": date_to}
            )
        ).all()
        returns_by_rate = {
            Decimal(str(r[0])): (Decimal(str(r[1])), Decimal(str(r[2]))) for r in returns_rows
        }
        if with_purchases:
            input_vat = Decimal(
                str(
                    (
                        await session.execute(
                            text(_INPUT_VAT), {"b": branch_id, "f": date_from, "t": date_to}
                        )
                    ).scalar_one()
                )
            )

    rates = sorted(set(sales_by_rate) | set(returns_by_rate))
    by_rate = tuple(
        RateTotal(
            rate=rate,
            sales_net=sales_by_rate.get(rate, (Decimal("0.00"), Decimal("0.00")))[0],
            sales_vat=sales_by_rate.get(rate, (Decimal("0.00"), Decimal("0.00")))[1],
            returns_net=returns_by_rate.get(rate, (Decimal("0.00"), Decimal("0.00")))[0],
            returns_vat=returns_by_rate.get(rate, (Decimal("0.00"), Decimal("0.00")))[1],
        )
        for rate in rates
    )

    profile = await resolve_for_branch(session, branch_id)
    return VatTotals(
        sales_net=sum((b.sales_net for b in by_rate), Decimal("0.00")),
        sales_vat=sum((b.sales_vat for b in by_rate), Decimal("0.00")),
        returns_net=sum((b.returns_net for b in by_rate), Decimal("0.00")),
        returns_vat=sum((b.returns_vat for b in by_rate), Decimal("0.00")),
        input_vat=input_vat,
        by_rate=by_rate,
        standard_rate=profile.vat_rate if profile is not None else None,
        medicine_rate=profile.medicine_vat_rate if profile is not None else None,
    )
