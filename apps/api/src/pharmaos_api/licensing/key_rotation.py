(
    """A key rotation is a two-release process, and this module is the rule that makes it one.

THE FAILURE THIS PREVENTS. A licence is signed with a kid. A build verifies it only if that kid"""
    """ is in its
baked trust set. So a licence signed with a kid the previous release does not carry is unreadable"""
    """ on every
device that has not updated yet - and in the joint case it is worse than unreadable. The update"""
    """ that would
teach the device the new licence kid is itself signed with a new update kid, which the old build"""
    """ also does
not trust. The device cannot read the licence and cannot verify the update that would fix it."""
    """ The pharmacy
owns a machine that has locked itself out of its own software, and nothing the vendor can send"""
    """ afterwards
opens it, because every route forward is signed with a key that machine has never heard of.

THE INVARIANT, one sentence: no release may SIGN with a key the previous release does not"""
    """ already trust.
A release may ADD a kid to its trust set - that is the bridge, and it is the only way a device in"""
    """ the field
learns the next key. It may switch to signing with that kid only in the release after the bridge."""
    """ The rule
is the same for both keys, which is why one function answers for both, and it is checked at both"""
    """ places a
release can introduce a key: signing an update manifest (scripts/sign_update_manifest.py) and"""
    """ planning a
rotation (scripts/rotate_licence_key.py).

THE PREVIOUS RELEASE IS READ OUT OF GIT, not out of a file beside us. "What does the last"""
    """ release trust" is
a fact about a ref. A working tree that has already been edited says what this release will"""
    """ trust, which is
the question that is never in doubt.
"""
)

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

VENDOR_KEY_PATH = "apps/api/src/pharmaos_api/licensing/vendor_key.py"
VERSION_PATH = "apps/api/src/pharmaos_api/__init__.py"

_ENTRY = re.compile(r'^\s+"([0-9a-fA-F]{4,16})":\s*(.*)$', re.M)
_QUOTED_KID = re.compile(r'"([0-9a-fA-F]{4,16})"')
_VENDOR_KID = re.compile(r'^VENDOR_KID\s*=\s*"([^"]*)"', re.M)
_UPDATE_PEM = re.compile(r'^UPDATE_PUBLIC_KEY_PEM:\s*str\s*\|\s*None\s*=\s*(.+)$', re.M)
_UPDATE_KIDS = re.compile(r'^UPDATE_ACCEPTED_KIDS:\s*frozenset\[str\]\s*=\s*(.+)$', re.M)


@dataclass(frozen=True)
class ReleaseKeys:
    """What one release trusts and what it signs with - the whole of the question."""

    ref: str
    version: str
    licence_kids: frozenset[str] = frozenset()
    signing_licence_kid: str = ""
    update_kids: frozenset[str] = frozenset()
    update_pem_baked: bool = False
    extra: dict[str, str] = field(default_factory=dict, compare=False)

    def describe(self) -> str:
        return (
            f"{self.ref} (PharmaOS {self.version or 'unversioned'}): signs licences with "
            f"{self.signing_licence_kid or 'no kid'}, verifies licences with "
            f"{', '.join(sorted(self.licence_kids)) or 'nothing'}, accepts update keys "
            f"{', '.join(sorted(self.update_kids)) or 'none'}"
        )


def parse_release_keys(
    source: str, *, ref: str, version: str = ""
) -> ReleaseKeys:
    (
        """Read a ``vendor_key.py`` as the release it produces would behave.

    Parsed from the source rather than imported: the file on a ref is a string, and importing"""
        """ the previous
    release's module would mean importing two versions of the same package into one process.
    """
    )
    body = source
    start = source.find("VENDOR_LICENSE_PUBLIC_KEYS")
    end = source.find("def vendor_key_ring")
    if start >= 0 and end > start:
        body = source[start:end]
    licence_kids = set()
    for match in _ENTRY.finditer(body):
        value = match.group(2).strip()
        # A ``None`` value is an unfilled rotation slot: the build ships without trusting it.
        if value in ("", "None") or value.startswith("#"):
            continue
        licence_kids.add(match.group(1))

    vendor_kid = (_VENDOR_KID.search(source) or [None, ""])[1]  # type: ignore[index]

    update_pem_match = _UPDATE_PEM.search(source)
    update_pem = (update_pem_match.group(1).strip() if update_pem_match else "None")
    update_kids: set[str] = set()
    update_kids_match = _UPDATE_KIDS.search(source)
    if update_kids_match:
        update_kids = set(_QUOTED_KID.findall(update_kids_match.group(1)))

    return ReleaseKeys(
        ref=ref,
        version=version,
        licence_kids=frozenset(licence_kids),
        signing_licence_kid=vendor_kid,
        update_kids=frozenset(update_kids),
        update_pem_baked=update_pem not in ("None", ""),
    )


