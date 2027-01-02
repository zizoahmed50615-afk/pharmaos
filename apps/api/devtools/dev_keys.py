"""The keys we hold - DEVELOPMENT ONLY, and OUTSIDE THE PACKAGE so a wheel cannot contain them.

IT LIVES AT apps/api/devtools/, NOT IN src/pharmaos_api/. The import graph was the first boundary
and it was not enough: an unimported module is still a file on disk, and setuptools' packages.find
ships everything under src/. A wheel built from the tree that carried this module inside the package
contained the rehearsal PEM, whatever the import graph said. Excluding it in pyproject.toml would be
a build setting that the first person to add a subpackage can undo; being outside the package makes
the absence structural.

The rehearsal licence key - DEVELOPMENT ONLY, by import graph rather than by flag.

It used to live in vendor_key.py's dict with a comment saying it must never reach the release
branch. The comment named a gate, that gate was one of nine nothing ever invoked, and so the rule
was enforced by a sentence. This module is the replacement.

Nothing in the production import graph may import this file, and
tools/design-rules/check-rehearsal-key.mjs walks that graph rather than grepping for the string.
Only a development entrypoint and the test conftest import it, and they call trust_rehearsal_key()
explicitly - a flag would be a thing somebody can set, while an import is a thing that is either in
the process or is not.

The private half of this key lives in the sandbox's ~/.pharmaos-vendor and is never committed.
"""

from __future__ import annotations

import os

# THE THREE KEYS WE HOLD, by kid. Only this module names them, and only a development process
# imports it.
# Every kid in DEV_LICENSE_PUBLIC_KEYS must appear here: this set is what a production trust set is
# checked against, so a key missing from it is a key the check cannot catch. The sandbox issuer's
# kid
# (1dfa6b0b) was added to the map below on 19 Dec and not to this set, which is how it escaped.
DEV_KIDS: frozenset[str] = frozenset({"2b5c2c97", "5d94b0e5", "1dfa6b0b"})

# THE TWO KEYS WE HOLD, and neither may appear in a production trust set. The development keypair
# was
# generated on a build machine so the rehearsal device and our own demos could be licensed; the
# rehearsal
# key was generated in the design sandbox. Both private halves are outside the repo.

DEV_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {
    "2b5c2c97": """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAcEHz9KFe//VXO09harHcdQDD+cqTWFOKFKSuOS8+X0k=
-----END PUBLIC KEY-----
""",
    # THE SANDBOX'S OWN ISSUER (19 Dec). The development machine that runs the design sandbox
    # issues its licences with the key whose kid is 1dfa6b0b; its private half lives at
    # /tmp/lic/issuer.plkey and the licence it signed at /tmp/lic/device.license. Without this
    # entry a licence signed on that machine activates nowhere: the file parses, the signature
    # verifies against nothing, and the API answers unknown_kid. Dev-only, like the two above,
    # and outside the package so no production path can reach it.
    "1dfa6b0b": """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAn9rGZ6EaTIz+/C60AWx332PpLiRJgy5l9/Q49PaniSU=
-----END PUBLIC KEY-----
""",
}

REHEARSAL_LICENSE_PUBLIC_KEY: dict[str, str | None] = {
    "5d94b0e5": """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEATh1i/COkekUYmlfcpylfFLzehDLloRurqBX+/zmrM/w=
-----END PUBLIC KEY-----
""",
}


def trust_rehearsal_key(pems: dict[str, str | None]) -> dict[str, str | None]:
    """Add the rehearsal key to a PEM map, in a development process, explicitly.

    Takes the map rather than a ring so a dev entrypoint can merge it before the ring is built,
    which keeps the production path (vendor_key_ring()) free of any knowledge of this file.
    """
    from pharmaos_api.config import is_production_process

    if is_production_process():
        raise RuntimeError("refusing to trust the rehearsal key in a production process")
    # THE SECOND LOCK, and the only place a flag belongs: it can gate a key that is dev-only anyway,
    # so it
    # cannot be the mechanism - being outside the package is - but it does mean a development
    # process has to
    # say so out loud rather than inherit the key from a shell it did not read.
    if os.environ.get("PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY") != "1":
        raise RuntimeError(
            "refusing to trust the rehearsal key: set PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY=1 in the "  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
            "development process that needs the rehearsal device licensed"
        )
    return {**pems, **DEV_LICENSE_PUBLIC_KEYS, **REHEARSAL_LICENSE_PUBLIC_KEY}
