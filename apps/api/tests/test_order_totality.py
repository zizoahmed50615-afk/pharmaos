"""An ordering by a timestamp must be TOTAL, or a list disagrees with itself.

Why this exists: PostgreSQL's NOW() is the transaction's start time, and a request writes
in one transaction, so every row a request writes can share `created_at` to the
microsecond. Two rows with the same timestamp have no defined order, and the database may
return them either way - so the same query gives two orders on two runs. Nothing fails.
A paged list is where it turns into a wrong answer: a page boundary landing inside a tie
repeats a row on one page and drops it from the next, and a printed document comes out in
an order that changes between prints.

The rule enforced here: a clause that orders by a timestamp must also order by a column
that cannot tie. In this schema that column is the row id - the primary key, unique by
construction and stable for the life of the row. It is not required to be monotonic; a
tiebreak only has to be unique and stable, which is why a random UUID id is enough. Where
an ordering is provably total without one, it is named in the ratchet with its reason,
and the ratchet can only shrink.

Read through the AST rather than the text, so a comment that quotes a query is not a
query: `ORDER BY expiry_date` appears in prose in inventory_service.py explaining a
subquery, and a regex over the file reports it as a violation forever.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "pharmaos_api"
RATCHET = Path(__file__).with_name("order_totality_ratchet.json")

#: Every column in this schema that can be shared by two rows. `expiry_date` is a date,
#: not a moment, but FEFO orders by it and two batches can expire the same day, so it is
#: here for the same reason: it can tie.
TIMESTAMPS = (
    "created_at",
    "updated_at",
    "sent_at",
    "occurred_at",
    "issued_at",
    "finished_at",
    "started_at",
    "received_at",
    "expiry_date",
    # 21 Dec: this list claimed to name every column two rows can share, and it did not.
    # Each of these is a moment the product records and then orders a list by, and two
    # rows written by one request can carry the same value for it. The gate was the sixth
    # check of the night whose population did not contain the thing it claimed to cover:
    # thirteen orderings sat outside it, and they are fixed in the same change.
    "performed_at",  # when a subject right was carried out (erasure events)
    "granted_at",  # when a consent was given
    "prescription_date",  # the day a prescription was written - a date, so it ties easily
    "accepted_at",  # when the e-receipt gateway accepted a queue row
    "opened_at",  # when a drawer was opened
    "released_at",  # when a catalog batch was released
    "signed_at",  # when a DDI attestation was signed
)

_TS = "|".join(TIMESTAMPS)
_RAW = re.compile(r"ORDER BY ([^\"'\n;]*?)(?=\s+LIMIT\b|\s+OFFSET\b|\s+FOR\b|\"|'|;|\n|$)", re.I)
#: A key that cannot tie. `id` is the primary key everywhere; `code` is unique on the
#: tables that use it; `chain_seq` is a dense sequence; `host` is unique on audit rows;
#: `session_id` is the primary key of `device_sessions` (20261208000100), which is the one
#: table in this tree whose key is not called `id`. `seq` is the dense sequence a ledger row records
#: its write order in (20261223001100). Named here because the guard has to be able to say "that one
#: is total" about a real column, not because a query wanted out.
_UNIQUE = re.compile(r"(\bid\b|\bcode\b|chain_seq|\bhost\b|\bsession_id\b|\bseq\b)")


def offenders(source: str) -> list[tuple[int, str]]:
    """Orderings in this source that name a timestamp and no key that cannot tie."""
    tree = ast.parse(source)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "order_by":
                args = ", ".join(ast.unparse(a) for a in node.args)
                if re.search(_TS, args) and not _UNIQUE.search(re.sub(_TS, "", args)):
                    found.append((node.lineno, " ".join(args.split())))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "ORDER BY" not in node.value.upper():
                continue
            for m in _RAW.finditer(node.value):
                clause = m.group(1).strip()
                if re.search(_TS, clause) and not _UNIQUE.search(re.sub(_TS, "", clause)):
                    found.append((node.lineno, "ORDER BY " + " ".join(clause.split())))
    return sorted(found)


def _relative(path: Path) -> str:
    return str(path.relative_to(PACKAGE.parents[3]))


def _all_offenders() -> dict[str, list[tuple[int, str]]]:
    out = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        # encoding, because a read with no encoding uses the host's default codec and on
        # Windows that is cp1252, which cannot decode the Arabic in this tree.
        hits = offenders(path.read_text(encoding="utf-8"))
        if hits:
            out[_relative(path)] = hits
    return out


def test_no_query_orders_by_a_timestamp_without_a_tiebreak() -> None:
    ratchet = (
        json.loads(RATCHET.read_text(encoding="utf-8")) if RATCHET.exists() else {"exceptions": []}
    )
    allowed = {(e["file"], e["clause"]) for e in ratchet["exceptions"]}

    failures = [
        f"{file}:{line}  {clause}"
        for file, hits in _all_offenders().items()
        for line, clause in hits
        if (file, clause) not in allowed
    ]

    assert not failures, (
        "These orderings name a timestamp and nothing that cannot tie, so two rows written "
        "in one request can come back in either order:\n  " + "\n  ".join(failures)
    )


def test_the_ratchet_only_names_what_is_still_there() -> None:
    """A ratchet entry for a query that has been fixed is a lie that hides the next one."""
    ratchet = (
        json.loads(RATCHET.read_text(encoding="utf-8")) if RATCHET.exists() else {"exceptions": []}
    )
    present = {(file, clause) for file, hits in _all_offenders().items() for _, clause in hits}
    stale = [e for e in ratchet["exceptions"] if (e["file"], e["clause"]) not in present]
    assert not stale, f"the ratchet names orderings that no longer exist: {stale}"


def test_the_guard_catches_a_tie_and_passes_a_total_order() -> None:
    """The guard reads the AST; prove it still answers both ways."""
    assert offenders("select(X).order_by(X.created_at)") == [(1, "X.created_at")]
    assert offenders("select(X).order_by(X.created_at.desc())") == [(1, "X.created_at.desc()")]
    assert offenders("select(X).order_by(X.created_at, X.id)") == []
    assert offenders("select(X).order_by(X.created_at.desc(), X.id.desc())") == []
    assert offenders("select(X).order_by(X.name)") == []
    assert offenders('text("SELECT 1 ORDER BY created_at DESC")') == [
        (1, "ORDER BY created_at DESC")
    ]
    assert offenders('text("SELECT 1 ORDER BY created_at DESC, id")') == []
    # Widening the vocabulary to session_id (the one primary key not called `id`) must not
    # have widened it past a real tie: a timestamp and nothing else is still a finding.
    assert offenders('text("SELECT 1 ORDER BY opened_at DESC, session_id DESC")') == []
    assert offenders('text("SELECT 1 ORDER BY opened_at DESC")') == [(1, "ORDER BY opened_at DESC")]
    # `seq` is a key that cannot tie, so a trailing timestamp beside it is decoration, not a hole:
    # with a unique key in the clause the order is total whatever follows it. What must still fail
    # is a clause where the timestamp is the ONLY key.
    assert offenders('text("SELECT 1 ORDER BY seq, created_at")') == []
    assert offenders('text("SELECT 1 ORDER BY created_at, seq")') == []
    # A comment that quotes a query is not a query.
    assert offenders("# ORDER BY created_at is wrong here\nselect(X).order_by(X.id)") == []
