"""Layered catalog search: the ranking the counter needs, in one place.

Why layers instead of one clever WHERE clause: a single OR over different
expressions (normalized trigram, levenshtein, raw ILIKE) cannot use any of their
indexes and turns into a per-row scan at catalog scale — the release-prep phase 3
note in catalog_service recorded 264ms for exactly that shape. So each layer is
its own indexed statement, and the merge happens in Python with the layer as the
primary rank. A hit from the exact/prefix layer always beats a hit from the
substring layer, and a typo hit is always last, instead of everything being
re-sorted alphabetically as it was before.

The layers, in rank order:
  1. fts        the generated search_vector (arabic_simple + normalize_arabic),
                ranked by ts_rank_cd — unchanged rules, unchanged index
  2. prefix     search_squash LIKE 'query%'   (btree, text_pattern_ops)
  3. substring  search_squash LIKE '%query%'  (GIN trigram) and the Latin trade
                name, which the fold never rewrites (GIN trigram on lower())
  4. similar    trigram similarity >= the measured 0.52, on the ASCII search key
  5. typo       levenshtein_less_equal <= 2 on the folded Arabic name, over the
                same key-bounded candidates, so the edit distance only runs on
                plausible rows

Every layer after the first two runs the digit guard from arabic_search: a digit
run in the query must appear as a whole run in the candidate, so a search for
"500" cannot surface a 1500 mg pack as if it were the same strength.

The fuzzy layers (4 and 5) also require the candidate to share NAME evidence with
the query, and each of them candidates on an index. Both come from measuring the
shipped provider (PostgreSQL 17.12, initdb --locale-provider=builtin
--builtin-locale=C.UTF-8, where show_trgm of Arabic text is empty):

  * name evidence, not digits. On that provider the only trigrams a mixed query
    has are the digits and the unit, so "زززززز 500 مجم" - a name that matches
    nothing, plus a strength - came back from the similar layer as five
    Amlodipine 500 mg products, in 33 ms. The digit guard could not stop it: the
    digits agreed. The layer built to forgive a typo was offering the pharmacist
    a different medicine. So a fuzzy candidate must now share a letter pair with
    the query once the digits, the strength units, the dosage forms and the pack
    words are removed - the words that say how much and in what shape, never which
    medicine. Returning nothing is visible; returning the wrong medicine is not.

  * candidates from an index. The similar layer's WHERE ORed in
    lower(m.trade_name) % lower(:q) and the <% word operator, neither of which a
    GIN trigram index can serve, so the whole predicate fell back to a sequential
    scan and idx_medications_name_ar_key_trgm was dead weight in that shape: 208
    ms for "بانادول", a query with no rows to find, and 260 ms for a one-letter
    typo. That is an index built for a question nobody asks in the form it was
    built for. The candidate sets are now two separate index-backed subqueries
    (name_ar_key, and lower(trade_name) through idx_medications_trade_name_trgm)
    unioned before the ranking, which is the form the indexes answer.

  * the typo layer candidates on the key too. It used to candidate on raw
    name_ar_squash, whose trigram set is empty under ctype C, so its CTE was
    always empty and levenshtein never ran: 2.5-45 ms per search to be incapable
    of a hit. The edit distance still runs on the folded Arabic, where one slip is
    one character; only the candidate generation moved.

Everything here is read-only and takes no branch: the POS overlay and the catalog
list both call it and then add what they own (stock, shelf, price).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services.arabic_search import ascii_key, digit_runs_match, fold, query_forms

MATCH_FTS = "fts"
MATCH_PREFIX = "prefix"
MATCH_SUBSTRING = "substring"
MATCH_SIMILAR = "similar"
MATCH_TYPO = "typo"

# The three tiers the SCREEN shows. Five layers are a ranking device; five kinds of
# badge would be five treatments nobody could explain. Exact and prefix are one tier -
# a name that starts with what was typed is, to a cashier, the name - substring is its
# own, and similar and typo are the fuzzy tier, which must never look like the first
# because a fuzzy hit can look nothing like the query (بنادول against
# بانادول 500 مجم scores 0.480 whole and 0.800 word).
TIER_EXACT = "exact"
TIER_SUBSTRING = "substring"
TIER_FUZZY = "fuzzy"

_MATCH_TIER = {
    MATCH_FTS: TIER_EXACT,
    MATCH_PREFIX: TIER_EXACT,
    MATCH_SUBSTRING: TIER_SUBSTRING,
    MATCH_SIMILAR: TIER_FUZZY,
    MATCH_TYPO: TIER_FUZZY,
}


def match_tier(match: str) -> str:
    """The tier the screen renders for a layer's hit.

    The mapping lives here, next to the layers, rather than in whichever caller
    remembers to do it: an unknown layer raises instead of quietly becoming
    "exact", because the one thing this must never do is present a fuzzy hit as
    the medicine.
    """
    try:
        return _MATCH_TIER[match]
    except KeyError:  # pragma: no cover - a new layer must be classified, not guessed
        raise ValueError(
            f"layer {match!r} has no screen tier; classify it in _MATCH_TIER"
        ) from None


#: Layer order is rank order: a lower number is a better match.
_LAYER_RANK = {
    MATCH_FTS: 1,
    MATCH_PREFIX: 2,
    MATCH_SUBSTRING: 3,
    MATCH_SIMILAR: 4,
    MATCH_TYPO: 5,
}

#: How many rows a single layer may contribute. Enough that the best matches of
#: that layer are present, small enough that five layers stay cheap.
_LAYER_CAP = 50

#: How many trigram candidates a fuzzy layer may score. 200 is far more than the
#: five results the counter shows, and it is what keeps a no-hit query from ranking
#: the whole catalog.
_TYPO_CANDIDATES = 200

#: The operator threshold that decides which rows enter a fuzzy layer's candidate
#: set, as opposed to :data:`SIMILARITY_THRESHOLD`, which decides which of them are
#: offered. 0.3 is the pg_trgm default; it is set explicitly for the same reason the
#: word threshold is, so a server whose default was changed cannot silently narrow
#: or widen what the fuzzy layers are allowed to see.
_CANDIDATE_SIMILARITY = 0.3

#: The words that say how much and in what shape, never which medicine: strength
#: units, dosage forms and pack nouns, in folded form (arabic_search.fold maps taa
#: marbuta to ha and alef maqsura to yaa, so the entries here are already folded).
#: A fuzzy candidate whose only overlap with the query is one of these is a
#: different medicine that happens to come in the same size, and it must not be
#: offered as if the pharmacist had asked for it.
_NON_NAME_WORDS = frozenset(
    {
        "مجم",
        "ملجم",
        "ميكروجرام",
        "مكجم",
        "جم",
        "مل",
        "لتر",
        "اقراص",
        "اقرص",
        "قرص",
        "كبسولات",
        "كبسوله",
        "كبسول",
        "امبول",
        "امبوله",
        "فيال",
        "فياله",
        "شراب",
        "مرهم",
        "كريم",
        "قطره",
        "قطر",
        "لبوس",
        "تحاميل",
        "علبه",
        "شريط",
        "عبوه",
        "زجاجه",
        "اكياس",
        "كيس",
        "ساشيه",
        "mg",
        "ml",
        "mcg",
        "gm",
        "g",
        "iu",
        "tab",
        "tabs",
        "cap",
        "caps",
        "syr",
        "susp",
        "inj",
        "amp",
        "vial",
        "cream",
        "gel",
        "drops",
        "pack",
    }
)

#: Everything that is not a letter or a digit, removed inside a word before the
#: word is compared with the vocabulary above: "0.5g" has to become "g" to be
#: recognised, and "500مجم" has to become "مجم".
_NOT_LETTERS_OR_DIGITS = re.compile(r"[^0-9a-z\u0600-\u06ff]+")
_ANY_DIGITS = re.compile(r"\d+")


def _evidence_text(value: str | None) -> str:
    """The part of a name that says WHICH medicine, folded.

    Digits and the words in :data:`_NON_NAME_WORDS` are dropped; whatever is left
    is the name. A query of "500 مجم" has no evidence at all, and a candidate that
    agrees with it only on those words is not a match for anything.
    """
    folded = fold(value)
    if not folded:
        return ""
    words: list[str] = []
    for token in folded.split():
        token = _ANY_DIGITS.sub("", _NOT_LETTERS_OR_DIGITS.sub("", token))
        if not token or token in _NON_NAME_WORDS:
            continue
        words.append(token)
    return " ".join(words)


def _letter_pairs(text: str) -> set[str]:
    """Adjacent letter pairs of a space-free string."""
    squashed = text.replace(" ", "")
    return {squashed[index : index + 2] for index in range(len(squashed) - 1)}


def shares_name_evidence(query: str | None, candidate: str | None) -> bool:
    """Whether the candidate names anything the query named.

    A letter pair, not a single letter: "س" appears in almost every Arabic name,
    so one shared letter is not evidence that the two are the same medicine. A pair
    is, and it is what the wrong-drug case that motivated this guard lacks - "زززززز"
    and "املوديبين" share no pair at all.

    A one-letter query keeps the weaker single-letter test, because a pharmacist
    typing one letter is prefix-browsing and the prefix layer has already answered;
    the fuzzy layers must not turn that into a different medicine either.
    """
    query_text = _evidence_text(query)
    candidate_text = _evidence_text(candidate)
    if not query_text or not candidate_text:
        return False
    query_letters = query_text.replace(" ", "")
    candidate_letters = candidate_text.replace(" ", "")
    if len(query_letters) < 2:
        return query_letters in candidate_letters
    return bool(_letter_pairs(query_text) & _letter_pairs(candidate_text))


@dataclass(frozen=True)
class SearchHit:
    """One medication id with the layer that found it."""

    medication_id: uuid.UUID
    match: str

    @property
    def rank(self) -> int:
        return _LAYER_RANK[self.match]


_SELECT_COLUMNS = "m.id, coalesce(m.trade_name_ar, '') , m.trade_name"

# THE FTS ARM READS THE ONE FOLD (20261228000300). It used to match on search_vector, which is built
# from normalize_arabic() - the fold that does not touch waw/yeh hamza - so a catalogue search typed
# the way the pack sounds («مومن» for a row stored as «مؤمن 500 مجم») missed here while the stock
# list found it. search_vector and its indexes are untouched; the new column is computed from
# arabic_search_fold(), the fold the rest of the tree already matches on, and this query is the only
# thing that had to move.
_FTS_SQL = """
SELECT m.id, coalesce(m.trade_name_ar, ''), m.trade_name
FROM medications m
WHERE NOT m.is_deleted
  AND (NOT :active_only OR m.is_active)
  AND m.search_vector_fold @@ plainto_tsquery('arabic_simple', arabic_search_fold(:q))
