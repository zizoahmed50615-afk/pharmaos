"""The similarity layer, end to end.

There was no test of the search layers at all: the folding rules were tested, the
layers that use them were not. That is how the operator's default similarity
threshold of 0.3 - which sits inside the different-name distribution and would
return other medicines for a query - could have shipped unnoticed.

These tests go through search_medication_ids, the function the counter calls, so a
break in the SQL is a failure here rather than a quiet empty result on a screen.
"""

import uuid

import pytest
from sqlalchemy import text

from pharmaos_api.services.catalog_search import (
    MATCH_FTS,
    MATCH_PREFIX,
    MATCH_SIMILAR,
    MATCH_SUBSTRING,
    MATCH_TYPO,
    SIMILARITY_THRESHOLD,
    TIER_EXACT,
    TIER_FUZZY,
    TIER_SUBSTRING,
    match_tier,
    search_medication_ids,
    shares_name_evidence,
)


async def _add(session, arabic: str) -> uuid.UUID:  # type: ignore[no-untyped-def]
    return (
        await session.execute(
            text(
                "INSERT INTO medications (trade_name, trade_name_ar, is_medicine) "
                "VALUES (:en, :ar, true) RETURNING id"
            ),
            {"en": f"T-{uuid.uuid4().hex[:8]}", "ar": arabic},
        )
    ).scalar_one()


def test_the_threshold_is_the_measured_one():
    # Chosen from his workbook: worst true misspelling 0.538, best different-name
    # pair 0.500 over 33,033 names. A session default or a config change must not
    # be able to move it silently.
    assert SIMILARITY_THRESHOLD == 0.52


async def test_a_misspelled_arabic_name_is_found(db_session):  # type: ignore[no-untyped-def]
    target = await _add(db_session, "بانادول 500 مجم")
    await db_session.commit()
    hits = await search_medication_ids(db_session, query="بنادول", limit=10)
    ids = [hit.medication_id for hit in hits]
    assert target in ids, "a one-letter misspelling of an Arabic trade name must be found"
    assert any(hit.match == MATCH_SIMILAR for hit in hits if hit.medication_id == target)


async def test_a_different_strength_is_not_returned_as_the_same_medicine(db_session):  # type: ignore[no-untyped-def]
    # 500 against 1500 scores 0.872 on the key, so it is the digit guard - not the
    # threshold - that keeps the wrong strength out of the results.
    right = await _add(db_session, "سامبل بارا 500 مجم")
    wrong = await _add(db_session, "سامبل بارا 1500 مجم")
    await db_session.commit()
    hits = await search_medication_ids(db_session, query="سامبل بارا 500", limit=10)
    ids = [hit.medication_id for hit in hits]
    assert right in ids
    assert wrong not in ids, "1500 must never come back for a 500 query"


async def test_a_word_inside_a_longer_name_does_not_match_the_whole_medicine(db_session):  # type: ignore[no-untyped-def]
    # The failure mode the threshold alone cannot stop: a short query that is a
    # substring of a long, different name. The digit guard and the threshold
    # together must keep it out when the digits disagree.
    other = await _add(db_session, "زولا شراب دوالى تحت الركبة 250 مل")
    await db_session.commit()
    hits = await search_medication_ids(db_session, query="بانادول 500", limit=10)
    assert other not in [hit.medication_id for hit in hits]


def test_a_strength_on_its_own_is_not_name_evidence():
    # Measured on the shipped provider: the only trigrams a mixed query has are its
    # digits and its unit, so the fuzzy layer offered Amlodipine 500 mg for
    # "زززززز 500 مجم". Sharing "500" and "مجم" is not sharing a medicine.
    assert not shares_name_evidence("زززززز 500 مجم", "املوديبين 500 مجم")
    assert not shares_name_evidence("زززززز 500 مجم", "Famoxil 500 mg Capsule 10")
    assert not shares_name_evidence("500 مجم", "املوديبين 500 مجم")
    # A real slip still shares letters, which is the case the fuzzy layer exists for.
    assert shares_name_evidence("فاموكسل 500 مجم", "فاموكسيل 500 مجم")
    assert shares_name_evidence("famoxil 500", "Famoxil 500 mg Capsule 10")