def _git_show(ref: str, path: str, repo_root: Path) -> str:
    # S603 and S607 are false positives here, in the form this repo already uses: the command is a
    # fixed argv list whose only outside values are a git ref and a path the release tooling chose,
    # and "git" is taken from PATH on purpose so the operator's own git runs.
    # A `git show` that hangs - a lock held by another process, a filesystem that stopped
    # answering, a credential prompt on a tty we did not expect - would block the rotation with
    # no way for the caller to tell a hang from slow work. test_no_unbounded_subprocess is right:
    # every call needs a ceiling, so this one has 30 seconds and says so when it fires.
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv; ref and path are the caller's
            [  # noqa: S607 - "git" from PATH is intended; this runs on the operator's machine
                "git",
                "show",
                f"{ref}:{path}",
            ],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except subprocess.TimeoutExpired as exc:
        raise RotationError(
            f"git show {path} on {ref} did not answer within 30 seconds"
        ) from exc

    stderr = result.stderr.strip()
    if result.returncode != 0:
        raise RotationError(
            f"cannot read {path} on {ref}: "
            f"{stderr.splitlines()[0] if stderr else 'git show failed'}"
            " - the previous release is what the rule compares against, so a release cannot be "
            "checked"
            " without it. Fetch the ref (git fetch origin) or name the release tag explicitly."
        )
    return result.stdout


class RotationError(RuntimeError):
    """A rotation could not be read, planned or proven."""


def read_release_keys(ref: str, *, repo_root: Path) -> ReleaseKeys:
    """What the release at ``ref`` trusts, read from git."""
    source = _git_show(ref, VENDOR_KEY_PATH, repo_root)
    version = ""
    try:
        init = _git_show(ref, VERSION_PATH, repo_root)
    except RotationError:
        init = ""
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', init, re.M)
    if match:
        version = match.group(1)
    return parse_release_keys(source, ref=ref, version=version)


def working_tree_keys(*, repo_root: Path, version: str = "") -> ReleaseKeys:
    """What the tree being packaged will trust."""
    source = (repo_root / VENDOR_KEY_PATH).read_text(encoding="utf-8")
    if not version:
        match = re.search(
            r'^__version__\s*=\s*"([^"]+)"',
            (repo_root / VERSION_PATH).read_text(encoding="utf-8"),
            re.M,
        )
        version = match.group(1) if match else ""
    return parse_release_keys(source, ref="this tree", version=version)


def _joint_refusal(previous: ReleaseKeys, current: ReleaseKeys, new_update_kid: str) -> str:
    # S608 is a false positive here: the text the SQL heuristic matches ("update ... set") is
    # English prose in a refusal sentence - the words are "the update signing key" and "the trust
    # set" - and no SQL is built or executed here.
    return (
        f"refusing to release PharmaOS "  # noqa: S608 - English prose, no SQL built here
        f"{current.version or current.ref}: "
        f"it rotates the licence signing key AND the update signing key in the same release. "
        f"A device on {previous.ref} (PharmaOS {previous.version or 'unversioned'}) verifies "
        f"licences with {', '.join(sorted(previous.licence_kids)) or 'nothing'} and accepts "
        f"update keys {', '.join(sorted(previous.update_kids)) or 'none'}: it cannot read a "
        f"licence signed with {current.signing_licence_kid}, and it cannot verify the update "
        f"that would teach it that kid, because that package's manifest is signed with "
        f"{new_update_kid}. The device is then locked out of its own software with no route "
        f"back - every later package is signed with a key it has never heard of. Do it in two "
        f"releases instead: ship {current.version or 'this release'} as a BRIDGE that adds "
        f"{current.signing_licence_kid} to the trust set and keeps signing with the old key "
        f"({previous.signing_licence_kid or 'unchanged'}), and package it with the OLD update "
        f"key ({', '.join(sorted(previous.update_kids)) or 'unchanged'}). Move the signing kids "
        f"in the release after the bridge, once devices have taken it."
    )


