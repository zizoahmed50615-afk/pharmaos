"""A boot that raises tamper writes its reasons to the log, not only to a table.

A pharmacy cannot read license_clock_events. The only place a support call can find out why a
device is locked is the log, and before this the incidents were never logged at all.
"""

import logging
from datetime import UTC, datetime

from pharmaos_api.licensing.state import evaluate_license
from tests.licensing.helpers import make_vendor_key
from tests.licensing.test_license_state import FakeStore


async def test_the_reasons_for_a_tamper_boot_are_in_the_log(
    licensing_fresh, keystore_per_test, caplog
) -> None:
    store = FakeStore()
    now = datetime.now(UTC)
    for _ in range(2):
        await evaluate_license(
            licensing_fresh,
            public_key=make_vendor_key().public_key(),
            external_providers=[store],
            now_utc=now,
        )
    store._data = None
    with caplog.at_level(logging.INFO, logger="pharmaos_api.licensing.state"):
        out = await evaluate_license(
            licensing_fresh,
            public_key=make_vendor_key().public_key(),
            external_providers=[store],
            now_utc=now,
        )
    assert out.status == "tamper"
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "tamper raised" in logged
    assert "fake:wiped" in logged
