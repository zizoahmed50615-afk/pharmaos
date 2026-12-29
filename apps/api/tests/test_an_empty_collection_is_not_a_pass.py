"""The session hook that refuses a run which collected nothing, driven directly.

THE DEFECT THIS PINS. On 27 Dec 2026 two invocations of this suite printed "collected 0 items" and
the shell around them reported success. pytest answers 5 for that by itself, but nothing in the tree
asserted it and nothing said why, so a plugin or a wrapper could have turned it back into 0 and the
next reader would have seen a green run that ran nothing.

The guard lives in tests/conftest.py's pytest_sessionfinish. This test drives that hook with a stub
session rather than by running a nested pytest, because a nested run of this conftest needs the
database and dies at sessionstart - a test that cannot start proves nothing about a hook.
"""

from types import SimpleNamespace

from tests import conftest


def _session(collected: int, exitstatus: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        config=SimpleNamespace(pluginmanager=SimpleNamespace(getplugin=lambda _name: None)),
        testscollected=collected,
        exitstatus=exitstatus,
    )


def test_a_session_that_collected_nothing_is_given_a_five_and_says_so(capsys) -> None:  # type: ignore[no-untyped-def]
    session = _session(0, 0)
    conftest.pytest_sessionfinish(session, 0)
    out = capsys.readouterr().out
    assert "FAIL  SUITE: collected 0" in out, out[-500:]
    assert session.exitstatus == 5, "a caller reading only the exit code would see success"


def test_a_session_that_collected_something_is_left_alone(capsys) -> None:  # type: ignore[no-untyped-def]
    """The negative arm: a hook that always answers 5 would fail every real run."""
    session = _session(7, 0)
    conftest.pytest_sessionfinish(session, 0)
    out = capsys.readouterr().out
    assert "collected 0" not in out
    assert session.exitstatus == 0
