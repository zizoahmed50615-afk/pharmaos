"""A calendar date is the pharmacy's day, never the host clock's.

`date.today()` reads the machine's zone: a till in Cairo that ran on a UTC host would call
the day over at 02:00 local, and a device a timezone east would post tomorrow's date into
tonight's ledger. `pharmacy_today()` (timeutil) resolves the configured business day instead.

POPULATION. This gate covers the IAM surface it was rescued for - the authorization decision,
the escalation guard, the account-lifecycle wiring and the access trail - not the whole tree.
The pre-rewrite tree ran it repo-wide; this tree has pre-existing offenders outside that
surface (catalog pricing, privacy retention, inventory expiry), and adding them to a gate that
has never run here would deliver a red test rather than a guard. Widening the population is a
separate change, and the list is in the landing notes.
"""

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]  # apps/api
_NAIVE = re.compile(r"\bdate\.today\(\)|\.now\((?:dt\.)?UTC\)\.date\(\)")

#: The files this patch owns. Each is a path under apps/api/src/pharmaos_api.
_COVERED = (
    "services/iam/authorization_service.py",
    "services/iam/iam_guard.py",
    "services/users_admin_service.py",
    "services/auth_service.py",
    "deps.py",
    "routers/access_audit.py",
    "routers/auth.py",
)


def test_no_host_or_utc_today_in_the_iam_surface() -> None:
    src = _ROOT / "src" / "pharmaos_api"
    offenders = [
        f"{rel}:{number}"
        for rel in _COVERED
        for number, line in enumerate((src / rel).read_text(encoding="utf-8").splitlines(), 1)
        if _NAIVE.search(line)
    ]
    assert not offenders, "use pharmacy_today() instead: " + ", ".join(offenders)


# ---------------------------------------------------------------------------------------------
# THE TESTS THEMSELVES. The gate above covers the seven IAM files; the suite that runs those files
# computes its own dates in 65 more, and that is what made two runs of the same commit report
# different failures on 22 Dec: the runner is UTC, the pharmacy is Cairo, and between 22:00 and
# 24:00 UTC `date.today()` is yesterday. Measured, same tree and database, one variable:
#     TZ=UTC           -> test_audit_log_http, test_near_expiry_warning, test_batch_tracking_m4,
#                         test_branch_transfer and test_cashier_closed_by FAIL
#     TZ=Africa/Cairo  -> the same tests PASS
# So the population is widened to tests/ as a ratchet that may only fall: every file with an
# offender is listed with its count, a file above its count or absent from the list fails, and a
# count that falls is written back in the commit that fixed it. The number is the backlog, not the
# rule - the same shape as tools/lint-rules/ruff.ratchet.json, for the same reason.
_RATCHET = Path(__file__).with_name("naive-today.ratchet.json")


def test_no_test_computes_its_own_today_beyond_the_recorded_backlog() -> None:
    import json

    recorded = json.loads(_RATCHET.read_text(encoding="utf-8"))["files"]
    tests_dir = _ROOT / "tests"
    counts: dict[str, int] = {}
    for path in sorted(tests_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        hits = sum(
            1
            for line in path.read_text(encoding="utf-8").splitlines()
            if _NAIVE.search(line)
        )
        if hits:
            counts[path.relative_to(_ROOT).as_posix()] = hits
    rose = {f: (n, recorded.get(f, 0)) for f, n in counts.items() if n > recorded.get(f, 0)}
    assert not rose, (
        "a test computes the host's today instead of the pharmacy's day: "
        + ", ".join(f"{f} {n} > {was}" for f, (n, was) in sorted(rose.items()))
        + ". Use pharmacy_today() (timeutil); the suite's failure list otherwise depends on the "
        "host's timezone and on whether the run crosses local midnight."
    )
    fell = {f: (n, recorded[f]) for f, n in recorded.items() if counts.get(f, 0) < n}
    assert not fell, (
        "the backlog fell and the ratchet was not written back in this commit: "
        + ", ".join(f"{f} {n} < {was}" for f, (n, was) in sorted(fell.items()))
        + f". Write the new counts into {_RATCHET.name}."
    )
