"""The launch gate's own instrument test: it must never answer green over nothing.

Every test here is one arm of the rule that makes Part 10 worth building. The failure this file
guards against is the one the tree kept producing tonight: an instrument that measured nothing
and exited 0. So each arm pairs the refusal with the acceptance, because a gate that answers
«لا تطلق» to everything and a gate that answers «أطلق» to everything both pass a one-armed test.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import launch_gate as gate  # noqa: E402

PLAN = """# خطة

## ٧. الجزء ٣: رقم واحد للمال

**شرط الخروج:** رقم الضريبة من Z ومن الحزمة ومن الإيصال هو الرقم نفسه.

## ٩. الجزء ٥: المستند لكل قرش

**شرط الخروج:** كل قرش له مستند.

## ١٤. الجزء ١٠: بوابة الإطلاق

**شرط الخروج:** ملف إطلاق واحد فيه شرط خروج كل جزء ونتيجته ودليله.
"""


def _plan(tmp_path: Path) -> Path:
    path = tmp_path / "plan.md"
    path.write_text(PLAN, encoding="utf-8")
    return path


def _measurement(directory: Path, name: str, payload: dict[str, object]) -> None:
    """Write an evidence file. A date is filled in unless the test is about the date being absent:
    the gate refuses an undated record, so every other arm has to carry one."""
    body = {"measured_at": "2026-12-30T01:00:00+02:00", **payload}
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def _gate(monkeypatch: pytest.MonkeyPatch, requires: list[str]) -> None:
    monkeypatch.setattr(
        gate, "BINDINGS", {"3": {"file": "part-3.json", "requires": requires}}, raising=True
    )
    # The proof list is cleared too: these tests exercise the binding and the evidence, and a real
    # PROOFS entry would make the file-contribution check fire on a one-case fixture junit.
    monkeypatch.setattr(gate, "PROOFS", {}, raising=True)
    monkeypatch.setattr(gate, "NOT_GATES", {}, raising=True)
    monkeypatch.setattr(gate, "BLOCKED_BY_RUNNER", {}, raising=True)


def test_the_conditions_are_read_from_the_plan_itself(tmp_path: Path) -> None:
    conditions = gate.read_conditions(_plan(tmp_path))
    assert [c.part for c in conditions] == ["3", "5", "10"]
    assert "رقم الضريبة" in conditions[0].text


def test_a_missing_measurement_is_not_measured_and_never_green(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _gate(monkeypatch, ["test_a"])
    result = gate.evaluate(evidence_dir=tmp_path / "none", plan=_plan(tmp_path))
    row = result["rows"][0]
    assert row["verdict"] == gate.NOT_MEASURED, row
    assert result["decision"] == "لا تطلق"
    assert "not measured" in result["reason"]


def test_the_same_binding_accepts_a_real_measurement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other arm: the refusal above is not a gate that refuses everything."""
    _gate(monkeypatch, ["test_a"])
    evidence = tmp_path / "evidence"
    _measurement(
        evidence,
        "part-3.json",
        {"passed": ["test_a"], "source": "pytest — run 1", "measured_at": "2026-12-30T01:00"},
    )
    result = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))
    assert result["rows"][0]["verdict"] == gate.GREEN, result["rows"][0]
    assert result["rows"][0]["evidence"] == "pytest — run 1"


