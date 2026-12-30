"""A chunk measured outside the sweep must carry its evidence, and must name a chunk that exists.

The gate records a chunk it did not run as `measured_externally`. That is only honest if the record
carries the number, the command that produced it, the database it ran on and the reason it could not
run inside the sweep - so this file checks the refusing path as hard as the accepting one. An
unmeasured chunk must not be able to look measured.
"""

import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TOOL = SCRIPTS / "gate-external-chunks.py"
EVIDENCE = SCRIPTS / "gate-external.json"

PLAN = "tests/test_a.py tests/test_b.py\ntests/test_catalog_io.py\n"
STATE = {"commit": "x", "tree": "y", "total": 2, "chunks": {}}


def _run(tmp_path: Path, records: list[dict], plan: str = PLAN, record: bool = True):
    external = tmp_path / "external.json"
    external.write_text(json.dumps({"chunks": records}), encoding="utf-8")
    plan_file = tmp_path / "plan.txt"
    plan_file.write_text(plan, encoding="utf-8")
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps(STATE), encoding="utf-8")
    args = [
        sys.executable,
        str(TOOL),
        "--plan",
        str(plan_file),
        "--state",
        str(state_file),
        "--external",
        str(external),
    ]
    if record:
        args.append("--record")
    proc = subprocess.run(args, capture_output=True, text=True, timeout=180)
    state = json.loads(state_file.read_text(encoding="utf-8"))
    return proc, state


def _complete(**overrides: object) -> dict:
    record = {
        "files": ["tests/test_catalog_io.py"],
        "tests": 45,
        "passed": 45,
        "seconds": 106,
        "database": "a database migrated from this tree",
        "command": "python -m pytest tests/test_catalog_io.py -q",
        "why": "it costs more than a chunk of this sweep can",
    }
    record.update(overrides)
    return record


def test_a_complete_record_is_written_with_its_evidence(tmp_path: Path) -> None:
    proc, state = _run(tmp_path, [_complete()])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    row = state["chunks"]["2"]
    assert row["status"] == "measured_externally"
    assert row["seconds"] == 106
    assert row["external"]["passed"] == 45
    assert row["external"]["command"].endswith("test_catalog_io.py -q")
    assert row["external"]["why"]


def test_a_record_without_its_evidence_is_refused(tmp_path: Path) -> None:
    for field in ("tests", "passed", "seconds", "command", "database", "why"):
        proc, state = _run(tmp_path, [_complete(**{field: None})])
        assert proc.returncode != 0, f"a record with no {field} was accepted"
        assert "cannot be recorded" in proc.stdout
        assert state["chunks"] == {}, f"a refused record still wrote {state['chunks']}"


def test_a_record_that_did_not_all_pass_is_refused(tmp_path: Path) -> None:
    proc, state = _run(tmp_path, [_complete(passed=44)])
    assert proc.returncode != 0
    assert "every test in it passed" in proc.stdout
    assert state["chunks"] == {}


def test_a_record_for_a_chunk_the_plan_does_not_have_is_refused(tmp_path: Path) -> None:
    """The population has to contain the subject: a record for a chunk nobody planned is a claim
    about a chunk the sweep does not have."""
    proc, state = _run(tmp_path, [_complete(files=["tests/test_not_in_the_plan.py"])])
    assert proc.returncode != 0
    assert "population the sweep does not have" in proc.stdout
    assert state["chunks"] == {}


def test_the_committed_evidence_file_is_complete() -> None:
    """The file that ships with the gate has to pass the gate's own rule.

    AN EMPTY FILE IS A RECORD WHEN IT SAYS WHY IT IS EMPTY. Its only entry was chunk 1, which could
    not fit inside one call; the plan split that chunk into three node-id chunks and they run inside
    the sweep now, so nothing is measured outside it and the honest file has no chunks in it. What
    an empty file may not be is silent: the note has to say what was there and where it went.
    """
    raw = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    if not raw["chunks"]:
        assert len(raw.get("note", "")) > 200, (
            "the committed evidence file names no chunk and does not say why: an empty file "
            "without a reason is indistinguishable from evidence somebody deleted"
        )
        return
    for record in raw["chunks"]:
        for field in ("tests", "passed", "seconds", "command", "database", "why"):
            assert record.get(field), (
                f"the committed record for {record.get('files')} has no {field}"
            )
        assert record["passed"] == record["tests"]
        # A command nobody can reproduce is the thing this whole day has been about not producing.
        assert "TEST_DATABASE_URL=" in record["command"]
        assert "PHARMAOS_QA_PORT=" in record["command"]
