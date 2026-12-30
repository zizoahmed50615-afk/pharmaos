"""The durability contract's decision, tested without a database.

The check itself is one `SELECT current_setting` per setting; what can be wrong is the DECISION and
the SENTENCE, and both are pure functions in pharmaos_api/postgres_contract.py. So these tests plant
the states a server can report and require the refusal to name exactly what is wrong.

Why it matters that the sentence is tested: the refusal stops the product from serving, and its text
is the only thing a pharmacist has to act on. A refusal that says "durability contract FAILED:
{'fsync': ('off', 'on')}" is a Python dict in front of somebody with a queue at nine in the morning.
"""

from pathlib import Path

from pharmaos_api import postgres_contract

CONFIG = Path("C:/ProgramData/PharmaOS/pgdata/postgresql.conf")


def test_a_correct_server_is_allowed_to_serve() -> None:
    assert postgres_contract.refusal(dict(postgres_contract.EXPECTED), CONFIG) is None


def test_fsync_off_is_refused_and_the_sentence_names_the_setting_the_file_and_the_fix() -> None:
    actual = dict(postgres_contract.EXPECTED, fsync="off")
    reason = postgres_contract.refusal(actual, CONFIG)
    assert reason is not None
    # which setting, what it found, what it expected
    assert "fsync" in reason
    assert "off" in reason
    assert "on" in reason
    # the file it lives in
    assert str(CONFIG) in reason
    # the one line to change, in the form the file takes
    assert "fsync = on" in reason
    # and it must not be a Python repr of a dict
    assert "{'" not in reason


def test_every_setting_that_is_wrong_appears_rather_than_only_the_first() -> None:
    actual = {
        "wal_level": "minimal",
        "synchronous_commit": "off",
        "fsync": "off",
        "full_page_writes": "off",
    }
    reason = postgres_contract.refusal(actual, CONFIG)
    assert reason is not None
    for name in postgres_contract.EXPECTED:
        assert name in reason
    fixes = (
        "wal_level = replica",
        "synchronous_commit = on",
        "fsync = on",
        "full_page_writes = on",
    )
    for fix in fixes:
        assert fix in reason


def test_a_setting_the_server_does_not_report_is_a_mismatch_not_a_pass() -> None:
    actual = dict(postgres_contract.EXPECTED)
    del actual["full_page_writes"]
    bad = postgres_contract.mismatches(actual)
    assert bad["full_page_writes"] == ("missing", "on")
    assert postgres_contract.refusal(actual, CONFIG) is not None
