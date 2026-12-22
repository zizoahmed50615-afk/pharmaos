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
