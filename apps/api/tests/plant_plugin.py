"""Apply one plant for this run - and only when somebody asked for one, by name.

The plugin is loaded explicitly (`-p tests.plant_plugin`), never by conftest, so a normal run does
not even import it. Three refusals sit between "asked for a plant" and "a planted run":

  1. NO ENV, NO PLANT. Without PHARMAOS_PLANT_ID the plugin does nothing at all.
  2. A GATE OR CI RUN IS REFUSED, out loud. The API gate runs the suite in chunks; a chunk that
     executed a planted tree would report a red that has nothing to do with the code. The gate and
     CI never set PHARMAOS_PLANT_ID, and this refuses even if something upstream does.
  3. AN UNKNOWN ID IS A REFUSAL, NOT A PASS. A run that asked for a plant and silently got none
     would be green, and a green planted run counted as proof is the defect this exists to catch.

The mutation is applied to the imported modules of THIS process and undone in pytest_unconfigure.
Nothing on disk changes, so a crash leaves no planted tree behind.
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import pytest

from tests.planting import PLANTS, unknown_plant_message

PLANT_ENV = "PHARMAOS_PLANT_ID"
_GATE_ENV = ("API_GATE_CHUNK", "API_GATE_PORT", "PHARMAOS_GATE", "CI", "GITHUB_ACTIONS")


def _refuse_if_a_gate_is_running() -> None:
    # THE GATE'S OWN DATABASE IS THE CONCRETE SIGNAL. gate-api.sh creates pharmaos_qa_gate_<pid>
    # and points TEST_DATABASE_URL at it; a plant proved on that database would be a plant proved
    # on the rig the certificate is measured with, and a chunk that ran it would report a red that
    # belongs to the plant rather than to the tree.
    dsn = os.environ.get("TEST_DATABASE_URL", "")
    # A PROPERTY OF THE CONNECTION, NOT A SUBSTRING OF THE STRING. `"_gate_" in dsn` held only while
    # the gate happened to name its database pharmaos_qa_gate_<pid>: rename that variable and the
    # barrier disappeared with no test to notice. What matters is which DATABASE the connection
    # would open, so the database name is read out of the URL and matched against the gate's naming,
    # whatever the host, the user or the query string look like.
    database = ""
    if dsn:
        try:
            database = urlsplit(dsn).path.lstrip("/").split("?")[0]
        except ValueError:
            database = dsn.rsplit("/", 1)[-1]
    if database.startswith("pharmaos_qa_gate_") or "_gate_" in database:
        raise pytest.UsageError(
            "REFUSING TO PLANT: TEST_DATABASE_URL opens the API gate's own database "
            f"({database or 'unknown'}). A planted run must never be a chunk of the gate; point "
            "TEST_DATABASE_URL at a scratch QA database and run the proof by hand."
        )
    for name in _GATE_ENV:
        if os.environ.get(name):
            raise pytest.UsageError(
                f"REFUSING TO PLANT: {name} is set, so this is a gate or CI run. A planted run "
                "must never be a chunk of the gate: the red it produces belongs to the plant, not "
                "to the tree, and a chunk that reported it would be a false verdict in the "
                "certificate. Run the plant by hand (apps/api/scripts/plant-proof.sh) with that "
                "variable unset."
            )


def pytest_configure(config: pytest.Config) -> None:
    plant_id = os.environ.get(PLANT_ENV, "").strip()
    if not plant_id:
        return
    _refuse_if_a_gate_is_running()
    plant = PLANTS.get(plant_id)
    if plant is None:
        raise pytest.UsageError(unknown_plant_message(plant_id))

    monkeypatch = pytest.MonkeyPatch()
    plant.apply(monkeypatch)
    config._plant_monkeypatch = monkeypatch  # type: ignore[attr-defined]
    config._plant_id = plant_id  # type: ignore[attr-defined]
    # The banner is the evidence a reader looks for in the log: a red run that does not name its
    # plant is indistinguishable from a red run that found a real defect.
    print(
        f"\n[plant] {plant.id} ({plant.journey}): {plant.defect}\n"
        f"[plant] applied in memory to this process only; the tree on disk is untouched",
        flush=True,
    )


def pytest_unconfigure(config: pytest.Config) -> None:
    monkeypatch = getattr(config, "_plant_monkeypatch", None)
    if monkeypatch is not None:
        monkeypatch.undo()
        print(f"\n[plant] {getattr(config, '_plant_id', '?')} removed", flush=True)
