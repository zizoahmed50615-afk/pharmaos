"""What a production trust set may contain - the decision, with no dependencies.

This is the wall's logic in a module that imports nothing but the standard library, for one reason: the
guard that checks the wall has to be able to RUN it. vendor_key.py imports pharmaos_api.config, which needs
pydantic-settings, so a check without the API's dependencies could only read the source and look for
identifiers - and it went red the moment the assertion moved house, which is a guard measuring a location
rather than a behaviour. A rule that has to be read to be trusted is not a check.

So the decision lives here, the assertion calls it, and check:rehearsal-key calls it too, with no API
dependencies installed.
"""

from __future__ import annotations

from typing import Iterable


def refusal_reason(live_kids: Iterable[str], vendor_kid: str) -> str | None:
    """Why a production process must refuse this trust set, or None if it may start.

    Two conditions, and the second is the one that matters: counting entries is not enough. This tree's ring
    was a single entry holding a development keypair, and a count would have called that correct. The vendor
    kid is named, so a one-entry ring holding a key we can sign against refuses on identity.
    """
    kids = sorted(k for k in live_kids)
    if len(kids) != 1:
        return (
            "refusing to start: the vendor trust set carries "
            f"{len(kids)} key(s) ({', '.join(kids) or 'none'}) in a production process. "
            "A production build trusts exactly one key, and a build with none refuses to verify."
        )
    if vendor_kid not in kids:
        return (
            f"refusing to start: the vendor trust set carries {', '.join(kids)}, not the vendor kid "
            f"({vendor_kid or 'not baked'}). The vendor keypair has to be generated offline and baked; "
            "until it is, this build refuses to verify rather than trusting a key we can sign against."
        )
    return None
