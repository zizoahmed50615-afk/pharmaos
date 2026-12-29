"""What the device identity is a function of, and what it tolerates.

Three identities have existed. The current one is machine-wide hardware only, and
the two earlier ones are still accepted, because files were issued against them
and every change so far was ours rather than the customer's.
"""

import base64
import hashlib

import pytest

from pharmaos_api.licensing.hwid import (
    HwidCollectionError,
    hwid_from_sources,
    legacy_fingerprints,
    match_licence_hwid,
)

BOARD = "CBSN1234567"
CPU = "BFEBFBFF000906EA"
DISK = "WD-WCC4N1234567"
GUID = "6f1c2a3e-9b4d-4c5a-8e7f-0123456789ab"


def _v1(parts: list[str]) -> str:
    """The old derivation, written out here so the legacy path is pinned to the
    documented formula rather than to the code it is supposed to reproduce."""
    joined = b"\x1f".join(part.upper().encode("utf-8") for part in parts)
    digest = hashlib.sha256(b"pharmaos.hwid.v1\n" + joined).digest()
    encoded = base64.b32encode(digest[:10]).decode("ascii")
    return "PHAR-" + "-".join(encoded[index : index + 4] for index in range(0, 16, 4))


def test_a_windows_reinstall_does_not_change_the_identity() -> None:
    """Same hardware, new MachineGuid: the same pharmacy, so the same identity."""
    before = hwid_from_sources(BOARD, CPU, DISK, GUID)
    after = hwid_from_sources(BOARD, CPU, DISK, "11111111-2222-3333-4444-555555555555")
    assert before == after


def test_a_disk_swap_matches_at_tier_one_and_the_match_names_the_disk() -> None:
    """A swapped disk, a clone or an added NVMe is not a different pharmacy. The
    identity does not move, and the disk actually in use is carried in the match
    so a support question can be answered from the log."""
    before = hwid_from_sources(BOARD, CPU, DISK, GUID)
    match = match_licence_hwid(before, BOARD, CPU, "SAMSUNG-NEW-DISK", GUID)
    assert match is not None
    assert match.tier == 1
    assert match.disk == "SAMSUNG-NEW-DISK"


def test_two_machines_differing_only_in_the_board_serial_are_different() -> None:
    """ProcessorId is CPUID feature bits, so it is identical across every CPU of a
    model. The board serial is what actually separates two machines."""
    assert hwid_from_sources("BOARD-A", CPU, DISK, GUID) != hwid_from_sources(
        "BOARD-B", CPU, DISK, GUID
    )


@pytest.mark.parametrize(
    "placeholder",
    ["To be filled by O.E.M.", "Default string", "None", "0123456789", "n/a"],
)
def test_a_placeholder_board_serial_is_refused_rather_than_hashed(placeholder: str) -> None:
    """Two hundred pharmacies with the same placeholder would share one
    fingerprint, and one licence would open all of them."""
    with pytest.raises(HwidCollectionError) as raised:
        hwid_from_sources(placeholder, CPU, DISK, GUID)
    assert raised.value.reason == HwidCollectionError.PLACEHOLDER_SERIAL
    assert raised.value.missing == ("baseboard",)


def test_a_file_issued_against_the_three_part_identity_still_opens() -> None:
    legacy = dict(legacy_fingerprints(BOARD, CPU, DISK, GUID))
    assert "v1-three-part" in legacy
    match = match_licence_hwid(legacy["v1-three-part"], BOARD, CPU, DISK, GUID)
    assert match is not None
    assert (match.tier, match.label) == (3, "v1-three-part")
    # The current identity is a different value - that is why the tolerance exists.
    assert match.device_hwid == hwid_from_sources(BOARD, CPU, DISK, GUID)
    assert match.device_hwid != legacy["v1-three-part"]


def test_a_file_issued_against_the_four_part_identity_still_opens() -> None:
    legacy = dict(legacy_fingerprints(BOARD, CPU, DISK, GUID))
    assert "v1-four-part" in legacy
    match = match_licence_hwid(legacy["v1-four-part"], BOARD, CPU, DISK, GUID)
    assert match is not None
    assert (match.tier, match.label) == (3, "v1-four-part")


def test_a_file_for_a_different_machine_is_still_refused() -> None:
    """The tolerance must not become a hole."""
    other = hwid_from_sources("SOMEONE-ELSES-BOARD", CPU, DISK, GUID)
    assert match_licence_hwid(other, BOARD, CPU, DISK, GUID) is None


def test_the_legacy_three_part_reproduces_the_documented_old_formula() -> None:
    """Including the MachineGuid standing in for a serial that could not be read:
    a file issued on a machine whose disk serial was unreadable has the guid in
    that slot, and it only keeps matching if the legacy path does the same."""
    present = dict(legacy_fingerprints(BOARD, CPU, DISK, GUID))
    assert present["v1-three-part"] == _v1([BOARD, CPU, DISK])
    substituted = dict(legacy_fingerprints(BOARD, CPU, "", GUID))
    assert substituted["v1-three-part"] == _v1([BOARD, CPU, GUID])


def test_a_cache_written_under_the_old_scheme_is_not_returned(tmp_path) -> None:
    """A device that cached its identity before the change must not keep
    reporting it: the cache domain is versioned, so the old entry fails its MAC
    and the identity is recomputed instead of trusted."""
    import hmac

    from pharmaos_api.licensing import hwid as hwid_mod

    cache = tmp_path / "hwid.cache"
    key = b"\x02" * 32
    stale = "PHAR-AAAA-BBBB-CCCC-DDDD"
    mac = hmac.new(
        key, b"pharmaos.hwid.cache.v1\n" + stale.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    cache.write_text(f"{stale}\n{mac}\n", encoding="utf-8")
    assert hwid_mod._read_hwid_cache(cache, key) is None
