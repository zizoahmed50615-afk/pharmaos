(
    """A key rotation is two releases, and the rule is a refusal rather than a warning.

The failure these tests pin down: a licence signed with a kid the previous release does not"""
    """ trust, and an
update package signed with a kid it does not trust either. Each alone is survivable. Together"""
    """ they leave a
device in the field unable to read the licence it was just sent and unable to verify the update"""
    """ that would
teach it the key - locked out of its own software with no route back.

So every assertion here is about a REFUSAL: it names the two releases, it says what to do"""
    """ instead, and the
bridged sequence that does work is accepted.
"""
)

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pharmaos_api.licensing import key_rotation

OLD_LIC = "aaaa1111"
NEW_LIC = "bbbb2222"
OLD_UPD = "cccc3333"
NEW_UPD = "dddd4444"

OLD_PEM = "-----BEGIN PUBLIC KEY-----\nOLD-OLD-OLD\n-----END PUBLIC KEY-----"
NEW_PEM = "-----BEGIN PUBLIC KEY-----\nNEW-NEW-NEW\n-----END PUBLIC KEY-----"


def _vendor_key(
    *, licence_kids: dict[str, str], signing_kid: str, update_kids: tuple[str, ...] = ()
) -> str:
    """A vendor_key.py with the real constant shapes and the comments stripped to nothing."""
    entries = "".join(f'\n    "{kid}": """{pem}\n""",' for kid, pem in licence_kids.items())
    kids = ", ".join(f'"{kid}"' for kid in update_kids)
    return (
        '"""Vendor key - baked at build time."""\n\n'
        f"VENDOR_LICENSE_PUBLIC_KEYS: dict[str, str | None] = {{{entries}\n}}\n\n"
        f'VENDOR_KID = "{signing_kid}"\n\n\n'
        "def vendor_key_ring():\n    ...\n\n\n"
        "UPDATE_PUBLIC_KEY_PEM: str | None = None\n\n"
        f"UPDATE_ACCEPTED_KIDS: frozenset[str] = frozenset({{{kids}}})\n"
    )


def _previous() -> key_rotation.ReleaseKeys:
    return key_rotation.parse_release_keys(
        _vendor_key(licence_kids={OLD_LIC: OLD_PEM}, signing_kid=OLD_LIC, update_kids=(OLD_UPD,)),
        ref="origin/main",
        version="1.1.0",
    )


def _joint() -> key_rotation.ReleaseKeys:
    return key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=NEW_LIC,
            update_kids=(OLD_UPD, NEW_UPD),
        ),
        ref="this tree",
        version="1.2.0",
    )


def test_a_joint_rotation_is_refused_and_names_both_releases_and_the_way_out() -> None:
    """THE CASE THAT BRICKS A DEVICE. It has to fail, and the message has to be usable at 2am."""
    refusal = key_rotation.rotation_refusal(_previous(), _joint(), signing_update_kid=NEW_UPD)
    assert refusal is not None
    assert "PharmaOS 1.2.0" in refusal and "origin/main" in refusal and "1.1.0" in refusal
    assert NEW_LIC in refusal and NEW_UPD in refusal
    assert "locked out" in refusal and "no route back" in refusal
    assert "two releases" in refusal and "BRIDGE" in refusal
    assert OLD_UPD in refusal, "the way out has to name the update key the field already accepts"


def test_a_licence_rotation_on_its_own_is_refused_in_one_release() -> None:
    current = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=NEW_LIC,
            update_kids=(OLD_UPD,),
        ),
        ref="this tree",
        version="1.2.0",
    )
    refusal = key_rotation.rotation_refusal(_previous(), current, signing_update_kid=OLD_UPD)
    assert refusal is not None
    assert "AND the update signing key" not in refusal
    assert NEW_LIC in refusal and OLD_LIC in refusal
    assert "BRIDGE" in refusal and "AFTER the bridge" in refusal


def test_an_update_rotation_on_its_own_is_refused_in_one_release() -> None:
    current = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM},
            signing_kid=OLD_LIC,
            update_kids=(OLD_UPD, NEW_UPD),
        ),
        ref="this tree",
        version="1.2.0",
    )
    refusal = key_rotation.rotation_refusal(_previous(), current, signing_update_kid=NEW_UPD)
    assert refusal is not None
    assert "update packages" in refusal
    assert "cannot verify the package" in refusal
    assert NEW_UPD in refusal and OLD_UPD in refusal


