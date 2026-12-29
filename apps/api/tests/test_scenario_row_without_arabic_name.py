"""T4 — a catalogue row with no Arabic name is held with its reason, not imported blank.

Until now only the predicate was tested (`_unsellable_reason` called directly), and a
predicate test cannot notice the importer no longer calling it. This walks the real
import: one file, two rows, one of them with an empty Arabic name.

What is asserted is what the importer DOES today: the row is held in
`catalog_quarantine` with reason `no_arabic_name` and its source row number, it is
absent from `medications` so the pharmacist cannot sell a nameless product, and the
good row beside it in the same file still imports — the hold is per row, not per file.
"""

import uuid
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services.seed_service import seed_catalog

HEADER = (
    "commercial_name_en,commercial_name_ar,scientific_name,manufacturer,drug_class,route,price_egp"
)


async def test_a_row_with_no_arabic_name_is_held_with_its_reason(
    tmp_path: Path, db_session: AsyncSession
) -> None:
    marker = uuid.uuid4().hex[:6].upper()
    held_name = f"NOARABIC {marker}"
    good_name = f"WITHARABIC {marker}"
    path = tmp_path / "seed.csv"
    path.write_text(
        "\n".join(
            [
                HEADER,
                f"{held_name},,PARACETAMOL,HIKMA,ANALGESIC,ORAL.SOLID,12.50",
                f"{good_name},له اسم عربي,PARACETAMOL,HIKMA,ANALGESIC,ORAL.SOLID,12.50",
            ]
        ),
        encoding="utf-8",
    )

    report = await seed_catalog(db_session, file_path=path, price_source="seed")

    assert report.held == 1, "the row with no Arabic name was not held"
    assert report.created == 1, "the row beside it should still have imported"

    quarantined = (
        await db_session.execute(
            text(
                "SELECT reason_code, source_row, trade_name_ar FROM catalog_quarantine"
                " WHERE trade_name_en = :n"
            ).bindparams(n=held_name)
        )
    ).all()
    assert len(quarantined) == 1, "the held row is not in the review queue"
    reason_code, source_row, trade_name_ar = quarantined[0]
    assert reason_code == "no_arabic_name"
    assert source_row == 2  # header is line 1; this is the row the pharmacist must fix
    assert trade_name_ar is None

    # Not sellable and not searchable by name: the row must not be in the catalogue.
    in_catalog = (
        await db_session.execute(
            text("SELECT COUNT(*) FROM medications WHERE trade_name = :n").bindparams(n=held_name)
        )
    ).scalar_one()
    assert in_catalog == 0, "a row with no Arabic name reached the catalogue"

    # The row beside it imported, with its Arabic name, so the hold was per row.
    good = (
        await db_session.execute(
            text("SELECT trade_name_ar FROM medications WHERE trade_name = :n").bindparams(
                n=good_name
            )
        )
    ).scalar_one()
    assert good == "له اسم عربي"
