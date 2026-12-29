"""A medicine the file spells two ways is one medicine, and nothing else is.

His workbook spells 25 products two ways (ة/ه, ى/ي, أ/ا, Latin case, and the
spaces between words). The duplicate-name key is strip + casefold, so it does not
see any of that, and before this the second row became a second product: two rows
a pharmacist has to choose between, reading the same.

The rule is narrow on purpose. A fold is not an identity - two different items
can share one - so the fold is only ever used INSIDE the file being imported:
a row joins a medicine that another row of the same file already placed. The
catalogue is not consulted for a merge. An importer that attaches a row to a
medicine it did not create is the one failure nobody notices until the stock does
not match the shelf, and his file is 33,374 rows.

What the catalogue IS asked, once a row has been created as its own product, is
whether a medicine with the same key is already there - and if so the pair goes
to the review queue rather than being merged or dropped. A merge is not a
question; a pair that was not merged is.

TWO RULES THIS FILE FOLLOWS, both learned the hard way on this suite:

* every product name carries a token unique to the run. The QA database is shared
  with the rest of the suite and survives between runs, and the importer links to
  a medicine whose name_key already exists - strip plus casefold - so a fixed
  name here is a leftover there, waiting to be found. The first version of these
  tests used fixed names, and the first row of every test linked to a medicine an
  earlier run had made: created 0, linked 1, every assertion downstream measuring
  a stranger. The token is letters only, because the digit runs of the name are
  part of the key these tests exist to prove.
* every assertion is scoped to the products this test made. A count over a whole
  table measures every other test as well, and passes or fails for reasons that
  have nothing to do with the code under test.

Every test also asserts the counters, not only the rows: created == 0 while
would_create > 0 is impossible in a correct importer, and it is what a row being
linked when it should have been created looks like.
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select, text

from pharmaos_api.models import CatalogImportJob, Medication, User
from pharmaos_api.services import pilot_import as pi

SWITCH = dt.date(2026, 12, 17)

#: The token of the test currently running: six letters, fresh per test.
#:
#: Letters and not hex digits, because the digit runs of a name are part of the
#: spelling key these tests exist to prove, and a token with digits in it would
#: quietly change what the test is measuring ("Ventolin Inhaler 100mcg a3f9b1"
#: carries 3, 9 and 1 as strength candidates). Ten hex digits map onto ten
#: letters, so the translation is one for one and cannot raise.
#:
#: Fresh per test and not per module, because several tests use the same base
#: name: a module-wide token would let one test find the previous test's medicine
#: through name_key, which is the leak this file exists to close.
_TOKEN = {"value": ""}
_HEX_TO_LETTERS = str.maketrans("0123456789", "abcdefghij")


def _new_token() -> str:
    return uuid.uuid4().hex[:6].translate(_HEX_TO_LETTERS)


@pytest.fixture(autouse=True)
def _fresh_token():  # type: ignore[no-untyped-def]
    _TOKEN["value"] = _new_token()
    yield


def _tag(name: str) -> str:
    """A product name nothing else in the database can collide with."""
    return f"{name} {_TOKEN['value']}"


@pytest.fixture
async def importer(db_session, seeded_user):  # type: ignore[no-untyped-def]
    user = await db_session.get(User, uuid.UUID(seeded_user["id"]))
    row = (
        await db_session.execute(
            text(
                "INSERT INTO branches (name, country_code, currency_code) "
                "VALUES (:n, 'EG', 'EGP') RETURNING id"
            ).bindparams(n=f"فرع {uuid.uuid4().hex[:6]}")
        )
    ).scalar_one()
    await db_session.commit()
    return {"user": user, "branch_id": row}


async def _job(session):  # type: ignore[no-untyped-def]
    """A finished import job per import pass.

    One job cannot carry two passes: the opening-pass lock refuses the second
    ("Opening pass is already locked"), which is the switch-day rule and not
    something a test should work around.
    """
    job = CatalogImportJob(
        file_name="pilot.xlsx",
        stored_path=f"imports/{uuid.uuid4().hex}.xlsx",
        file_sha256=pi.file_fingerprint(uuid.uuid4().bytes),
        status="succeeded",
        finished_at=dt.datetime.now(dt.UTC),
    )
    session.add(job)
    await session.commit()
    return job


#: Barcodes are unique across the whole table, so a literal here is a barcode
#: another run already owns: the importer then refuses to steal it, stores
#: nothing, and the test measures an empty shelf. The seed is per run; the last
#: four digits keep the values inside one run distinct.
_BARCODE_SEED = uuid.uuid4().int % 10**6


def _barcode(n: int) -> str:
    """A 13-digit barcode nothing else in the database can own."""
    return f"622{_BARCODE_SEED:06d}{n:04d}"


def _row(
    row_number: int,
    name: str,
    arabic: str | None,
    *,
    barcode: str = "",
    cost: str = "50",
) -> tuple[int, dict[str, object]]:
    return (
        row_number,
        {
            "trade_name_en": name,
            "trade_name_ar": arabic,
            "gtin": barcode,
            "quantity": "10",
            "purchase_price": cost,
            "batch_number": f"B-{row_number}",
            "expiry_date": dt.datetime(2028, 12, 31),
        },
    )


async def _import(session, env, rows):  # type: ignore[no-untyped-def]
    job = await _job(session)
    totals = await pi.apply_import(
        session,
        actor=env["user"],
        branch_id=env["branch_id"],
        rows=rows,
        mapping=pi.PHARMAOS_WORKBOOK_V1,
        import_job_id=job.id,
        today=SWITCH,
    )
    await session.commit()
    return totals


async def _aliases(session, medication_id):  # type: ignore[no-untyped-def]
    return list(
        (
            await session.execute(
                text(
                    "SELECT alias FROM medication_name_aliases "
                    "WHERE medication_id = :m AND NOT is_deleted ORDER BY created_at"
                ).bindparams(m=medication_id)
            )
        ).scalars()
    )


async def _candidates(session, trade_names):  # type: ignore[no-untyped-def]
    """The duplicate candidates whose created product is one of these names."""
    return list(
        (
            await session.execute(
                text(
                    "SELECT reason_code, status, source_row, payload ->> 'fold' AS fold,"
                    " payload ->> 'medication_id' AS medication_id,"
                    " payload ->> 'existing_medication_id' AS existing_id"
                    " FROM catalog_quarantine"
                    " WHERE reason_code = 'possible_duplicate_spelling' AND NOT is_deleted"
                    "   AND payload ->> 'medication_id' IN ("
                    "       SELECT id::text FROM medications WHERE trade_name = ANY(:names))"
                ).bindparams(names=list(trade_names))
            )
        ).mappings()
    )


async def _barcodes_for(session, trade_names):  # type: ignore[no-untyped-def]
    return (
        await session.execute(
            text(
                "SELECT count(*) FROM medication_barcodes b"
                " JOIN medications m ON m.id = b.medication_id"
                " WHERE NOT b.is_deleted AND m.trade_name = ANY(:names)"
            ).bindparams(names=list(trade_names))
        )
    ).scalar_one()


async def test_two_spellings_in_one_file_become_one_product_and_one_alias(
    db_session, importer
) -> None:
    first = _tag("سيكم بيبى كالم 10 أكياس")
    second = _tag("سيكم بيبي كالم 10 اكياس")
    rows = [
        _row(2, first, first, barcode=_barcode(1)),
        _row(3, second, second, barcode=_barcode(2)),
    ]

    totals = await _import(db_session, importer, rows)

    assert (totals.created, totals.linked) == (1, 1), (
        f"one medicine and one linked spelling; got created={totals.created} "
        f"linked={totals.linked}"
    )
    products = (
        (
            await db_session.execute(
                select(Medication).where(Medication.trade_name.in_([first, second]))
            )
        )
        .scalars()
        .all()
    )
    assert len(products) == 1, (
        f"the second spelling must not become a second product; found "
        f"{[p.trade_name for p in products]}"
    )
    assert await _aliases(db_session, products[0].id) == [
        second
    ], "the spelling the file used is kept, once, against the medicine it belongs to"


async def test_a_row_is_never_linked_to_a_medicine_this_file_did_not_place(
    db_session, importer
) -> None:
    """The guard that was missing: the fold is not an identity.

    A medicine with this Arabic name and these digits is already in the
    catalogue, from an earlier import: the inhaler. This file's row is a
    different product - the evohaler - that the same pharmacy also spells
    فنتولين بخاخ. The first version of this patch compared the fold against the
    whole catalogue and linked it, so the second product was never created and
    the first one quietly owned its stock.
    """
    arabic = _tag("فنتولين بخاخ")
    inhaler = _tag("Ventolin Inhaler 100mcg")
    evohaler = _tag("Ventolin Evohaler 100mcg")
    await _import(db_session, importer, [_row(2, inhaler, arabic, barcode=_barcode(3))])

    totals = await _import(db_session, importer, [_row(2, evohaler, arabic, barcode=_barcode(4))])

    assert (totals.created, totals.linked) == (1, 0), (
        "a row the file did not place must be created, never attached to a "
        f"medicine that was already in the catalogue; got created={totals.created} "
        f"linked={totals.linked}"
    )
    count = (
        await db_session.execute(
            text("SELECT count(*) FROM medications WHERE trade_name = ANY(:names)").bindparams(
                names=[inhaler, evohaler]
            )
        )
    ).scalar_one()
    assert count == 2, f"both products must exist after the import; found {count}"


async def test_his_file_shape_placeholder_barcode_and_no_barcode_are_created(
    db_session, importer
) -> None:
    """The two shapes his file is full of, against a catalogue that already holds
    a medicine with the same Arabic name: neither row may be linked.

    Both new rows carry the same Arabic name as the box already in the
    catalogue, and as each other; what separates them is the pack, which is the
    only place the difference is written. Without the digit guard the fold alone
    would merge all three into one medicine.
    """
    arabic = _tag("فنتولين بخاخ")
    box = _tag("Ventolin Inhaler 100mcg")
    dose200 = _tag("Ventolin Inhaler 200 dose")
    dose60 = _tag("Ventolin Inhaler 60 dose")
    await _import(db_session, importer, [_row(2, box, arabic, barcode=_barcode(5))])

    rows = [
        # the 8-digit placeholder the file uses for "no barcode"
        _row(2, dose200, arabic, barcode="12345678"),
        # nothing in the barcode column at all
        _row(3, dose60, arabic, barcode=""),
    ]
    totals = await _import(db_session, importer, rows)

    assert (totals.created, totals.linked) == (
        2,
        0,
    ), f"both rows must be created; got created={totals.created} linked={totals.linked}"
    stored = await _barcodes_for(db_session, [box, dose200, dose60])
    assert stored == 1, (
        "only the real barcode of the first import is stored; the placeholder and "
        f"the empty cell store nothing. Found {stored} barcodes for these products."
    )


async def test_a_row_with_no_arabic_name_is_not_grouped(db_session, importer) -> None:
    names = [_tag("Zincovit 30 tab"), _tag("Brufen 600 30 tab")]
    rows = [
        _row(2, names[0], None, barcode=_barcode(6)),
        _row(3, names[1], None, barcode=_barcode(7)),
    ]
    totals = await _import(db_session, importer, rows)

    assert (totals.created, totals.linked) == (
        2,
        0,
    ), f"two products, neither grouped; got created={totals.created} linked={totals.linked}"
    aliases = (
        await db_session.execute(
            text(
                "SELECT count(*) FROM medication_name_aliases a"
                " JOIN medications m ON m.id = a.medication_id"
                " WHERE NOT a.is_deleted AND m.trade_name = ANY(:names)"
            ).bindparams(names=names)
        )
    ).scalar_one()
    assert aliases == 0, f"no Arabic name means no key, and no key means no alias; found {aliases}"


async def test_a_short_arabic_name_is_not_a_key(db_session, importer) -> None:
    """Two different products whose Arabic names are both three characters must
    not be merged: a short name folds onto unrelated short names.

    The Arabic name is deliberately NOT tagged here - tagging it would make it
    longer than the guard's floor and the test would stop testing the guard.
    """
    rows = [
        _row(2, _tag("Product A 5 ml"), "سسس", barcode=_barcode(8)),
        _row(3, _tag("Product B 5 ml"), "سسس", barcode=_barcode(9)),
    ]
    totals = await _import(db_session, importer, rows)

    assert (totals.created, totals.linked) == (2, 0), (
        "a three-character Arabic name is not a key, so nothing merges; got "
        f"created={totals.created} linked={totals.linked}"
    )


async def test_a_pair_that_was_not_merged_is_queued_for_a_person(db_session, importer) -> None:
    """The price of the conservative rule, paid in visibility.

    The evohaler is a different product from the inhaler, so the importer creates
    it. Its Arabic name folds onto the inhaler already in the catalogue and the
    digits agree, so the pair goes to the review queue: both products, the fold,
    the row. Nothing is attached and the import is not blocked.
    """
    arabic = _tag("فنتولين بخاخ")
    inhaler = _tag("Ventolin Inhaler 100mcg")
    evohaler = _tag("Ventolin Evohaler 100mcg")
    await _import(db_session, importer, [_row(2, inhaler, arabic, barcode=_barcode(10))])
    totals = await _import(db_session, importer, [_row(2, evohaler, arabic, barcode=_barcode(11))])
    assert (totals.created, totals.linked) == (
        1,
        0,
    ), f"the evohaler is its own product; got created={totals.created} linked={totals.linked}"

    rows = await _candidates(db_session, [evohaler])
    assert len(rows) == 1, f"the pair the key matched must be queued exactly once; got {len(rows)}"
    row = rows[0]
    assert (row["status"], row["source_row"]) == ("quarantined", 2), (
        f"the candidate must be waiting, from the row that made it; got "
        f"{row['status']} from row {row['source_row']}"
    )
    assert row["medication_id"] != row["existing_id"], "the two sides of the pair are two products"

    names = (
        (
            await db_session.execute(
                text(
                    "SELECT trade_name FROM medications"
                    " WHERE id IN (CAST(:a AS uuid), CAST(:b AS uuid)) ORDER BY trade_name"
                ).bindparams(a=row["medication_id"], b=row["existing_id"])
            )
        )
        .scalars()
        .all()
    )
    assert list(names) == [
        evohaler,
        inhaler,
    ], f"the candidate must name the two products; got {list(names)}"


async def test_re_importing_the_same_file_does_not_queue_a_second_candidate(
    db_session, importer
) -> None:
    """The second run links the row by name_key instead of creating it, so the
    pair is not re-derived; the unique index on the pair is the belt to that
    brace, because a pair is the identity of the candidate and not of the run."""
    arabic = _tag("فنتولين بخاخ")
    inhaler = _tag("Ventolin Inhaler 100mcg")
    evohaler = _tag("Ventolin Evohaler 100mcg")
    await _import(db_session, importer, [_row(2, inhaler, arabic, barcode=_barcode(12))])
    row = _row(2, evohaler, arabic, barcode=_barcode(13))
    await _import(db_session, importer, [row])
    await _import(db_session, importer, [row])

    found = await _candidates(db_session, [evohaler])
    assert len(found) == 1, f"the pair must be queued once, not once per run; got {len(found)}"


async def test_a_row_that_merges_inside_the_file_queues_nothing(db_session, importer) -> None:
    """His 25 pairs are the good case: they merge, so there is nothing to review."""
    first = _tag("في سكن 30 كبسولة")
    second = _tag("في سكن 30 كبسوله")
    totals = await _import(
        db_session,
        importer,
        [
            _row(2, first, first, barcode=_barcode(14)),
            _row(3, second, second, barcode=_barcode(15)),
        ],
    )

    assert (totals.created, totals.linked) == (
        1,
        1,
    ), f"the pair merges inside the file; got created={totals.created} linked={totals.linked}"
    found = await _candidates(db_session, [first, second])
    assert found == [], (
        "a merge is not a question, so nothing goes to the queue; got "
        f"{[dict(row) for row in found]}"
    )


async def test_a_row_with_a_different_pack_writes_no_candidate(db_session, importer) -> None:
    """The negative the rule needs, and the one that fails if the condition is
    ever "simplified" back to the fold alone.

    The Arabic name is the same and the fold is equal, but the pack differs: a
    100mcg box against a 200-dose inhaler. No pharmacist would ever merge those,
    so it is not a question - it is noise in the queue a person is supposed to
    open. The row still creates its own product.
    """
    arabic = _tag("فنتولين بخاخ")
    box = _tag("Ventolin Inhaler 100mcg")
    other = _tag("Ventolin Inhaler 200 dose")
    await _import(db_session, importer, [_row(2, box, arabic, barcode=_barcode(16))])

    totals = await _import(db_session, importer, [_row(2, other, arabic, barcode=_barcode(17))])

    assert (totals.created, totals.linked) == (1, 0), (
        f"a different pack is a different product; got created={totals.created} "
        f"linked={totals.linked}"
    )
    found = await _candidates(db_session, [other])
    assert found == [], (
        "a pair whose packs differ is not a duplicate candidate; queueing it is "
        f"noise that hides the real ones. Got {[dict(row) for row in found]}"
    )
