"""Vendor license-signing public key — baked at build time (P4 §2).

The owner generates the Ed25519 keypair ONCE with `license-cli init`; the public
PEM is baked here and the private half is a PLKEY1 file that lives outside every
tree. Every verification path fails closed on an unbaked or wrong set: no
licence parses and the device stays unlicensed, and shipping without the baked
key is a packaging-gate failure (P5-M5). Until 23 Dec 2026 the map below was
empty and that was the documented pre-launch state; the keypair now exists, so
the state is "baked", and a build that carries it refuses to verify a licence
signed by any other key.
"""

import logging

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from pharmaos_api.config import is_production_process
from pharmaos_api.licensing.keyring import LicenseKeyRing
from pharmaos_api.licensing.update_errors import UPDATE_KEY_NOT_BAKED, UpdateVerificationError

logger = logging.getLogger(__name__)

VENDOR_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {
    # THE VENDOR KEY, BAKED. Generated 23 Dec 2026 with `pharmaos-license init` on the operator's
    # box; the
    # private half is a PLKEY1 file (scrypt + AES-256-GCM, passphrase-held) that lives in the
    # owner's vault and
    # in no tree, commit, patch, log or sandbox file. This map carries the public half and nothing
    # else.
    #
    # IT WAS EMPTY UNTIL THIS KEY EXISTED, and that was the honest state: fail closed, no licence
    # parses. It was
    # also the state the installer rehearsal kept dying on - the packaged API refused to start with
    # "the vendor
    # trust set carries 0 key(s) (none) in a production process", so the artifact we built could not
    # run at all.
    # A build that cannot verify one licence is not shippable, which is what
    # tools/check-packaged-trust.mjs
    # refuses at publish time.
    #
    # WHY A MAP AND NOT ONE VALUE. A licence carries the kid that signed it and verification
    # resolves the key BY
    # that kid (licensing/keyring.py). Rotation - and any second vendor key the business ever holds
    # - is one
    # more entry here, and every licence signed by either kid keeps opening on a build that carries
    # both.
    # Nothing has to be replaced to add one.
    #
    # WHAT A PRODUCTION BUILD MAY CARRY IS NOT THIS COMMENT'S JOB. The rule is
    # licensing/trust_policy.py: the
    # vendor kid has to be present and no key we hold may be. That second clause is what stops a
    # build from
    # verifying a licence we signed ourselves, and it is checked by running the rule, not by reading
    # this file.
    "35a6ff5e": """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAWKAu1l6aqin0xp+hhYx/DUgB7zk47zMp5+jPSbDINGg=
-----END PUBLIC KEY-----
""",
}

# THE VENDOR KID, NAMED. The kid whose private half the business holds and nobody here does. A
# production
# build refuses to start unless this kid is in the map above (trust_policy.refusal_reason), so a
# public half
# baked without its kid is a build that refuses rather than a build that trusts the wrong thing.
VENDOR_KID = "35a6ff5e"


def vendor_key_ring() -> LicenseKeyRing:
    """The baked key set, addressed by kid — the ONE verification entry point.

    Fail-closed: an empty or unbaked set raises, and no licence can parse. That is the documented
    pre-launch state, not a runtime fallback.

    IT READS THIS DICT AND NOTHING ELSE. No environment variable, no flag, no conditional import.
    The
    rehearsal key used to live in this dict behind a comment that said it must never reach the
    release
    branch, and the comment was the only thing enforcing it; the key now lives outside the package,
    in
    apps/api/devtools/dev_keys.py, which no production module imports.

    AND IN PRODUCTION IT REFUSES BEFORE IT RETURNS. Every verification path goes through this
    function, so
    asserting here means there is no code path that verifies a licence against a trust set that is
    not the
    vendor key - not a router, not a scheduler, not a script. The startup assertion covers serving;
    this
    covers everything else that might verify without serving.
    """
    assert_vendor_trust_set_in_production()
    return LicenseKeyRing.from_pem_map(VENDOR_LICENSE_PUBLIC_KEYS)


def assert_vendor_trust_set_in_production(keys: dict[str, str | None] | None = None) -> None:
    """THE WALL, not the early warning.

    In production the trust set carries VENDOR_KID and none of the keys we hold. Counting entries
    was the
    first rule and it was the wrong question: this tree's ring was one entry holding a development
    keypair,
    and a count of one called that correct. The rule names the kids instead - the vendor kid must be
    in the
    set, and no kid we hold may be - so a set of two vendor kids is a rotation and a set carrying
    ours is a
    refusal.

    It runs in the lifespan startup handler rather than at import, because refusing to SERVE is the
    requirement and refusing to IMPORT is broader than it: an installer's migration step and OpenAPI
    generation must still be able to import the module in a tree with no vendor key.

    Takes the set as an argument so the gate can prove it refuses a planted set rather than reading
    this file
    and believing it.
    """
    if not is_production_process():
        return

    from pharmaos_api.licensing.trust_policy import refusal_reason

    trust = VENDOR_LICENSE_PUBLIC_KEYS if keys is None else keys
    live = {kid: pem for kid, pem in trust.items() if pem is not None}
    logger.info("vendor trust set at startup: %s", ", ".join(sorted(live)) or "none")
    # THE DECISION IS IN trust_policy, WHICH IMPORTS NOTHING. The guard runs that module rather than
    # reading
    # this file for identifiers: it went red the night the assertion moved, which is what a check
    # coupled to a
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
