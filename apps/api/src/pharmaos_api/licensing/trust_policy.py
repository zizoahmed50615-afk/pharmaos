"""What a production trust set may contain - the decision, with no dependencies.

This is the wall's logic in a module that imports nothing but the standard library, for one reason:
the
guard that checks the wall has to be able to RUN it. vendor_key.py imports pharmaos_api.config,
which needs
pydantic-settings, so a check without the API's dependencies could only read the source and look for
identifiers - and it went red the moment the assertion moved house, which is a guard measuring a
location
rather than a behaviour. A rule that has to be read to be trusted is not a check.

So the decision lives here, the assertion calls it, and check:rehearsal-key calls it too, with no
API dependencies installed.

THE RULE, AND WHY IT IS NOT A COUNT. Counting entries was the first version and it asked the wrong
question:
this tree's ring was a single entry holding a development keypair, and a count of one called that
correct.
What a production build may carry is three clauses:

  * not empty - a build with no vendor key verifies no licence at all;
  * VENDOR_KID is in it - the kid whose private half the business holds;
  * none of HELD_KIDS is in it - the kids whose private halves sit in this sandbox or in devtools.

THE SET MAY CARRY MORE THAN ONE VENDOR KID, and that is not a hole. A licence carries the kid that
signed
it and verification resolves the key by that kid, so a build trusting an old and a new vendor kid
opens both
files: that is what a rotation needs. The size of the set was only ever a proxy for "is one of them
ours",
and the third clause asks that question directly.
"""

from __future__ import annotations

from collections.abc import Iterable

# THE KEYS WE HOLD, by kid. A production trust set must never contain one: their private halves are
# in this sandbox, or were generated on a build machine for the rehearsal device and our own demos,
# so a build that trusted one could be licensed by us and would not be checking the business's
# signature at all. THIS IS THE RUNTIME'S COPY OF devtools/dev_keys.py's DEV_KIDS. That module
# cannot be imported from here: it lives outside the package on purpose, and this one has to stay
# dependency-free so a gate with no API dependencies can run it. tests/test_vendor_key_trust.py
# asserts the two sets are equal and tools/design-rules/check-rehearsal-key.mjs compares them, so a
# key added to one and not the other is red rather than silent.
HELD_KIDS: frozenset[str] = frozenset({"2b5c2c97", "5d94b0e5", "1dfa6b0b"})

# THE KIDS A BUILD MAY CARRY BESIDE VENDOR_KID, and the only ones. A rotation bakes the outgoing
# vendor kid next to the incoming one so a licence signed before the rotation still opens; the
# outgoing kid is declared HERE when that happens, and the publish gate
# (tools/check-packaged-trust.mjs) refuses a trust set carrying any kid that is neither VENDOR_KID
# nor on this list.
#
# WHY A LIST AND NOT "ANYTHING WE DO NOT HOLD". The first version of that gate refused only
# HELD_KIDS, which is a denylist: it passes every key nobody has thought of, including one generated
# inside a build job minutes earlier. On 30 Dec 2026 that mattered - a rehearsal build carrying a
# throwaway keypair would have been indistinguishable at the publish gate from the artifact a
# pharmacy downloads, because the throwaway kid is by definition not in HELD_KIDS. The allowlist
# closes it: a build is publishable only if every kid in it is one this business deliberately put
# there.
#
# EMPTY TODAY, and that is the honest state: no rotation has happened. Adding a kid here is the act
# of starting one.
ROTATION_KIDS: frozenset[str] = frozenset()


def refusal_reason(
    live_kids: Iterable[str],
    vendor_kid: str,
    held_kids: Iterable[str] = HELD_KIDS,
) -> str | None:
    """Why a production process must refuse this trust set, or None if it may start.

    Three clauses, and the second and third are the ones that matter: a set with no vendor kid is a
    build
    that verifies nobody, and a set carrying a key we hold is a build that verifies us.
    """
    kids = sorted(set(live_kids))
    if not kids:
        return (
            "refusing to start: the vendor trust set carries 0 key(s) (none) in a production "
            "process. "
            "A production build trusts the vendor key, and a build with none refuses to verify."
        )
    if vendor_kid not in kids:
        return (
            f"refusing to start: the vendor trust set carries {', '.join(kids)}, not the vendor "
            f"kid "
            f"({vendor_kid or 'not baked'}). The vendor keypair has to be generated offline and "
            f"baked; "
            "until it is, this build refuses to verify rather than trusting a key we can sign "
            "against."
        )
    held = sorted(set(held_kids).intersection(kids))
    if held:
        return (
            f"refusing to start: the vendor trust set carries {', '.join(held)}, a key we hold "
            "(its private half is in this sandbox or in devtools). A production build verifies the "
            "vendor's "
            "signature, and no signature we could make ourselves."
        )
    return None
