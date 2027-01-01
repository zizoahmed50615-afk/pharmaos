"""F-10 — the folder a tax inspector asks for, in one request.

An inspection is a period, a register of what was sold with the VAT on it, a
register of what was bought with the VAT on it, and the difference. Today that
means exporting several screens, renaming files and hoping the totals agree; the
person who has to produce it is the owner, standing next to an inspector.
 What this builds is one zip:

    manifest.json      the period, the branch, every file with its sha256 and row
                       count, and the VAT totals themselves
    sales_register.csv one row per completed invoice
    purchases_register.csv  one row per purchase order received in the period
    vat_summary.csv    output VAT, input VAT, net
    README.txt         what each file is, in Arabic and English

The hashes are the point of the manifest: an inspector (or the owner, months
later) can tell whether a CSV was edited after the fact. The bundle is read-only
and re-derivable — running it again for the same period must produce the same
numbers, which is what the test pins.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import uuid
import zipfile
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.services import tax_service

_CSV_HEADERS = {
    "sales_register.csv": [
        "invoice_number",
        "invoice_date",
        "status",
        "currency",
        "subtotal",
        "discount",
        "vat",
        "total",
    ],
    "purchases_register.csv": [
        "po_number",
        "order_date",
        "supplier",
        "status",
        "currency",
        "subtotal",
        "vat",
        "total",
    ],
    "returns_register.csv": [
        "return_number",
        "return_date",
        "original_invoice_number",
        "refund_method",
        "currency",
        "subtotal",
        "vat",
        "total",
    ],
    "vat_by_rate.csv": [
        "rate",
        "rate_class",
        "sales_net",
        "sales_vat",
        "returns_net",
        "returns_vat",
        "net_vat",
    ],
    "settlements_register.csv": [
        "settlement_number",
        "business_day",
        "invoice_number",
        "reason",
        "subtotal",
        "vat",
        "total",
    ],
    "vat_summary.csv": ["line", "amount", "currency"],
}

_README = """PharmaOS — tax inspection bundle / حزمة تفتيش الضرائب

Period / الفترة: {date_from} → {date_to}
Branch / الفرع: {branch}
Generated / وقت الإنشاء: {generated_at}

Files / الملفات
  sales_register.csv      كل فاتورة بيع مكتملة في الفترة: الصافي، الضريبة، الإجمالي.
  returns_register.csv    كل إشعار دائن (مرتجع) في الفترة: بند المرتجعات، لا رقم صافٍ.
  purchases_register.csv  أوامر الشراء المستلمة في الفترة، بنفس التفصيل.
  vat_by_rate.csv         الضريبة لكل نسبة على حدة، والنسبة مسماة من إعدادات الفرع.
  settlements_register.csv  مستندات تسوية: كل تغيير في يوم أُعلن بعد إغلاقه، برقمه.
  vat_summary.csv         ضريبة المخرجات، ضريبة المرتجعات، ضريبة المدخلات، والصافي.
  manifest.json           بصمة SHA-256 لكل ملف وعدد سطوره، والإجماليات.