def _licence_refusal(previous: ReleaseKeys, current: ReleaseKeys) -> str:
    return (
        f"refusing to sign licences with kid {current.signing_licence_kid} in PharmaOS "
        f"{current.version or current.ref}: {previous.ref} (PharmaOS "
        f"{previous.version or 'unversioned'}) does not trust it - that release verifies "
        f"licences with {', '.join(sorted(previous.licence_kids)) or 'nothing'}. A licence "
        f"issued today would not open on a device that has not updated yet, and the pharmacy "
        f"would read that as its own file being broken. Ship {current.version or 'this release'} "
        f"as a BRIDGE: add {current.signing_licence_kid} to the trust set and keep signing with "
        f"the old key ({previous.signing_licence_kid or 'unchanged'}). Sign with "
        f"{current.signing_licence_kid} from the release AFTER the bridge, once the bridge has "
        f"been taken by the devices that hold a licence."
    )


def _update_refusal(previous: ReleaseKeys, current: ReleaseKeys, new_update_kid: str) -> str:
    return (
        f"refusing to sign update packages with kid {new_update_kid} in PharmaOS "
        f"{current.version or current.ref}: {previous.ref} (PharmaOS "
        f"{previous.version or 'unversioned'}) accepts update keys "
        f"{', '.join(sorted(previous.update_kids)) or 'none'} only, so a device that has "
        f"not updated cannot verify the package - including the package that would have "
        f"taught it {new_update_kid}. Ship the release that adds {new_update_kid} to "
        f"UPDATE_ACCEPTED_KIDS signed with the OLD update key "
        f"({', '.join(sorted(previous.update_kids)) or 'unchanged'}), and sign with "
        f"{new_update_kid} from the release after it."
    )


def rotation_refusal(
    previous: ReleaseKeys,
    current: ReleaseKeys,
    *,
    signing_update_kid: str | None = None,
) -> str | None:
    (
        """Why this release must not be signed or packaged, or None when it may be.

    ``signing_update_kid`` is the kid the package's manifest is being signed with. Omit it"""
        """ when only the
    licence half is being judged (planning a rotation), pass it when a manifest is"""
        """ actually being signed.
    """
    )
    licence_new = bool(current.signing_licence_kid) and (
        current.signing_licence_kid not in previous.licence_kids
    )
    update_new = bool(signing_update_kid) and signing_update_kid not in previous.update_kids

    if licence_new and update_new:
        return _joint_refusal(previous, current, signing_update_kid or "")
    if licence_new:
        return _licence_refusal(previous, current)
    if update_new:
        return _update_refusal(previous, current, signing_update_kid or "")
    return None


@dataclass(frozen=True)
class BridgePlan:
    """What the bridge release must look like, and what it may not do yet."""

    licence_kids: tuple[str, ...]
    signing_licence_kid: str
    update_kids: tuple[str, ...]
    signing_update_kid: str
    new_licence_kid: str
    new_update_kid: str | None
    next_release_may_sign_licences_with: str
    note: str