def test_a_named_test_missing_from_a_run_is_red_not_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run happened and the proof is not in it - a different fact from no run at all."""
    _gate(monkeypatch, ["test_a", "test_b"])
    evidence = tmp_path / "evidence"
    _measurement(evidence, "part-3.json", {"passed": ["test_a"], "source": "pytest — run 1"})
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.RED, row
    assert "test_b" in row["detail"]


def test_an_assertion_that_does_not_hold_is_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _gate(monkeypatch, ["test_a"])
    evidence = tmp_path / "evidence"
    _measurement(
        evidence,
        "part-3.json",
        {
            "passed": ["test_a"],
            "source": "pytest — run 1",
            "assertions": {"input_vat": {"expected": "140.00", "actual": "0.00"}},
        },
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.RED
    assert "input_vat" in row["detail"]


def test_an_empty_population_refuses_to_answer(tmp_path: Path) -> None:
    empty = tmp_path / "empty.md"
    empty.write_text("# خطة بلا شروط\n", encoding="utf-8")
    with pytest.raises(SystemExit) as refused:
        gate.evaluate(evidence_dir=tmp_path, plan=empty)
    assert "empty population" in str(refused.value)


def test_an_unreadable_measurement_is_not_a_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _gate(monkeypatch, ["test_a"])
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "part-3.json").write_text("{not json", encoding="utf-8")
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.NOT_MEASURED


def test_the_owner_stopped_runner_is_blocked_and_quoted_not_green(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gate, "BLOCKED_BY_RUNNER", {"3": "٠.٣"}, raising=True)
    result = gate.evaluate(evidence_dir=tmp_path, plan=_plan(tmp_path))
    row = result["rows"][0]
    assert row["verdict"] == gate.BLOCKED_BY_OWNER
    assert gate.RUNNER_ORDER in row["detail"], "the owner's order must be quoted, not paraphrased"
    assert result["decision"] == "لا تطلق", "a stopped runner is not a launch"


def test_the_interaction_check_is_printed_as_not_a_gate_with_its_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gate, "NOT_GATES", {"3": "قرار ٢.٩: عدد غير متحقق"}, raising=True)
    row = gate.evaluate(evidence_dir=tmp_path, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.NOT_A_GATE
    assert "٢.٩" in row["detail"]


def test_green_everywhere_is_the_only_way_to_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And the decision is derived: nothing in the code can type «أطلق»."""
    _gate(monkeypatch, ["test_a"])
    evidence = tmp_path / "evidence"
    for name in ("part-3.json",):
        _measurement(evidence, name, {"passed": ["test_a"], "source": "run"})
    monkeypatch.setattr(
        gate,
        "BINDINGS",
        {
            "3": {"file": "part-3.json", "requires": ["test_a"]},
            "5": {"file": "part-5.json", "requires": ["test_a"]},
            "10": {"file": "part-10.json", "requires": ["test_a"]},
        },
        raising=True,
    )
    _measurement(evidence, "part-5.json", {"passed": ["test_a"], "source": "run"})
    _measurement(evidence, "part-10.json", {"passed": ["test_a"], "source": "run"})
    assert gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["decision"] == "أطلق"

    # One part with nothing measured is enough to stop it.
    (evidence / "part-5.json").unlink()
    result = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))
    assert result["decision"] == "لا تطلق"
    assert result["counts"][gate.NOT_MEASURED] == 1


def test_a_hand_edited_evidence_file_stops_matching_its_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The arm that stops the gate being decoration: evidence must match a run, not a claim.

    The producer writes pytest's junit beside the evidence and records its sha256. Here the
    junit is written, the evidence is honest, the gate is green - and then the junit is edited,
    which is exactly what someone hand-writing a passing file would leave behind.
    """
    import hashlib

    _gate(monkeypatch, ["test_a"])
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    junit = evidence / "part-3.junit.xml"
    junit.write_text(
        '<testsuite timestamp="2026-12-30T01:00:00"><testcase name="test_a"/></testsuite>',
        encoding="utf-8",
    )
    (evidence / "part-3.json").write_text(
        json.dumps(
            {
                "passed": ["test_a"],
                "source": "run",
                "measured_at": "2026-12-30T01:00:00+02:00",
                "junit": junit.name,
                "junit_sha256": hashlib.sha256(junit.read_bytes()).hexdigest(),
            }
        ),
        encoding="utf-8",
    )
    assert gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]["verdict"] == (
        gate.GREEN
    )

    junit.write_text(
        '<testsuite timestamp="2026-12-30T01:00:00"><testcase name="test_b"/></testsuite>',
        encoding="utf-8",
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.RED, row
    assert "sha256" in row["detail"]


def test_a_run_that_failed_is_red_not_green(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _gate(monkeypatch, ["test_a"])
    evidence = tmp_path / "evidence"
    _measurement(
        evidence,
        "part-3.json",
        {"passed": ["test_a"], "failed": ["test_c"], "source": "run"},
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.RED
    assert "test_c" in row["detail"]


def test_the_producer_refuses_a_part_with_no_proofs(tmp_path: Path) -> None:
    """No proofs is not an empty evidence file: it is a refusal."""
    import record_launch_evidence as producer

    with pytest.raises(SystemExit) as refused:
        producer.record("99", evidence_dir=tmp_path)
    assert "no proofs" in str(refused.value)
    assert list(tmp_path.iterdir()) == []


def test_a_name_typed_into_the_evidence_cannot_make_a_part_green(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE DEFECT THE REVIEWER PROVED: the gate read the passed list out of the JSON.

    A required proof could be satisfied by editing the evidence file and typing its name, while
    the junit beside it - the actual run - carried no such test. The passed list is now re-derived
    from the junit and the claim must agree with it, so the doctored file is RED even though its
    sha256 matches the junit it names.
    """
    import hashlib

    _gate(monkeypatch, ["test_a", "test_typed_by_hand"])
    evidence = tmp_path / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)

    junit = evidence / "part-3.junit.xml"
    junit.write_text(
        '<?xml version="1.0"?><testsuites><testsuite name="pytest" timestamp="2026-12-30T01:00:00">'
        '<testcase classname="t" name="test_a" /></testsuite></testsuites>',
        encoding="utf-8",
    )
    _measurement(
        evidence,
        "part-3.json",
        {
            "passed": ["test_a", "test_typed_by_hand"],
            "source": "pytest — doctored",
            "junit": "part-3.junit.xml",
            "junit_sha256": hashlib.sha256(junit.read_bytes()).hexdigest(),
        },
    )

    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.RED, row
    assert "test_typed_by_hand" in row["detail"]