async def test_a_query_that_names_no_medicine_returns_nothing(db_session):  # type: ignore[no-untyped-def]
    # The wrong-drug case, end to end: the layer built to forgive a typo must not
    # answer a query whose only overlap with the catalog is a strength.
    #
    # The assertion that makes this a proof rather than a coincidence: the
    # nearest-neighbour candidate set (the KNN scan the layer now uses) is checked to
    # CONTAIN the wrong medicine, and the search is still empty. Without that check the
    # test would pass just as well if the candidate set had never offered it - and a test
    # that passes because the input got safer is not a test. The guard is what must reject
    # the row, so the row has to be handed to it first, on purpose, in the test.
    other = await _add(db_session, "املوديبين 500 مجم")
    await db_session.commit()
    nearest = (
        (
            await db_session.execute(
                text(
                    "SELECT id FROM medications "
                    "WHERE NOT is_deleted AND is_active "
                    "ORDER BY name_ar_key <-> pharmaos_search_key(:q) LIMIT 200"
                ),
                {"q": "زززززز 500 مجم"},
            )
        )
        .scalars()
        .all()
    )
    assert other in nearest, "the candidate set must hand the guard the wrong medicine"
    hits = await search_medication_ids(db_session, query="زززززز 500 مجم", limit=5)
    assert other not in [hit.medication_id for hit in hits]


async def test_a_fragment_inside_a_name_is_found_by_the_character_layer(db_session):  # type: ignore[no-untyped-def]
    # The substring arm is a phrase query over characters (arabic_char_query), which is
    # what keeps the semantics the folded ILIKE had: a fragment in the middle of a name
    # still finds it, and a fragment that crosses the space between name and strength
    # still finds it. Both are the cases a word-prefix FTS would lose.
    target = await _add(db_session, "رشاد الشرقاوي 500 مجم")
    await db_session.commit()
    for query in ("شرق", "الشرقاوي", "الشرقاوي500"):
        hits = await search_medication_ids(db_session, query=query, limit=10)
        assert target in [hit.medication_id for hit in hits], f"{query} must find the name"


async def test_a_one_character_query_still_finds_what_ilike_found(db_session):  # type: ignore[no-untyped-def]
    # The character layer needs two characters to form a phrase, so the folded ILIKE
    # floor is what answers a single-character query - and it must still answer it.
    target = await _add(db_session, "زنتاك 200 مجم")
    await db_session.commit()
    hits = await search_medication_ids(db_session, query="ز", limit=10)
    assert target in [hit.medication_id for hit in hits]


def test_every_layer_maps_to_one_of_three_tiers():
    # Five layers are a ranking device. The screen shows three tiers, and the mapping
    # is asserted here rather than left to whichever caller remembers it: five raw
    # kinds in the UI would produce five treatments nobody could explain.
    assert match_tier(MATCH_FTS) == TIER_EXACT
    assert match_tier(MATCH_PREFIX) == TIER_EXACT
    assert match_tier(MATCH_SUBSTRING) == TIER_SUBSTRING
    assert match_tier(MATCH_SIMILAR) == TIER_FUZZY
    assert match_tier(MATCH_TYPO) == TIER_FUZZY


def test_an_unclassified_layer_raises_rather_than_defaulting_to_exact():
    # The one failure this must never have: a new fuzzy layer quietly presented as
    # the medicine because nobody classified it.
    with pytest.raises(ValueError):
        match_tier("a-layer-nobody-classified")


async def test_a_fuzzy_hit_is_ordered_after_every_exact_hit(db_session):  # type: ignore[no-untyped-def]
    # A token nothing else in the catalog can match, so the assertion is about the
    # ORDER and not about how many other rows happen to share a prefix.
    exact = await _add(db_session, "زقطبكسولين 500 مجم")
    # Does not contain the query as a substring and does not start with it, so it
    # can only arrive through the fuzzy layers.
    fuzzy = await _add(db_session, "زقطبكسوليين 500 مجم")
    await db_session.commit()
    hits = await search_medication_ids(db_session, query="زقطبكسولين", limit=20)
    ids = [hit.medication_id for hit in hits]
    assert exact in ids and fuzzy in ids
    assert ids.index(exact) < ids.index(
        fuzzy
    ), "a fuzzy hit must never be ranked above an exact one"
    by_id = {hit.medication_id: hit for hit in hits}
    assert match_tier(by_id[exact].match) == TIER_EXACT
    assert match_tier(by_id[fuzzy].match) == TIER_FUZZY