def test_the_bridge_release_itself_is_accepted() -> None:
    (
        """Trusting the next kid while still signing with the old one is the whole point: it"""
        """ must pass."""
    )
    bridge = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=OLD_LIC,
            update_kids=(OLD_UPD,),
        ),
        ref="this tree",
        version="1.2.0",
    )
    assert key_rotation.rotation_refusal(_previous(), bridge, signing_update_kid=OLD_UPD) is None


def test_the_bridged_sequence_succeeds_step_by_step() -> None:
    (
        """Step 1 the bridge, step 2 signing licences with the new kid, step 3 the update bridge,"""
        """ step 4 updates.

    Each step is judged against the release before it, which is the only question that matters:"""
        """ what can a
    device that took the previous release verify?
    """
    )
    previous = _previous()
    bridge = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=OLD_LIC,
            update_kids=(OLD_UPD,),
        ),
        ref="v1.2.0",
        version="1.2.0",
    )
    assert key_rotation.rotation_refusal(previous, bridge, signing_update_kid=OLD_UPD) is None

    licence_step = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=NEW_LIC,
            update_kids=(OLD_UPD,),
        ),
        ref="v1.3.0",
        version="1.3.0",
    )
    assert key_rotation.rotation_refusal(bridge, licence_step, signing_update_kid=OLD_UPD) is None

    update_bridge = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=NEW_LIC,
            update_kids=(OLD_UPD, NEW_UPD),
        ),
        ref="v1.4.0",
        version="1.4.0",
    )
    assert (
        key_rotation.rotation_refusal(licence_step, update_bridge, signing_update_kid=OLD_UPD)
        is None
    )

    update_step = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=NEW_LIC,
            update_kids=(OLD_UPD, NEW_UPD),
        ),
        ref="v1.5.0",
        version="1.5.0",
    )
    assert (
        key_rotation.rotation_refusal(update_bridge, update_step, signing_update_kid=NEW_UPD)
        is None
    )


def test_the_bridge_is_packaged_with_the_old_update_key() -> None:
    plan = key_rotation.bridge_plan(_previous(), new_licence_kid=NEW_LIC, new_update_kid=NEW_UPD)
    assert (
        plan.signing_licence_kid == OLD_LIC
    ), "the bridge still signs licences with the retiring key"
    assert plan.licence_kids == (OLD_LIC, NEW_LIC)
    assert (
        plan.signing_update_kid == OLD_UPD
    ), "the bridge package must verify on the device in the field"
    assert plan.next_release_may_sign_licences_with == NEW_LIC


def test_a_bridge_is_refused_when_the_previous_release_already_trusts_the_kid() -> None:
    """Then this is not a rotation: the bridge has shipped and the release may sign directly."""
    bridge = key_rotation.parse_release_keys(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=OLD_LIC,
            update_kids=(OLD_UPD,),
        ),
        ref="v1.2.0",
        version="1.2.0",
    )
    with pytest.raises(key_rotation.RotationError) as excinfo:
        key_rotation.bridge_plan(bridge, new_licence_kid=NEW_LIC)
    assert "already trusts" in str(excinfo.value)


def test_baking_the_bridge_produces_a_tree_the_next_release_can_sign_from() -> None:
    """The artifact, not the plan: rewrite vendor_key.py, parse it back, judge it."""
    source = _vendor_key(
        licence_kids={OLD_LIC: OLD_PEM}, signing_kid=OLD_LIC, update_kids=(OLD_UPD,)
    )
    previous = key_rotation.parse_release_keys(source, ref="origin/main", version="1.1.0")
    bridged_source = key_rotation.bake_vendor_key(
        source,
        licence_keys={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
        vendor_kid=OLD_LIC,
        update_public_pem=None,
        update_kids=(OLD_UPD,),
    )
    bridged = key_rotation.parse_release_keys(bridged_source, ref="v1.2.0", version="1.2.0")
    assert bridged.licence_kids == frozenset({OLD_LIC, NEW_LIC})
    assert bridged.signing_licence_kid == OLD_LIC
    assert key_rotation.rotation_refusal(previous, bridged, signing_update_kid=OLD_UPD) is None

    after = key_rotation.parse_release_keys(
        key_rotation.bake_vendor_key(
            bridged_source,
            licence_keys={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            vendor_kid=NEW_LIC,
            update_public_pem=None,
            update_kids=(OLD_UPD,),
        ),
        ref="v1.3.0",
        version="1.3.0",
    )
    assert key_rotation.rotation_refusal(bridged, after, signing_update_kid=OLD_UPD) is None


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=qa@example.invalid", "-c", "user.name=qa", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        timeout=120,
    )


def _release_checkout(tmp_path: Path) -> Path:
    """A checkout with a previous release in its history - the thing the guard reads."""
    repo = tmp_path / "repo"
    vendor = repo / key_rotation.VENDOR_KEY_PATH
    vendor.parent.mkdir(parents=True)
    (repo / key_rotation.VERSION_PATH).write_text('__version__ = "1.1.0"\n', encoding="utf-8")
    vendor.write_text(
        _vendor_key(licence_kids={OLD_LIC: OLD_PEM}, signing_kid=OLD_LIC, update_kids=(OLD_UPD,)),
        encoding="utf-8",
    )
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "release 1.1.0")
    _git(repo, "tag", "v1.1.0")
    return repo