ORDER BY ts_rank_cd(
             m.search_vector_fold,
             plainto_tsquery('arabic_simple', arabic_search_fold(:q))
         ) DESC,
         length(m.trade_name), m.trade_name
LIMIT :lim
"""

_PREFIX_SQL = """
SELECT m.id, coalesce(m.trade_name_ar, ''), m.trade_name
FROM medications m
WHERE NOT m.is_deleted
  AND (NOT :active_only OR m.is_active)
  AND m.search_squash LIKE :sq || '%'
ORDER BY length(m.search_squash), m.trade_name
LIMIT :lim
"""

# The Arabic substring arm, as a phrase query over the character layer that migration
# 20261223001700 stores (arabic_char_vector of the folded, space-free name). One
# predicate, one index - and no OR with an arm no index can serve, which is what made
# the previous version a sequential scan on every Arabic query (11-15 ms at 24,949 rows,
# and 4,106 of 4,135 index entries removed by recheck when the trigram index answered).
_SUBSTRING_GRAM_SQL = """
SELECT m.id, coalesce(m.trade_name_ar, ''), m.trade_name
FROM medications m
WHERE NOT m.is_deleted
  AND (NOT :active_only OR m.is_active)
  AND m.search_chargram @@ arabic_char_query(:sq)
ORDER BY length(m.search_squash), m.trade_name
LIMIT :lim
"""

# The Latin trade name, which the fold never rewrites, on its own trigram index
# (idx_medications_trade_name_trgm on lower(trade_name)). Its own statement rather than
# another OR arm: for ASCII, gin_trgm_ops does serve LIKE '%q%'.
_SUBSTRING_LATIN_SQL = """
SELECT m.id, coalesce(m.trade_name_ar, ''), m.trade_name
FROM medications m
WHERE NOT m.is_deleted
  AND (NOT :active_only OR m.is_active)
  AND lower(m.trade_name) LIKE '%' || lower(:q) || '%'
