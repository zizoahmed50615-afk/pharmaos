"""The product's calendar day is the pharmacy's, not the host's.

WHY THIS FILE EXISTS. Five production call sites computed "today" from the host clock:
privacy_service's retention cutoffs and `as_of`, inventory_service's expired-batch check,
staff_service's default window, catalog_price_service's effective date and catalog_pipeline's
default. On a server whose zone differs from the pharmacy's - the CI runner is UTC, the pharmacy is
Africa/Cairo - each of them is a day out between 22:00 and 24:00 UTC, which is 00:00-02:00 in Cairo.
The consequence is not cosmetic: a retention cutoff a day early deletes records the pharmacy must
keep, an expiry check a day out sells or pulls the wrong stock, and a price effective date a day out
charges a customer a price nobody set.

The proofs are of two shapes and each says which it is:
  * BEHAVIOURAL - the value the function returns is compared with pharmacy_today(). These fail under
    TZ=UTC on a host a day behind the pharmacy, and pass once the function reads the product's day.
  * SOURCE - the module does not compute a date from the host at all. That is the only cheap proof
    for the three sites whose behaviour needs a batch, a price write and an HTTP body respectively,
    and it is the same claim the guard in test_no_naive_today.py makes, narrowed to these files.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.services import privacy_service, staff_service
from pharmaos_api.timeutil import pharmacy_today

_SRC = Path(__file__).resolve().parents[1] / "src" / "pharmaos_api"
_NAIVE = re.compile(r"\bdate\.today\(\)")


@pytest.mark.asyncio
async def test_privacy_retention_status_reports_the_pharmacy_day(db_session: AsyncSession) -> None:
    """`as_of` is what the retention screen says it is looking at."""
    status = await privacy_service.retention_status(db_session)
    assert status["as_of"] == pharmacy_today().isoformat()


def test_the_staff_window_ends_on_the_pharmacy_day() -> None:
    """A manager asking for "today" means the pharmacy's today, and the default window says so."""
    _, end = staff_service._window(None, None)
    assert end == pharmacy_today()


@pytest.mark.parametrize(
    "module",
    [
        "services/inventory_service.py",
        "services/catalog_price_service.py",
        "routers/catalog_pipeline.py",
    ],
)
def test_the_module_never_reads_the_host_clock(module: str) -> None:
    """SOURCE proof for the three whose behaviour needs a batch, a price write or an HTTP body."""
    offenders = [
        f"{module}:{number}"
        for number, line in enumerate((_SRC / module).read_text(encoding="utf-8").splitlines(), 1)
        if _NAIVE.search(line)
    ]
    assert not offenders, (
        "this module computes a calendar date from the host clock; use pharmacy_today(): "
        + ", ".join(offenders)
    )
