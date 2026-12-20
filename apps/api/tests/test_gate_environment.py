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
    if problem is not None and name in gate_environment.OUT_OF_SCOPE:
        # Skips loudly, with the reason, rather than erroring with ModuleNotFoundError and being
        # described afterwards as "environmental". A red that nobody can act on trains people to
        # read red as noise, which is the opposite of what this file is for.
        reason = gate_environment.OUT_OF_SCOPE[name]
        pytest.skip(f"OUT OF SCOPE for this gate: {reason} Probe said: {problem}")
    assert problem is None, f"{name}: {problem}"


def test_no_capability_is_missing_at_all() -> None:
    """One list, so a new check cannot be added and left out of the run."""
    found = [
        (name, problem)
        for name, problem in gate_environment.problems()
        if name not in gate_environment.OUT_OF_SCOPE
    ]
    assert not found, "\n".join(f"[{name}] {problem}" for name, problem in found)
