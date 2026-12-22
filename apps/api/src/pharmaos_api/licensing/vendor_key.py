"""Vendor license-signing public key — baked at build time (P4 §2).

The owner generates the Ed25519 keypair ONCE with `license-cli init` and
commits the public PEM here. Until it is set, every verification path fails
closed: no license can parse, the device stays unlicensed. That is a documented
pre-launch state — NOT a runtime fallback; shipping without the baked key is a
packaging-gate failure (P5-M5), and nothing can be tricked into accepting a
license while the key is unset (there is no key to verify against).
"""

import logging

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from pharmaos_api.config import is_production_process
from pharmaos_api.licensing.keyring import LicenseKeyRing
from pharmaos_api.licensing.update_errors import UPDATE_KEY_NOT_BAKED, UpdateVerificationError

logger = logging.getLogger(__name__)

VENDOR_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {
    # THE VENDOR KEY, SUPPLIED AT BUILD TIME AND NOWHERE ELSE.
    #
    # The business's root of trust is generated offline, on a machine that is not the build machine, with
    # the private half never in the repo. This map is where its public half lands when a build is packaged:
    # one kid, one PEM, and the packaging step fills it.
    #
    # IT IS EMPTY IN SOURCE AND THAT IS THE CORRECT PRE-LAUNCH STATE. An empty set fails closed - no
    # licence parses and the device stays unlicensed - which is a build that refuses to verify, and that is
    # shippable-looking and honest. What must never happen is a fallback to a development key to make a
    # screen work: two entries were in this map tonight, a development keypair and a rehearsal key whose
    # private half a sandbox holds, so a build from that tree accepted a licence signed by us and could not
    # verify a real customer licence because there was no vendor key at all. The absence is the point; the
    # fallback is the bug.
    #
    # The packaging gate (P5-M5) refuses to ship a build whose map is empty. It is
    # tools/check-packaged-trust.mjs, added 22 Dec 2026 because until then this sentence described a
    # mechanism that did not exist - and check-rehearsal-key.mjs next door, which judges the SOURCE
    # tree and rightly accepts an empty map as the pre-launch state, would have been cited as it.
}

# THE VENDOR KID, NAMED. The assertion does not merely count entries: a one-entry ring holding a key we can
# sign against is exactly the state this tree was in, and "exactly one key" would have passed it. The build
# refuses until this names the kid whose private half the business holds and nobody here does.
#
# Empty means the keypair has not been generated. That is not a TODO to fill with something that works.
VENDOR_KID = ""


def vendor_key_ring() -> LicenseKeyRing:
    """The baked key set, addressed by kid — the ONE verification entry point.

    Fail-closed: an empty or unbaked set raises, and no licence can parse. That is the documented
    pre-launch state, not a runtime fallback.

    IT READS THIS DICT AND NOTHING ELSE. No environment variable, no flag, no conditional import. The
    rehearsal key used to live in this dict behind a comment that said it must never reach the release
    branch, and the comment was the only thing enforcing it; the key now lives outside the package, in
    apps/api/devtools/dev_keys.py, which no production module imports.

    AND IN PRODUCTION IT REFUSES BEFORE IT RETURNS. Every verification path goes through this function, so
    asserting here means there is no code path that verifies a licence against a trust set that is not the
    vendor key - not a router, not a scheduler, not a script. The startup assertion covers serving; this
    covers everything else that might verify without serving.
    """
    assert_single_trusted_key_in_production()
    return LicenseKeyRing.from_pem_map(VENDOR_LICENSE_PUBLIC_KEYS)


def assert_single_trusted_key_in_production(keys: dict[str, str | None] | None = None) -> None:
    """THE WALL, not the early warning.

    In production the trust set carries exactly one key, and it is VENDOR_KID. Counting entries is not
    enough: this tree's ring was one entry holding a development keypair, and a count would have called that
    correct. A single-entry ring holding a key we hold refuses on the identity clause, which is why nothing
    here needs a list of the keys we hold.

    It runs in the lifespan startup handler rather than at import, because refusing to SERVE is the
    requirement and refusing to IMPORT is broader than it: an installer's migration step and OpenAPI
    generation must still be able to import the module in a tree with no vendor key.

    Takes the set as an argument so the gate can prove it refuses a planted set rather than reading this file
    and believing it.
    """
    if not is_production_process():
        return

    from pharmaos_api.licensing.trust_policy import refusal_reason

    trust = VENDOR_LICENSE_PUBLIC_KEYS if keys is None else keys
    live = {kid: pem for kid, pem in trust.items() if pem is not None}
    logger.info("vendor trust set at startup: %s", ", ".join(sorted(live)) or "none")
    # THE DECISION IS IN trust_policy, WHICH IMPORTS NOTHING. The guard runs that module rather than reading
    # this file for identifiers: it went red the night the assertion moved, which is what a check coupled to a
    # location does instead of measuring whether a production build refuses.
    reason = refusal_reason(live, VENDOR_KID)
    if reason is not None:
        raise RuntimeError(reason)


def vendor_public_key() -> Ed25519PublicKey:
    """The current signing kid's key (informational / legacy callers).

    Verification paths resolve the key BY the file's kid via `vendor_key_ring()`;
    this stays for code that only needs to know which key signs today.
    """
    ring = vendor_key_ring()
    return ring.resolve(ring.primary_kid())


def vendor_accepted_kids() -> frozenset[str]:
    """The baked accepted key IDs."""
    return frozenset(kid for kid, pem in VENDOR_LICENSE_PUBLIC_KEYS.items() if pem is not None)


# --- Update-package signing key (F-07b) --------------------------------------
#
# A key id separate from the licence key, on purpose: a licence key that leaks
# (or a licence file that is copied) must never be enough to publish an update,
# and an update key that has to be retired must not invalidate every licence on
# every device. Same Ed25519 shape, same fail-closed rule.
#
# Unbaked (None) is the documented pre-launch state: every update is refused
# until the owner bakes one. Baking it is this line plus the kid below, and
# nothing else in the verification path changes.
UPDATE_PUBLIC_KEY_PEM: str | None = None

UPDATE_ACCEPTED_KIDS: frozenset[str] = frozenset()


def update_public_key() -> Ed25519PublicKey:
    """The baked update key — fail-closed while the owner has not baked one."""
    if UPDATE_PUBLIC_KEY_PEM is None:
        raise UpdateVerificationError(UPDATE_KEY_NOT_BAKED, "update_public_key_not_baked")
    key = serialization.load_pem_public_key(UPDATE_PUBLIC_KEY_PEM.encode("ascii"))
    if not isinstance(key, Ed25519PublicKey):
        raise UpdateVerificationError(UPDATE_KEY_NOT_BAKED, "update_public_key_not_ed25519")
    return key


def update_accepted_kids() -> frozenset[str]:
    """The baked key ids an update signature may carry."""
    return UPDATE_ACCEPTED_KIDS
