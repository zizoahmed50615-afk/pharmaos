"""V4-0-GATE-003: the reader's four answers, each with the exit code a caller reads.

V4's closure line for this task is "اختبار الحالات: run in-flight، certificate green، لا يوجد run؛
شهادة
تتقدم على expired claim؛ كل حالة لها exit/output صحيح" - a test per state, a certificate ahead of an
expired claim, and each state carrying the right exit code and output.

WHY THE READER AND NOT THE REGISTER SCRIPT. tools/design-rules/check-api-gate-fresh.mjs is a thin
shell
around this reader: it runs `gate_last_green.py --sha`, and it maps 0 to PASS, 78 to NOT MEASURED
and
anything else to FAIL. The decision - which of the four answers is true - is made here, against
files on
the record ref, so this is the only layer where the states can be built from fixtures. The register
script's arm that asks the runs API is the one part that cannot be tested offline, and it is
reached only
when the reader says the record is silent, which is the third state below.

THE EXIT CODE IS TESTED AS AN EXIT CODE, not as a return value: every case runs the script in a
subprocess against a temporary repository, because the caller reads the code, not the tuple.
"""

from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from gate_last_green import CLAIM_DIR, RECORD_DIR, RECORD_REF, verdict  # noqa: E402
from write_gate_claim import claim_text  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=states@test", "-c", "user.name=states", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()


def _repository(tmp_path: Path) -> str:
    """A repo whose HEAD touches a measured path, and the sha of that commit.

    THE SUBJECT HAS TO BE A COMMIT THE REPOSITORY HAS. The first version of this file named a real
    sha
    from another repository, and the reader answered - correctly - that it could not resolve the
    measured
    trees at a commit it does not hold. A fixture that asks about a commit its own repo does not
    contain is
    testing the reader's refusal, not the state it was written for.
    """
    _git(tmp_path, "init", "-q", "-b", "main")
    # A BASE COMMIT, because the reader asks about the subject's PARENT as well as the subject: a
    # repository
    # whose HEAD has no parent is answered "a record-only commit", which is a refusal and not the
    # state these
    # tests are about.
    (tmp_path / "README.md").write_text("the tree before the measured change\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    (tmp_path / "apps" / "api").mkdir(parents=True)
    (tmp_path / "apps" / "api" / "measured.py").write_text("x = 1\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "a measured path")
    return _git(tmp_path, "rev-parse", "HEAD")


def _record(tmp_path: Path, files: dict[str, str]) -> None:
    """Commit the given record files onto the record ref, leaving HEAD where it was."""
    head = _git(tmp_path, "rev-parse", "HEAD")
    for relative, body in files.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "the record")
    _git(tmp_path, "branch", "-f", RECORD_REF, "HEAD")
    _git(tmp_path, "reset", "-q", "--hard", head)


def _run(tmp_path: Path, sha: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "gate_last_green.py"),
            "--root",
            str(tmp_path),
            "--sha",
            sha,
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _certificate(sha: str, said: str = "COMPLETE - 236 of 236 chunks pass") -> str:
    return (
        f"{sha}\n"
        "# Recorded by the CI run that certified this commit.\n"
        f"# The gate's own closing line, verbatim: api gate: {said}\n"
    )


def test_state_one_a_certificate_is_green_and_exits_zero(tmp_path: Path) -> None:
    sha = _repository(tmp_path)
    _record(tmp_path, {f"{RECORD_DIR}/{sha}.green.txt": _certificate(sha)})
    state, sentence = verdict(tmp_path, head=sha)
    assert state in ("green", "carried"), sentence
    finished = _run(tmp_path, sha)
    assert finished.returncode == 0, finished.stdout + finished.stderr
    assert finished.stdout.startswith("GREEN"), finished.stdout


def test_state_two_a_claim_in_flight_is_not_measured_and_exits_78(tmp_path: Path) -> None:
    sha = _repository(tmp_path)
    _record(tmp_path, {f"{CLAIM_DIR}/{sha}.claim.txt": claim_text(sha, "53088333128", 90)})
    state, sentence = verdict(tmp_path, head=sha)
    assert state == "pending", sentence
    assert "53088333128" in sentence, sentence
    finished = _run(tmp_path, sha)
    assert finished.returncode == 78, finished.stdout + finished.stderr
    assert finished.stdout.startswith("PENDING"), finished.stdout


def test_state_three_no_certificate_and_no_claim_is_red_and_exits_one(tmp_path: Path) -> None:
    sha = _repository(tmp_path)
    _record(tmp_path, {"README.md": "the record, with nothing about this sha\n"})
    state, sentence = verdict(tmp_path, head=sha)
    assert state in ("red", "not triggered"), sentence
    # THE WORDING DEPENDS ON WHAT THE FIXTURE CAN RESOLVE, AND THE STATE DOES NOT. In this
    # repository the
    # reader answers "NO VERDICT FOUND YET ... its own diff changes none of the paths the API gate
    # measures";
    # in a fixture whose trees it cannot resolve it answers "the ref holds no certificate ... and
    # none for its
    # parent ... the measured trees could not be resolved". Both are the same answer - nothing on
    # the record
    # speaks for this sha - and the assertion is on that, plus the exit code, rather than on one
    # sentence.
    assert "no certificate" in sentence.lower(), sentence
    assert "no claim" in sentence.lower(), sentence
    finished = _run(tmp_path, sha)
    assert finished.returncode == 1, finished.stdout + finished.stderr


def _expired_claim(sha: str) -> str:
    """A claim whose ceiling ran out two hours ago, in the file's own shape.

    The claim is written by write_gate_claim, so the file it produces is the file the reader
    parses; this
    replaces only the two timestamps, which is the one field a test cannot ask the writer for.
    """
    stale = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    written = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=2, minutes=1)).strftime(
        "%Y-%m-%dT%H:%M:%S+00:00"
    )
    out = []
    for line in claim_text(sha, "53088333128", 1).splitlines():
        if line.startswith("expires_at:"):
            out.append(f"expires_at: {stale}")
        elif line.startswith("written_at:"):
            out.append(f"written_at: {written}")
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def test_state_four_a_claim_past_its_ceiling_is_red_and_exits_one(tmp_path: Path) -> None:
    sha = _repository(tmp_path)
    _record(tmp_path, {f"{CLAIM_DIR}/{sha}.claim.txt": _expired_claim(sha)})
    state, sentence = verdict(tmp_path, head=sha)
    assert state != "pending", sentence
    finished = _run(tmp_path, sha)
    assert finished.returncode == 1, finished.stdout + finished.stderr


def test_a_certificate_outranks_an_expired_claim(tmp_path: Path) -> None:
    # THE PRECEDENCE V4 NAMES: both files are on the ref and they disagree, and the certificate is
    # the
    # answer. A claim that outlived its ceiling must not outrank a verdict that exists.
    sha = _repository(tmp_path)
    _record(
        tmp_path,
        {
            f"{CLAIM_DIR}/{sha}.claim.txt": _expired_claim(sha),
            f"{RECORD_DIR}/{sha}.green.txt": _certificate(sha),
        },
    )
    state, sentence = verdict(tmp_path, head=sha)
    assert state in ("green", "carried"), sentence
    finished = _run(tmp_path, sha)
    assert finished.returncode == 0, finished.stdout + finished.stderr
