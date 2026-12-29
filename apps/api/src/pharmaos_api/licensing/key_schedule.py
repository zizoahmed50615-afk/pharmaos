(
    """Which release first trusts a licence key - the fact an unknown kid needs.

A licence signed with a kid this build does not trust is not a damaged file. It is a file from"""
    """ the
future. The pharmacy holding it was told "The license file is invalid", re-sent the same"""
    """ bytes, and got
the same answer: the file is fine and the build is older than the key that signed it."""
    """ Blaming the file
costs a support call and buys nothing, because the remedy is an update, not a new licence.

THE VERSION CANNOT COME FROM THE FILE. The container is a closed contract - an unknown field"""
    """ is refused -
so teaching an old build a new field is the same defect in a different place: the file would"""
    """ stop being
readable by the builds that can read everything else in it. The fact is baked instead, beside"""
    """ the trust
set, from installer/licence-key-schedule.json at packaging time:

    {"2b5c2c97": "1.0.0", "1dfa6b0b": "1.3.0"}

A build that predates a rotation does not carry the new kid's entry and cannot: the entry is"""
    """ written when
the rotation is planned. So there are two sentences. The first names the release that can read"""
    """ the file.
The second names the version the build IS and says the file came after it - the honest answer"""
    """ when the
release number was never measured, because naming a version nobody wrote down is the same defect"""
    """ as
calling the file invalid: a plausible sentence that is not true.
"""
)

from __future__ import annotations

# kid -> the first PharmaOS version whose trust set carries it. Filled at packaging, like the trust
# set itself, and empty in source: a build with no schedule says the second sentence, which is true.
LICENCE_KEY_TRUSTED_FROM: dict[str, str] = {}


def build_version() -> str:
    """The version of the build that is refusing the file."""
    from pharmaos_api import __version__

    return __version__


def trusted_from(kid: str) -> str | None:
    """The first release that trusts ``kid``, or None when this build has no entry for it."""
    version = LICENCE_KEY_TRUSTED_FROM.get(kid)
    return version or None


def unknown_kid_details(kid: str) -> dict[str, str]:
    """The structured facts the screen needs, so it does not parse a sentence."""
    readable = trusted_from(kid)
    details = {"kid": kid, "build_version": build_version()}
    if readable is not None:
        details["readable_from_version"] = readable
    return details


def unknown_kid_message(kid: str, *, version: str | None = None) -> str:
    (
        """What a licence signed by an unknown kid actually means, in the vendor's words.

    Used by the API envelope (the installer, the CLI and the support bundle read it) and"""
        """ mirrored by the
    activation screen in both languages. The words are asserted by tests in both places, because a
    message that says the file is broken is a defect and not copy.
    """
    )
    build = version or build_version()
    readable = trusted_from(kid)
    if readable is not None:
        return (
            f"This licence file is not damaged: it was signed with key {kid}, "
            f"which this version of "
            f"PharmaOS ({build}) does not know yet. PharmaOS {readable} or later can read it. "
            f"Install "
            f"that update, then open the same file again - the file itself needs no replacement."
        )
    return (
        f"This licence file is not damaged: it was signed with key {kid}, "
        f"which this version of "
        f"PharmaOS ({build}) does not know yet. The file was signed after this build was "
        f"released, so "
        f"what it needs is a newer PharmaOS, not a new file: install the latest update "
        f"and open the same "
        f"file again. If no update is offered, quote key {kid} to support."
    )
