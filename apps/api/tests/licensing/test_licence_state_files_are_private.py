"""
THE LICENCE STATE DIRECTORY HOLDS HISTORY, NOT A CACHE.

Until 25 Dec 2026 the high-water mark, the revocation mirror and the restore marker were written
with the process umask - 0o644 on a default install, inside a directory the installer created
world-traversable - so every local account on a shared till could read the device's licence history.
The MAC on each line makes the file unforgeable, not private: an HMAC over a timestamp still tells
the reader the timestamp.

These tests fix the mode on the way out and on an install that already exists, because a fix that
only applies to new devices leaves every device in the field readable.
"""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pharmaos_api.licensing import highwater

pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="POSIX modes; Windows uses the installer's ACLs"
)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_the_mirror_is_written_private_even_into_a_loose_directory(tmp_path: Path) -> None:
    state = tmp_path / "license-state"
    state.mkdir(mode=0o755)
    os.chmod(state, 0o755)  # noqa: S103 - the loose mode is the defect under test
    key = b"k" * 32

    highwater.record_signed(state, datetime.now(UTC), key)

    mirror = highwater.path(state)
    assert _mode(mirror) == 0o600, f"the licence mirror is {oct(_mode(mirror))}"
    assert _mode(state) == 0o700, f"the licence state directory is {oct(_mode(state))}"


def test_an_existing_world_readable_mirror_is_tightened_on_the_next_write(tmp_path: Path) -> None:
    """The field case: a device that already has a 0o644 file must be fixed, not left readable."""
    state = tmp_path / "license-state"
    state.mkdir(parents=True)
    mirror = highwater.path(state)
    mirror.write_text("2026-12-25T00:00:00+00:00", encoding="utf-8")
    os.chmod(mirror, 0o644)  # noqa: S103 - the loose mode is the defect under test
    os.chmod(state, 0o755)  # noqa: S103 - the loose mode is the defect under test

    highwater.record_signed(state, datetime.now(UTC), b"k" * 32)

    assert _mode(mirror) == 0o600
    assert _mode(state) == 0o700
    # and the value is still readable by the product, not truncated by the rewrite
    value, _ = highwater.read_checked(state, b"k" * 32)
    assert value is not None