كل ملف بصمته في manifest.json. لو أي ملف اتغيّر بعد التصدير، البصمة مش هتطابق.
Every file's SHA-256 is in manifest.json: if a file was edited after export, the
hash will not match.
"""


def _money(value: Decimal | None) -> str:
    return f"{(value or Decimal('0')):.2f}"


def _csv_bytes(rows: list[list[str]], header: list[str]) -> bytes:
    buffer = io.StringIO()
    # Excel opens a UTF-8 CSV as mojibake without the BOM; an inspector will open
    # this in Excel. The Arabic supplier names are in there.
    buffer.write("\ufeff")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


async def build_bundle(
    session: AsyncSession, *, branch_id: uuid.UUID, date_from: dt.date, date_to: dt.date
) -> tuple[bytes, str]:
    """Return (zip bytes, filename). Read-only: nothing is written to the database."""
    if date_to < date_from:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, 422, message="date_to must not precede date_from."
        )
    branch = (
        await session.execute(
            text("SELECT name, currency_code FROM branches WHERE id = :b AND NOT is_deleted"),
            {"b": branch_id},
        )
    ).one_or_none()
    if branch is None:
        raise ApiError(ErrorCode.VALIDATION_FAILED, 422, message="Unknown branch.")
    branch_name, currency = str(branch[0]), str(branch[1])

    # THE PERIOD IS THE BUSINESS DAY (plan ٣.٢). This register used to filter on
    # `created_at::date`, so a sale rung up at 00:30 of yesterday's shift landed on today
    # here and on yesterday in every report the owner reads - the same invoice on two
    # days. `business_day` is the day recorded on the document when it was issued, and it
    # is the only day this bundle knows.
    sales = (
        await session.execute(
            text("""
                SELECT invoice_number, business_day AS invoice_date, status,
                       currency_code, subtotal, discount_amount, tax_amount, total
                FROM invoices
                WHERE branch_id = :b AND NOT is_deleted
                  AND status = 'completed'
                  AND business_day BETWEEN :f AND :t
                ORDER BY invoice_date, invoice_number
                """),
            {"b": branch_id, "f": date_from, "t": date_to},
        )
    ).all()

    # RETURNS ARE THEIR OWN REGISTER, NOT A SUBTRACTION (plan ٣.٣). The bundle knew only
    # invoices, so a month with a credit note exported the sale and the return not at all,
    # and the VAT on the return was reported nowhere the inspector could see it.
    returns = (
        await session.execute(
            text("""
                SELECT r.return_number, r.business_day AS return_date, i.invoice_number,
                       r.refund_method, r.currency_code, r.subtotal, r.tax_amount, r.total
                FROM returns r
                JOIN invoices i ON i.id = r.original_invoice_id
                WHERE r.branch_id = :b AND NOT r.is_deleted
                  AND r.business_day BETWEEN :f AND :t
                ORDER BY return_date, r.return_number
                """),
            {"b": branch_id, "f": date_from, "t": date_to},
        )
    ).all()

    purchases = (
        await session.execute(
            text("""
                SELECT po.po_number, po.order_date, COALESCE(s.name, '') AS supplier,
                       po.status, po.currency_code, po.subtotal, po.tax_amount, po.total
                FROM purchase_orders po
                LEFT JOIN suppliers s ON s.id = po.supplier_id
                WHERE po.branch_id = :b AND NOT po.is_deleted
                  AND po.status IN ('received', 'partially_received')
                  AND po.order_date BETWEEN :f AND :t
                ORDER BY po.order_date, po.po_number
                """),
            {"b": branch_id, "f": date_from, "t": date_to},
        )
    ).all()

    # A DAY THAT CHANGED AFTER IT CLOSED SAYS SO HERE (plan ٣.٤/٣.٥). A cancellation issued
    # after its drawer was counted is a numbered settlement on the day it cancels; without
    # this register the period's VAT would simply be smaller than the one that was filed.
    settlements = (
        await session.execute(
            text("""
                SELECT c.settlement_number, c.business_day, i.invoice_number,
                       c.reason, c.subtotal, c.tax_amount, c.total
                FROM invoice_cancellations c
                JOIN invoices i ON i.id = c.invoice_id
                WHERE c.branch_id = :b AND NOT c.is_deleted
                  AND c.settlement_number IS NOT NULL
                  AND c.business_day BETWEEN :f AND :t
                ORDER BY c.business_day, c.settlement_number
                """),
            {"b": branch_id, "f": date_from, "t": date_to},
        )
    ).all()

    # ONE TAX FUNCTION (plan ٣.١): the same call the Z report makes for one day and the
    # receipt makes for one invoice, asked here for the period.
    vat = await tax_service.vat_totals(
        session, branch_id=branch_id, date_from=date_from, date_to=date_to, with_purchases=True
    )
    output_vat = vat.sales_vat
    returns_vat = vat.returns_vat
    net_output_vat = vat.net_vat
    input_vat = vat.input_vat
    # Both negative: a settlement is a reduction of the day it names (see cashier_service).
    settlements_vat = -sum((Decimal(str(row[5])) for row in settlements), Decimal("0.00"))
    settlements_total = -sum((Decimal(str(row[6])) for row in settlements), Decimal("0.00"))
    net_vat = net_output_vat - input_vat

    files: dict[str, bytes] = {
        "sales_register.csv": _csv_bytes(
            [
                [
                    str(row[0]),
                    str(row[1]),
                    str(row[2]),
                    str(row[3]),
                    _money(row[4]),
                    _money(row[5]),
                    _money(row[6]),
                    _money(row[7]),
                ]
                for row in sales
            ],
            _CSV_HEADERS["sales_register.csv"],
        ),
        "returns_register.csv": _csv_bytes(
            [
                [
                    str(row[0]),
                    str(row[1]),
                    str(row[2]),
                    str(row[3]),
                    str(row[4]),
                    _money(row[5]),
                    _money(row[6]),
                    _money(row[7]),
                ]
                for row in returns
            ],
            _CSV_HEADERS["returns_register.csv"],
        ),
        "purchases_register.csv": _csv_bytes(
            [
                [
                    str(row[0]),
                    row[1].isoformat(),
                    str(row[2]),
                    str(row[3]),
                    str(row[4]),
                    _money(row[5]),
                    _money(row[6]),
                    _money(row[7]),
                ]
                for row in purchases
            ],
            _CSV_HEADERS["purchases_register.csv"],
        ),
        # THE RATES, SEPARATED (plan ٣.٩): a line per rate, each named from the branch's own
        # tax profile, so an inspector reading two rates sees two numbers instead of a total
        # that adds a 14% line to an exempt one.
        "vat_by_rate.csv": _csv_bytes(
            [
                [
                    _money(bucket.rate),
                    vat.rate_class(bucket.rate),
                    _money(bucket.sales_net),
                    _money(bucket.sales_vat),
                    _money(bucket.returns_net),
                    _money(bucket.returns_vat),
                    _money(bucket.net_vat),
                ]
                for bucket in vat.by_rate
            ],
            _CSV_HEADERS["vat_by_rate.csv"],
        ),
        "settlements_register.csv": _csv_bytes(
            [
                [
                    str(row[0]),
                    str(row[1]),
                    str(row[2]),
                    str(row[3]),
                    _money(row[4]),
                    _money(row[5]),
                    _money(row[6]),
                ]
                for row in settlements
            ],
            _CSV_HEADERS["settlements_register.csv"],
        ),
        "vat_summary.csv": _csv_bytes(
            [
                ["output_vat", _money(output_vat), currency],
                ["returns_vat", _money(returns_vat), currency],
                ["net_output_vat", _money(net_output_vat), currency],
                ["input_vat", _money(input_vat), currency],
                ["net_vat", _money(net_vat), currency],
                ["settlements_vat", _money(settlements_vat), currency],
                ["settlements_total", _money(settlements_total), currency],
                ["invoices", str(len(sales)), currency],
                ["returns", str(len(returns)), currency],
                ["purchase_orders", str(len(purchases)), currency],
            ],
            _CSV_HEADERS["vat_summary.csv"],
        ),
    }

    generated_at = dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat()
    manifest = {
        "product": "PharmaOS",
        "kind": "tax_inspection_bundle",
        "branch": {"id": str(branch_id), "name": branch_name, "currency": currency},
        "period": {"from": date_from.isoformat(), "to": date_to.isoformat()},
        "generated_at": generated_at,
        "rates": {
            "standard": _money(vat.standard_rate) if vat.standard_rate is not None else None,
            "medicine": _money(vat.medicine_rate) if vat.medicine_rate is not None else None,
        },
        "totals": {
            "output_vat": _money(output_vat),
            "returns_vat": _money(returns_vat),
            "net_output_vat": _money(net_output_vat),
            "input_vat": _money(input_vat),
            "net_vat": _money(net_vat),
            "settlements_vat": _money(settlements_vat),
            "settlements_total": _money(settlements_total),
            "invoices": len(sales),
            "returns": len(returns),
            "purchase_orders": len(purchases),
        },
        "vat_by_rate": [
            {
                "rate": _money(bucket.rate),
                "rate_class": vat.rate_class(bucket.rate),
                "sales_net": _money(bucket.sales_net),
                "sales_vat": _money(bucket.sales_vat),
                "returns_net": _money(bucket.returns_net),
                "returns_vat": _money(bucket.returns_vat),
                "net_vat": _money(bucket.net_vat),
            }
            for bucket in vat.by_rate
        ],
        "files": [
            {
                "name": name,
                "bytes": len(content),
                "rows": max(content.decode("utf-8-sig").count("\r\n") - 1, 0),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            for name, content in files.items()
        ],
    }
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    files["README.txt"] = _README.format(
        date_from=date_from.isoformat(),
        date_to=date_to.isoformat(),
        branch=branch_name,
        generated_at=generated_at,
    ).encode("utf-8")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
    filename = f"tax-bundle_{date_from.isoformat()}_{date_to.isoformat()}.zip"
    return buffer.getvalue(), filename