def test_the_signing_command_refuses_a_joint_rotation_end_to_end(tmp_path: Path) -> None:
    """The tool the release machine runs, not the function behind it."""
    repo = _release_checkout(tmp_path)
    (repo / key_rotation.VERSION_PATH).write_text('__version__ = "1.2.0"\n', encoding="utf-8")
    (repo / key_rotation.VENDOR_KEY_PATH).write_text(
        _vendor_key(
            licence_kids={OLD_LIC: OLD_PEM, NEW_LIC: NEW_PEM},
            signing_kid=NEW_LIC,
            update_kids=(OLD_UPD, NEW_UPD),
        ),
        encoding="utf-8",
    )
    package = tmp_path / "dist"
    package.mkdir()
    (package / "PharmaOS-Setup-1.2.0.exe").write_bytes(b"installer bytes")
    key_file = tmp_path / "update.pem"
    key_file.write_bytes(
        Ed25519PrivateKey.generate().private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )

    script = Path(__file__).resolve().parents[2] / "scripts" / "sign_update_manifest.py"
    run = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(repo),
            "--previous-ref",
            "v1.1.0",
            "--key-file",
            str(key_file),
            "--kid",
            NEW_UPD,
            "--version",
            "1.2.0",
            "--build",
            "20261221120000",
            "--min-from-version",
            "1.1.0",
            "--schema-version",
            "20261221120000",
            "--package-dir",
            str(package),
            "--file",
            "PharmaOS-Setup-1.2.0.exe",
        ],
        capture_output=True,
        text=True,
        env={
            **__import__("os").environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        },
        timeout=120,
    )
    assert run.returncode == 3, run.stdout + run.stderr
    assert "AND the update signing key" in run.stderr
    assert "locked out" in run.stderr
    assert not (
        package / "1.2.0.manifest.json"
    ).exists(), "a refused release must leave no signed artifact"


def test_the_signing_command_accepts_a_release_that_rotates_nothing(tmp_path: Path) -> None:
    repo = _release_checkout(tmp_path)
    package = tmp_path / "dist"
    package.mkdir()
    (package / "PharmaOS-Setup-1.1.1.exe").write_bytes(b"installer bytes")
    key_file = tmp_path / "update.pem"
    key_file.write_bytes(
        Ed25519PrivateKey.generate().private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    script = Path(__file__).resolve().parents[2] / "scripts" / "sign_update_manifest.py"
    run = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(repo),
            "--previous-ref",
            "v1.1.0",
            "--key-file",
            str(key_file),
            "--kid",
            OLD_UPD,
            "--version",
            "1.1.1",
            "--build",
            "20261221120000",
            "--min-from-version",
            "1.1.0",
            "--schema-version",
            "20261221120000",
            "--package-dir",
            str(package),
            "--file",
            "PharmaOS-Setup-1.1.1.exe",
        ],
        capture_output=True,
        text=True,
        env={
            **__import__("os").environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        },
        timeout=120,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "previous-trust check" in run.stdout
    assert (package / "1.1.1.manifest.json").exists()


def test_signing_without_naming_the_previous_release_is_refused(tmp_path: Path) -> None:
    """The default is the safe one: a release machine has to say what it is replacing."""
    package = tmp_path / "dist"
    package.mkdir()
    (package / "app.exe").write_bytes(b"bytes")
    key_file = tmp_path / "update.pem"
    key_file.write_bytes(
        Ed25519PrivateKey.generate().private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    script = Path(__file__).resolve().parents[2] / "scripts" / "sign_update_manifest.py"
    run = subprocess.run(
        [
            sys.executable,
            str(script),
            "--key-file",
            str(key_file),
            "--kid",
            OLD_UPD,
            "--version",
            "1.1.1",
            "--build",
            "20261221120000",
            "--min-from-version",
            "1.1.0",
            "--schema-version",
            "20261221120000",
            "--package-dir",
            str(package),
            "--file",
            "app.exe",
        ],
        capture_output=True,
        text=True,
        env={
            **__import__("os").environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
        },
        timeout=120,
    )
    assert run.returncode == 2
    assert "--previous-ref" in run.stderr