def bridge_plan(
    previous: ReleaseKeys, *, new_licence_kid: str, new_update_kid: str | None = None
) -> BridgePlan:
    (
        """The bridge a rotation has to ship first: trust the new kid, still sign with the old one.

    THE BRIDGE IS WHAT GIVES A DEVICE IN THE FIELD A ROUTE FORWARD. It carries the new kid"""
        """ in its trust
    set, so the release after it can sign with that kid and every device that took the bridge"""
        """ can read
    the result. It is signed and packaged with the OLD keys, because the devices that need it"""
        """ are exactly
    the ones that do not trust the new ones yet.
    """
    )
    if not previous.signing_licence_kid:
        raise RotationError(
            f"{previous.ref} has no licence signing kid baked (VENDOR_KID is empty), so "
            f"there is nothing to "
            "rotate from: bake the vendor key first."
        )
    if new_licence_kid == previous.signing_licence_kid:
        raise RotationError(
            f"{new_licence_kid} is already the signing kid on {previous.ref}: this is not a "
            f"rotation."
        )
    if new_licence_kid in previous.licence_kids:
        raise RotationError(
            f"{previous.ref} already trusts {new_licence_kid}: the bridge has shipped, so "
            f"this release may "
            f"sign with {new_licence_kid} directly (rotation_refusal accepts it)."
        )
    old_update = sorted(previous.update_kids)
    if not old_update:
        raise RotationError(
            f"{previous.ref} accepts no update keys, so no device can verify the bridge package: "
            f"bake an "
            "update key before rotating anything."
        )
    if new_update_kid is not None and new_update_kid in previous.update_kids:
        raise RotationError(
            f"{previous.ref} already accepts update key {new_update_kid}: it is not new, so "
            f"there is nothing "
            "to bridge."
        )
    update_signing = old_update[0]
    if len(old_update) > 1:
        update_signing = old_update[0]
    return BridgePlan(
        licence_kids=(previous.signing_licence_kid, new_licence_kid),
        signing_licence_kid=previous.signing_licence_kid,
        update_kids=tuple(old_update),
        signing_update_kid=update_signing,
        new_licence_kid=new_licence_kid,
        new_update_kid=new_update_kid,
        next_release_may_sign_licences_with=new_licence_kid,
        note=(
            f"bridge: trust {previous.signing_licence_kid} and {new_licence_kid}, sign "
            f"licences with {previous.signing_licence_kid}, sign the package with update key "
            f"{update_signing} - the one {previous.ref} already accepts. The release after this "
            f"one may sign licences with {new_licence_kid}"
            + (
                f" and updates with {new_update_kid} once this bridge has been taken."
                if new_update_kid
                else "."
            )
        ),
    )


def bake_vendor_key(
    source: str,
    *,
    licence_keys: dict[str, str],
    vendor_kid: str,
    update_public_pem: str | None,
    update_kids: tuple[str, ...],
) -> str:
    (
        """Rewrite ``vendor_key.py`` with a given trust set - the bridge's, or a later release's.

    Deliberately textual and narrow: the file is a data declaration with long comments"""
        """ around it, and the
    comments are the reasoning that stops the next person reintroducing a fallback key. A"""
        """ rewrite that
    regenerated the file would throw them away.
    """
    )
    start = source.find("VENDOR_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {")
    if start < 0:
        raise RotationError(
            "vendor_key.py has no VENDOR_LICENSE_PUBLIC_KEYS declaration to rewrite"
        )
    open_brace = source.find("{", start)
    close_brace = source.find("\n}", open_brace)
    if close_brace < 0:
        raise RotationError("vendor_key.py's VENDOR_LICENSE_PUBLIC_KEYS has no closing brace")
    entries = "".join(
        f'\n    "{kid}": """{pem.strip()}\n""",' for kid, pem in licence_keys.items()
    )
    body = source[:open_brace] + "{" + entries + source[close_brace:]

    body = re.sub(
        r'^VENDOR_KID\s*=\s*"[^"]*"', f'VENDOR_KID = "{vendor_kid}"', body, count=1, flags=re.M
    )
    pem_line = "None" if update_public_pem is None else f'"""{update_public_pem.strip()}\n"""'
    body = re.sub(
        r"^UPDATE_PUBLIC_KEY_PEM:\s*str\s*\|\s*None\s*=\s*.+$",
        f"UPDATE_PUBLIC_KEY_PEM: str | None = {pem_line}",
        body,
        count=1,
        flags=re.M,
    )
    kids = ", ".join(f'"{kid}"' for kid in update_kids)
    body = re.sub(
        r"^UPDATE_ACCEPTED_KIDS:\s*frozenset\[str\]\s*=\s*.+$",
        f"UPDATE_ACCEPTED_KIDS: frozenset[str] = frozenset({{{kids}}})",
        body,
        count=1,
        flags=re.M,
    )
    return body