ORDER BY length(m.search_squash), m.trade_name
LIMIT :lim
"""

# The correctness floor: the folded ILIKE the character layer is meant to reproduce. It
# runs only when the two indexed arms found nothing, so the common path never pays its
# scan - and a query the phrase layer cannot express (a single character, or one whose
# characters are punctuation the layer strips) still finds exactly what it used to find.
_SUBSTRING_FLOOR_SQL = """
SELECT m.id, coalesce(m.trade_name_ar, ''), m.trade_name
FROM medications m
WHERE NOT m.is_deleted
  AND (NOT :active_only OR m.is_active)
  AND m.search_squash LIKE '%' || :sq || '%'
ORDER BY length(m.search_squash), m.trade_name
LIMIT :lim
"""

# The trigram operator is the index's job; the ranking is the outer query's. The
# CTE cap matters: "% 500" alone pulls 14,796 index entries on a 24,949-row
# catalog, and a bitmap heap scan over all of them cost ~300ms before this cap.
#: The similarity threshold, chosen from his workbook and then re-checked against the
#: catalog: over 33,033 Arabic names the worst true misspelling scored 0.538 and the
#: best different-name pair 0.500, so 0.52 sits in the gap. It is passed explicitly
#: and never left to the operator's default of 0.3, which sits inside the
#: different-name distribution (median 0.161, max 0.500) and would return other
#: medicines for a query - a wrong result the pharmacist cannot see is wrong.
SIMILARITY_THRESHOLD = 0.52

#: The word-match threshold, for the case the whole-string score cannot see: a short
#: query against a name that carries pack size and strength. Measured on the catalog,
#: "بنادول" against "بانادول 500 مجم" scores 0.480 whole and 0.800 word, so the word
#: layer is what finds a dropped letter in a short name. Its false-positive ceiling is
#: the number that matters: over 11,476 different-name pairs, word_similarity admits
#: 255 at 0.70, 748 at 0.60 and 1,535 at 0.50, so 0.70 is the value that keeps the
#: layer's cost close to the whole-string layer's (299). The digit guard applies to
#: both, which removes the pack-size and strength collisions from either.
WORD_SIMILARITY_THRESHOLD = 0.70

_SIMILAR_SQL = """
WITH keyed AS (
    SELECT m.id,
           coalesce(m.trade_name_ar, '') AS name_ar,
           m.trade_name,
           m.name_ar_key
    FROM medications m
    WHERE NOT m.is_deleted
      AND (NOT :active_only OR m.is_active)
      -- `<->` is what the GiST index on name_ar_key answers (20261223001800), and it
      -- answers "which rows are nearest" instead of "which rows are similar enough":
      -- the scan walks index order and stops at :cand. `%` asks the second question,
      -- and to answer it the GIN index walks the posting list of every trigram in the
      -- query - 12,255 rows for a ten-letter Arabic key, 24,314 for a mixed one - which
      -- is the 73-166 ms this layer used to cost whatever the predicate shape.
      --
      -- Matching on the ASCII key rather than the folded Arabic is what makes any of it
      -- work on a database whose ctype is C, where show_trgm of Arabic text is empty
      -- and every similarity is 0. The threshold is still applied below, on the
      -- candidates, because "nearest 200" is how they are FOUND, not what is offered.
      ORDER BY m.name_ar_key <-> :key
      LIMIT :cand
)
SELECT id, name_ar, trade_name
FROM keyed
WHERE similarity(name_ar_key, :key) >= :threshold
   OR word_similarity(:key, name_ar_key) >= :word_threshold