def test_evidence_from_another_tree_is_not_measured_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A green row carried across a commit is a record of a different tree."""
    _gate(monkeypatch, ["test_a"])
    monkeypatch.setattr(gate, "_tree_sha", lambda: "a" * 40)
    evidence = tmp_path / "evidence"
    _measurement(
        evidence,
        "part-3.json",
        {"passed": ["test_a"], "source": "pytest — run 1", "git_sha": "b" * 40},
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.NOT_MEASURED, row
    assert "NOT MEASURED FOR THIS TREE" in row["detail"]


def test_committing_the_record_does_not_invalidate_the_measurement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loop this closes: recording writes the evidence, committing it moves HEAD.

    An equality test between the evidence's sha and HEAD means a committed certification can
    never be green - only a dirty checkout could pass, which certifies one person's working copy.
    The question is whether the CODE moved, and committing the record does not move it.
    """
    _gate(monkeypatch, ["test_a"])
    monkeypatch.setattr(gate, "_tree_sha", lambda: "b" * 40)
    monkeypatch.setattr(gate, "_code_changed_between", lambda base, head: False)
    evidence = tmp_path / "evidence"
    _measurement(
        evidence,
        "part-3.json",
        {"passed": ["test_a"], "source": "pytest — run 1", "git_sha": "a" * 40},
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.GREEN, row


def test_a_code_commit_after_the_measurement_is_not_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without this arm the fix above is a hole: any old green would certify any new tree."""
    _gate(monkeypatch, ["test_a"])
    monkeypatch.setattr(gate, "_tree_sha", lambda: "b" * 40)
    monkeypatch.setattr(gate, "_code_changed_between", lambda base, head: True)
    evidence = tmp_path / "evidence"
    _measurement(
        evidence,
        "part-3.json",
        {"passed": ["test_a"], "source": "pytest — run 1", "git_sha": "a" * 40},
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.NOT_MEASURED, row
    assert "the code changed in between" in row["detail"]


def test_the_record_alone_does_not_count_as_a_code_change(tmp_path: Path) -> None:
    """The helper itself, on a real repository: an evidence-only commit is not a code change."""
    import subprocess

    repo = tmp_path / "repo"
    repo.mkdir()
    run = lambda *a: subprocess.run(  # noqa: E731
        a, cwd=repo, check=True, capture_output=True, timeout=60
    )
    run("git", "init", "-q")
    run("git", "config", "user.email", "t@example.test")
    run("git", "config", "user.name", "t")
    (repo / "code.py").write_text("x = 1\n", encoding="utf-8")
    run("git", "add", "-A")
    run("git", "commit", "-qm", "code")
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()

    (repo / "evidence" / "launch").mkdir(parents=True)
    (repo / "evidence" / "launch" / "part-3.json").write_text("{}\n", encoding="utf-8")
    run("git", "add", "-A")
    run("git", "commit", "-qm", "record")
    record_only = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()

    (repo / "code.py").write_text("x = 2\n", encoding="utf-8")
    run("git", "add", "-A")
    run("git", "commit", "-qm", "code again")
    code_moved = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()

    original = gate.REPO
    gate.REPO = repo
    try:
        assert gate._code_changed_between(base, record_only) is False
        assert gate._code_changed_between(base, code_moved) is True
    finally:
        gate.REPO = original


def test_a_proof_file_that_contributed_nothing_is_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proof list must match the run file by file, not only name by name.

    Before this, a producer that ran one file and wrote its results satisfied every name in
    `requires`; the only thing holding the list to the run was the producer's diligence.
    """
    import hashlib

    _gate(monkeypatch, ["test_a"])
    monkeypatch.setitem(gate.PROOFS, "3", ["tests/test_ran.py", "tests/test_silent.py"])
    evidence = tmp_path / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    junit = evidence / "part-3.junit.xml"
    junit.write_text(
        '<?xml version="1.0"?><testsuites><testsuite name="pytest">'
        '<testcase classname="tests.test_ran" name="test_a" /></testsuite></testsuites>',
        encoding="utf-8",
    )
    _measurement(
        evidence,
        "part-3.json",
        {
            "passed": ["test_a"],
            "source": "pytest",
            "junit": "part-3.junit.xml",
            "junit_sha256": hashlib.sha256(junit.read_bytes()).hexdigest(),
        },
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.RED, row
    assert "tests/test_silent.py" in row["detail"]


def test_an_undated_record_is_not_measured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A green row that cannot be dated is the same defect as a red count under "red: none"."""
    _gate(monkeypatch, ["test_a"])
    evidence = tmp_path / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "part-3.json").write_text(
        json.dumps({"passed": ["test_a"], "source": "pytest", "measured_at": ""}),
        encoding="utf-8",
    )
    row = gate.evaluate(evidence_dir=evidence, plan=_plan(tmp_path))["rows"][0]
    assert row["verdict"] == gate.NOT_MEASURED, row
    assert "measured_at" in row["detail"]
