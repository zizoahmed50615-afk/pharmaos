"""Create documents as if the device's clock read another day.

`business_day` is recorded when a document is issued and is NOT movable afterwards:
`forbid_financial_update()` allows `created_at` (and `status`, `customer_id`) to move
on an invoice, but not the day it belongs to. That is the rule, and a test that needs a
sale from last week must therefore create one issued last week rather than edit a
today's sale into the past - which is also what the reports now read.

Patching `pharmacy_today` in the service module is the seam: `create_sale` takes the
day from it once, records it on the invoice, and numbers the invoice in that day's
sequence, so the row this produces is exactly the row that device would have written.
"""

import contextlib
import datetime as dt
from collections.abc import Iterator

import pytest


@contextlib.contextmanager
def issued_on(day: dt.date) -> Iterator[None]:
    """Documents created inside this block belong to `day`."""
    from pharmaos_api.services import return_service, sales_service

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sales_service, "pharmacy_today", lambda: day)
        mp.setattr(return_service, "pharmacy_today", lambda: day)
        yield