ORDER BY greatest(
             similarity(name_ar_key, :key),
             word_similarity(:key, name_ar_key)
         ) DESC,
         trade_name
LIMIT :lim
"""

# The Latin trade name, which the fold never rewrites, on its own trigram index. Its own
# statement, and only run when the query has Latin letters in it: for an Arabic query the
# predicate compares an ASCII column with Arabic text, matches nothing, and the planner
# pays a 32 ms sequential scan to discover it.
_SIMILAR_LATIN_SQL = """
SELECT m.id, coalesce(m.trade_name_ar, ''), m.trade_name
FROM medications m
WHERE NOT m.is_deleted
  AND (NOT :active_only OR m.is_active)
  AND lower(m.trade_name) % lower(:q)
  AND similarity(lower(m.trade_name), lower(:q)) >= :threshold
ORDER BY similarity(lower(m.trade_name), lower(:q)) DESC, m.trade_name
LIMIT :lim
"""

# The edit-distance layer is the only one that runs a per-candidate function, so
# it is bounded twice: the trigram operator restricts the rows to those the GIN
# index can find, and the CTE's LIMIT stops the levenshtein call after a fixed
# number of candidates. Without that bound a query that matches nothing pays for
# an edit distance over the whole catalog (measured at ~500ms before this).
# The edit-distance layer that used to live here is retired, and the numbers are the
# reason. Two things were wrong with it, and fixing only the first was not enough:
#
#   * it generated candidates from raw name_ar_squash, whose trigram set is empty
#     under ctype C, so on the shipped provider its CTE was always empty and
#     levenshtein never ran - 2.5 to 45 ms per search to be incapable of a hit;
#   * with the candidates moved onto the key (which is what the similar layer uses),
#     the distance is still measured against the whole folded name, pack size and
#     dosage form included, so "فاموكسيل 500 مجم اقرص" against
#     "فاموكسيل500مجمقرص10" is a distance of 3 or more and maxd<=2 can never admit
#     it. Measured on 24,949 rows: zero rows from this layer for every one of the
#     five queries that exercise it, including the one-letter slips the layer exists
#     for, at 60-75 ms per search.
#
# So the key-based similar layer is the typo mechanism: it is the layer that returns
# Famoxil for "فاموكسل 500 مجم", with the 0.52 threshold that was measured for
# exactly that job. MATCH_TYPO stays defined below so that rows already stored with
# that layer name and the screen's three tiers still classify; nothing produces it.


async def _run_layer(
    session: AsyncSession,
    sql: str,
    *,
    params: dict[str, object],
    match: str,
    seen: set[uuid.UUID],
    out: list[SearchHit],
    limit: int,
    guard_digits: bool,
    guard_name: bool,
    query: str,
) -> None:
    """Run one layer, append the hits it adds, and stop at ``limit``.

    ``guard_name`` is set for the fuzzy layers only. The digit guard asks whether
    the numbers agree; this one asks whether the two names agree about anything at
    all, which is the question a strength-and-unit overlap cannot answer.
    """
    room = limit - len(out)
    if room <= 0:
        return
    rows = (await session.execute(text(sql), {**params, "lim": min(room, _LAYER_CAP)})).all()
    for row in rows:
        medication_id = row[0]
        if medication_id in seen:
            continue
        if guard_digits and not digit_runs_match(query, f"{row[1]} {row[2]}"):
            continue
        if guard_name and not shares_name_evidence(query, f"{row[1]} {row[2]}"):
            continue
        seen.add(medication_id)
        out.append(SearchHit(medication_id=medication_id, match=match))
        if len(out) >= limit:
            return


async def search_medication_ids(
    session: AsyncSession, *, query: str, limit: int, active_only: bool = True
) -> list[SearchHit]:
    """Ranked medication ids for a counter query. Empty list for a blank query.

    ``active_only`` is True for the counter (a discontinued pack must not be
    offered to a customer) and False for the catalog list, where an inactive
    item still has to be findable to be fixed.
    """
    folded, squashed = query_forms(query)
    if not folded or not squashed:
        return []
    params: dict[str, object] = {
        "q": folded,
        "sq": squashed,
        # The ASCII key, computed once here rather than called per row inside the
        # predicate: it is what the fuzzy layers' indexes are built on.
        "key": ascii_key(folded),
        "active_only": active_only,
        # Passed explicitly to the similarity layer. The operator's own default is
        # 0.3, which sits inside the different-name distribution and would return
        # other medicines for a query.
        "threshold": SIMILARITY_THRESHOLD,
        "word_threshold": WORD_SIMILARITY_THRESHOLD,
    }
    # The word-match operator reads its threshold from a session setting, so it is
    # set explicitly here rather than left to the installed default, for the same
    # reason the similarity threshold is a named constant: a default that moves is a
    # behaviour change nobody sees. The candidate threshold is set for the same
    # reason - it decides what the fuzzy layers are allowed to look at.
    await session.execute(
        text(f"SET LOCAL pg_trgm.word_similarity_threshold = {WORD_SIMILARITY_THRESHOLD}")
    )
    await session.execute(text(f"SET LOCAL pg_trgm.similarity_threshold = {_CANDIDATE_SIMILARITY}"))
    seen: set[uuid.UUID] = set()
    out: list[SearchHit] = []

    # 1) FTS. No digit guard: plainto_tsquery tokenises, so "500" only matches a
    #    real 500 token, which is stronger than the guard.
    await _run_layer(
        session,
        _FTS_SQL,
        params=params,
        match=MATCH_FTS,
        seen=seen,
        out=out,
        limit=limit,
        guard_digits=False,
        guard_name=False,
        query=query,
    )

    # 2) prefix, 3) substring, 4) similarity - each with the digit guard, and the
    # fuzzy one with the name-evidence guard as well. (5) typo is retired above.
    # Every statement here is one predicate on one index; the only arm that scans is the
    # substring floor, and it only runs when the indexed arms found nothing.
    # The fuzzy layers are skipped when the query names nothing: a bare "1500", an
    # internal code, or a strength on its own ("500 مجم") has no letter evidence, so
    # every candidate the fuzzy layers could offer would be matched on its digits or
    # its unit alone — which is how a query with no name in it came back as another
    # medicine. Skipping them also stops a no-hit Arabic query paying for a scan.
    async def _layer(sql: str, match: str, *, guard_name: bool) -> None:
        await _run_layer(
            session,
            sql,
            params={**params, "cand": _TYPO_CANDIDATES},
            match=match,
            seen=seen,
            out=out,
            limit=limit,
            guard_digits=True,
            guard_name=guard_name,
            query=query,
        )

    if len(out) < limit:
        await _layer(_PREFIX_SQL, MATCH_PREFIX, guard_name=False)
    # 3) substring: the character layer first, then the Latin name on its own index, then
    #    the folded ILIKE floor only if neither found anything.
    found_before_substring = len(out)
    if len(out) < limit:
        await _layer(_SUBSTRING_GRAM_SQL, MATCH_SUBSTRING, guard_name=False)
    if len(out) < limit:
        await _layer(_SUBSTRING_LATIN_SQL, MATCH_SUBSTRING, guard_name=False)
    if len(out) == found_before_substring and len(out) < limit:
        await _layer(_SUBSTRING_FLOOR_SQL, MATCH_SUBSTRING, guard_name=False)
    # 4) similarity, and the name-evidence guard with it. The Latin arm only runs when
    #    the query has Latin letters in it.
    if len(out) < limit and _evidence_text(folded):
        await _layer(_SIMILAR_SQL, MATCH_SIMILAR, guard_name=True)
        if len(out) < limit and any("a" <= char <= "z" for char in folded):
            await _layer(_SIMILAR_LATIN_SQL, MATCH_SIMILAR, guard_name=True)
    return out
