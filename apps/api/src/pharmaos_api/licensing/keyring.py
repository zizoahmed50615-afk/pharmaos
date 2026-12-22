"""Kid-addressed public-key set for licence verification (P4 §2 — rotation).

A build accepts a SET of vendor public keys, each addressed by its kid. One kid
is the current signing kid; any others are kept so a licence signed before a
rotation still opens on a build that has already rotated.

Why a set and not one key: the build used to hold a single PEM plus a kid set
that could only ever contain that one kid. Rotating the signing key meant every
licence signed by the old key stopped verifying on the new build — every
customer stranded at the next update. A licence carries the kid that signed it,
so a build that trusts both kids verifies both files, and the old kid is retired
only once no live licence depends on it (the vendor ledger answers that).

Fail-closed rules, and why each one is a refusal rather than a fallback:

  * A kid absent from the set is refused with reason ``unknown_kid``. Never
    "try the other key": a wrong key turns "this licence was signed by a build
    we no longer trust" into ``bad_signature``, and the support desk cannot tell
    that apart from a corrupt file.
  * ``unknown_kid`` is NOT "the file is invalid". The file is intact and this
    build is older than the key that signed it, so the refusal carries the words
    that say so and the version that can read it (licensing/key_schedule.py). A
    pharmacy told its file is broken re-sends the same bytes and gets the same
    answer; the remedy is an update, and only a sentence that names it can lead
    there.
  * An empty set refuses every file. An unbaked build licenses nobody, which is
    the documented pre-launch state, not a runtime fallback.
  * A key that is not Ed25519 is refused at construction, not at verification.
"""

from collections.abc import Mapping

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from pharmaos_api.errors import ErrorCode
from pharmaos_api.licensing.errors import LicensingError

KID_MAX = 16


def _load_pem(pem: str) -> Ed25519PublicKey:
    try:
        key = serialization.load_pem_public_key(pem.encode("ascii"))
    except Exception as exc:  # malformed PEM is a build defect, not a licence defect
        raise LicensingError(ErrorCode.LICENSE_STATE_ERROR, "vendor_key_unreadable") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise LicensingError(ErrorCode.LICENSE_STATE_ERROR, "vendor_key_not_ed25519")
    return key


def _check_kid(kid: str) -> str:
    if not isinstance(kid, str) or not kid.isascii() or not (1 <= len(kid) <= KID_MAX):
        raise LicensingError(ErrorCode.LICENSE_STATE_ERROR, "vendor_key_bad_kid")
    return kid


class LicenseKeyRing:
    """Immutable kid → Ed25519 public key set (insertion order = trust order)."""

    __slots__ = ("_keys",)

    def __init__(self, keys: Mapping[str, Ed25519PublicKey]) -> None:
        if not keys:
            raise LicensingError(ErrorCode.LICENSE_STATE_ERROR, "vendor_key_not_baked")
        built: dict[str, Ed25519PublicKey] = {}
        for kid, key in keys.items():
            _check_kid(kid)
            if not isinstance(key, Ed25519PublicKey):
                raise LicensingError(ErrorCode.LICENSE_STATE_ERROR, "vendor_key_not_ed25519")
            built[kid] = key
        self._keys = built

    @classmethod
    def from_pem_map(cls, mapping: Mapping[str, str | None]) -> "LicenseKeyRing":
        """Build from ``{kid: PEM}``; a ``None`` value is an unfilled rotation
        slot (the build ships without trusting it) and is skipped."""
        return cls({kid: _load_pem(pem) for kid, pem in mapping.items() if pem is not None})

    @classmethod
    def from_single(cls, kid: str, key: Ed25519PublicKey) -> "LicenseKeyRing":
        return cls({kid: key})

    def resolve(self, kid: str) -> Ed25519PublicKey:
        (
            """The key for ``kid``, or a refusal that says which version can read the file.

        The error code stays E-LIC-003 because the client branches on it and the HTTP"""
            """ status does not
        change: a file this build cannot read is still a 400."""
            """ What changes is the sentence and the
        details - the file is not damaged, the build is behind, and here is the release"""
            """ that reads it.
        """
        )
        key = self._keys.get(kid)
        if key is None:
            from pharmaos_api.licensing.key_schedule import unknown_kid_details, unknown_kid_message

            raise LicensingError(
                ErrorCode.LICENSE_INVALID_SIGNATURE,
                "unknown_kid",
                message=unknown_kid_message(kid),
                details=unknown_kid_details(kid),
            )
        return key

    def kids(self) -> frozenset[str]:
        return frozenset(self._keys)

    def primary_kid(self) -> str:
        """The first kid in the set — the current signing kid by convention."""
        return next(iter(self._keys))

    def __len__(self) -> int:
        return len(self._keys)

    def __contains__(self, kid: object) -> bool:
        return kid in self._keys

    def __repr__(self) -> str:  # never print key material
        return f"LicenseKeyRing(kids={sorted(self._keys)!r})"
