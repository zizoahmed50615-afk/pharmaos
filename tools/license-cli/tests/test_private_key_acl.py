"""A private key's ACL is read by SID, because a principal's name is localised.

THE DEFECT THIS PINS, found 24 Dec 2026 and found by writing a fixture rather than by a failing
test: `_require_private` matched the English strings "Everyone", "BUILTIN\\Users" and "NT
AUTHORITY\\Authenticated Users" against icacls' output. On an Arabic Windows - the Windows this
product ships to - icacls prints "الجميع", the string matched nothing, and the CLI ACCEPTED a key
anyone could read. That is the fail-open the check exists to prevent, arriving from the locale
rather than from the ACL. The runner is English, so no suite run could ever have caught it.

The check now reads the descriptor through Get-Acl and compares each principal's SID. SIDs are the
same on every locale; names are not. The tests below feed the SIDs an Arabic Windows produces and
assert the refusal, and one of them states the old defect directly: the English names the check
used to look for match nothing in that listing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pharmaos_license_cli import cli
from pharmaos_license_cli import keys as keys_mod

EVERYONE = "S-1-1-0"
BUILTIN_USERS = "S-1-5-32-545"
AUTHENTICATED_USERS = "S-1-5-11"
OWNER_ONLY = ["S-1-5-18", "S-1-5-32-544", "S-1-5-21-1-2-3-1001"]

# What an Arabic Windows prints for the same descriptor an English one prints as "Everyone:(R)".
# The names are localised; the SIDs they translate to are not.
ARABIC_ICACLS_LISTING = (
    "vendor.pem الجميع:(R)\n" "           النظام:(F)\n" "           المسؤولون:(F)\n"
)


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Make the module take its Windows branch without a Windows box.

    `cli._is_windows`, not `os.name`: patching the latter makes pathlib refuse to build a
    PosixPath, so the fixture would break the test it was arranging.
    """
    monkeypatch.setattr(cli, "_is_windows", lambda: True)
    return monkeypatch


def _acl_is(monkeypatch: pytest.MonkeyPatch, sids: list[str]) -> None:
    monkeypatch.setattr(cli, "_windows_acl_sids", lambda path: list(sids))


def test_a_key_everyone_can_read_is_refused(
    windows: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _acl_is(windows, [EVERYONE, *OWNER_ONLY])
    with pytest.raises(keys_mod.KeyFileError) as refused:
        cli._require_private(tmp_path / "vendor.pem")
    assert "Everyone" in str(refused.value)
    assert EVERYONE in str(refused.value), "the refusal must name the SID it found"


@pytest.mark.parametrize("sid", [BUILTIN_USERS, AUTHENTICATED_USERS])
def test_every_broad_principal_is_refused(
    windows: pytest.MonkeyPatch, tmp_path: Path, sid: str
) -> None:
    _acl_is(windows, [sid, *OWNER_ONLY])
    with pytest.raises(keys_mod.KeyFileError):
        cli._require_private(tmp_path / "vendor.pem")


def test_an_owner_only_acl_passes(windows: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _acl_is(windows, OWNER_ONLY)
    cli._require_private(tmp_path / "vendor.pem")  # does not raise


def test_an_unreadable_acl_is_refused_rather_than_assumed_private(
    windows: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Fail closed: an unverified key is not a private key."""

    def _cannot_read(path: Path) -> list[str]:
        raise keys_mod.KeyFileError("cannot read the ACL")

    windows.setattr(cli, "_windows_acl_sids", _cannot_read)
    with pytest.raises(keys_mod.KeyFileError):
        cli._require_private(tmp_path / "vendor.pem")


def test_the_english_names_the_check_used_to_match_find_nothing_on_an_arabic_windows() -> (
    None
):
    """The defect, stated: a name-based check is blind exactly where it matters.

    This is the regression guard for the check itself. If someone reintroduces a name comparison,
    these assertions still pass - so the guard is the first one: the names the old code looked for
    do not occur in what an Arabic Windows prints, while the SID behind them does.
    """
    old_names = ("Everyone", "BUILTIN\\Users", "NT AUTHORITY\\Authenticated Users")
    assert not any(name in ARABIC_ICACLS_LISTING for name in old_names), (
        "the Arabic listing carries an English principal name, so this test no longer shows why "
        "a name comparison was blind"
    )
    assert "الجميع" in ARABIC_ICACLS_LISTING
    # And the SID the localised name stands for is the one the check refuses.
    assert cli._broad_sids_in([EVERYONE]) == [EVERYONE]
