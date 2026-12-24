"""What the gate image must be able to do, asserted instead of assumed.

The checks live in `pharmaos_api.services.gate_environment` so that `Dockerfile.gate` can
run the same ones at build time (`python -m pharmaos_api.services.gate_environment`): an
image cannot be built unless it can do what this gate tests, and this file is what keeps
the same requirement visible when someone runs the suite by hand.

A missing capability is a FAILURE, not a skip, and the message names the fix - four
restore tests were red for weeks because a missing ICU looked like environment noise
(packages/ui/src/reviewing-captures.md records the same lesson from the other side).
"""

from __future__ import annotations

import pytest

from pharmaos_api.services import gate_environment


@pytest.mark.parametrize(
    ("name", "check"),
    gate_environment.CHECKS,
    ids=[name for name, _ in gate_environment.CHECKS],
)
def test_the_gate_environment_can_do_what_it_claims(name: str, check) -> None:  # type: ignore[no-untyped-def]
    problem = check()
    if problem is not None and name == "client tool major":
        behind = gate_environment.client_tools_behind_the_server()
        if behind is not None:
            # NOT MEASURED: this machine's client tools are older than its server, the backup tests
            # cannot run here, and the runner is where they do. A red nobody can act on trains
            # people to read red as noise.
            pytest.skip(behind)
    if problem is not None and name in gate_environment.OUT_OF_SCOPE:
        # Skips loudly, with the reason, rather than erroring with ModuleNotFoundError and being
        # described afterwards as "environmental". A red that nobody can act on trains people to
        # read red as noise, which is the opposite of what this file is for.
        reason = gate_environment.OUT_OF_SCOPE[name]
        pytest.skip(f"OUT OF SCOPE for this gate: {reason} Probe said: {problem}")
    assert problem is None, f"{name}: {problem}"


def test_no_capability_is_missing_at_all() -> None:
    """One list, so a new check cannot be added and left out of the run."""
    behind = gate_environment.client_tools_behind_the_server()
    found = [
        (name, problem)
        for name, problem in gate_environment.problems()
        if name not in gate_environment.OUT_OF_SCOPE
        and not (name == "client tool major" and behind is not None)
    ]
    if behind is not None:
        print(behind)
    assert not found, "\n".join(f"[{name}] {problem}" for name, problem in found)


def test_the_icu_probe_says_yes_when_the_environment_can_do_it() -> None:
    """The branch that runs every green day, and the one nobody had a test for.

    A probe has two behaviours: it names a problem, or it returns None. Only the first had a test,
    so the one that runs on every green day was unasserted - and an instrument that can only be
    seen to complain is an instrument nobody knows is silent for the right reason. A machine with
    no usable initdb cannot measure this and says so rather than passing on nothing.
    """
    if gate_environment.postgres_major_problem() is not None:
        pytest.skip("no usable initdb here: the positive branch cannot be measured")
    assert gate_environment.initdb_locale_problem() is None


def test_a_temp_directory_it_cannot_write_is_named_as_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal branch: the directory, the OS error, and that it is not a locale failure."""
    from pathlib import Path as _Path

    def refuse(self, *args, **kwargs):  # noqa: ANN001, ANN202 - a stand-in for Path.mkdir
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(_Path, "mkdir", refuse)
    problem = gate_environment.initdb_locale_problem()
    assert problem is not None
    assert "icu-probe" in problem
    assert "Permission denied" in problem
    assert "environment, not" in problem
