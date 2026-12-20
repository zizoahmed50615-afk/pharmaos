"""HWID failure matrix (P4 §6) — pure derivation + cache semantics."""

import json
from pathlib import Path

import pytest

from pharmaos_api.licensing.hwid import (
    HWID_PATTERN,
    HwidCollectionError,
    compute_hwid,
    hwid_from_sources,
)


def _ext_key() -> bytes:
    from pharmaos_api.licensing.external_stores import derive_ext_key

    return derive_ext_key(b"\x01" * 32)


def test_full_components() -> None:
    hwid = hwid_from_sources(" mb-serial ", "CPU-ID-9", "disk-1", "guid-1")
    assert HWID_PATTERN.match(hwid)
    # normalization: case/whitespace insensitive
    assert hwid == hwid_from_sources("MB-SERIAL", "cpu-id-9", "DISK-1", "GUID-1")


@pytest.mark.parametrize(
    "sources",
    [
        ("", "CPU", "DISK", "GUID"),
        ("BOARD", "", "DISK", "GUID"),
        ("", "", "", "GUID"),
    ],
)
def test_no_identity_is_derived_from_an_empty_component(
    sources: tuple[str, str, str, str],
) -> None:
    """The defect this replaces: a blank serial was filled from the MachineGuid,
    which produced a valid-looking hash that excludes the hardware. A licence
    bound to it stops matching after a reinstall, and the customer sees a
    licence break for no reason they can see. There is no degraded hash now."""

    with pytest.raises(HwidCollectionError) as raised:
        hwid_from_sources(*sources)
    assert raised.value.reason == HwidCollectionError.INCOMPLETE_SOURCES
    assert raised.value.missing


def test_the_machine_guid_and_the_disk_are_not_part_of_the_identity() -> None:
    """A Windows reinstall changes the MachineGuid and a disk swap changes the
    disk serial. Neither makes it a different pharmacy, so neither may change the
    fingerprint. Before 2026-12-14 both did, and a reinstall broke the licence."""

    assert hwid_from_sources("B", "C", "D", "GUID-1") == hwid_from_sources("B", "C", "D", "GUID-2")
    assert hwid_from_sources("B", "C", "D", "GUID-1") == hwid_from_sources("B", "C", "O", "GUID-1")
    assert hwid_from_sources("B", "C", "", "") == hwid_from_sources("B", "C", "D", "GUID-1")


def _posix_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, guid: str | None) -> None:
    """Point the POSIX identity at a temporary filesystem.

    The real paths exist on Linux and do not exist on Windows, so a test that
    reads them proves something about the host rather than about the code. Both
    halves of the contract are exercised here, on any OS.
    """

    from pharmaos_api.licensing import hwid as hwid_mod

    machine_id = tmp_path / "machine-id"
    if guid is not None:
        machine_id.write_text(guid + "\n", encoding="utf-8")
    monkeypatch.setattr(hwid_mod, "_MACHINE_ID_PATHS", (str(machine_id),))
    monkeypatch.setattr(hwid_mod, "_BOARD_SERIAL_PATH", str(tmp_path / "board_serial"))


def test_the_posix_identity_never_reports_an_empty_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dev/CI identity fills its slots with an explicit marker, so the
    "no empty string" rule holds on every platform, not only Windows."""

    from pharmaos_api.licensing import hwid as hwid_mod

    _posix_paths(tmp_path, monkeypatch, guid="machine-guid-under-test")
    sources = hwid_mod._collect_posix()

    assert all(sources), sources
    assert all(value.strip() for value in sources)
    assert sources[3] == "machine-guid-under-test"
    # stable for a given machine-id, and the marker fills the missing serials
    assert hwid_mod._collect_posix() == sources
    # The identity is board|processor, so the per-host value sits in the
    # processor slot: the marker stays visible and two hosts stay distinct.
    assert hwid_from_sources(*sources) == hwid_from_sources(
        hwid_mod._POSIX_DEV_COMPONENT,
        f"{hwid_mod._POSIX_DEV_COMPONENT}-machine-guid-under-test",
        hwid_mod._POSIX_DEV_COMPONENT,
        "machine-guid-under-test",
    )


def test_a_missing_machine_id_fails_loudly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No machine-id is a collection failure, not an empty slot.

    This is the other half of the same contract, and it is the half a host with
    /etc/machine-id can never show: the module refuses to derive an identity it
    cannot fill, and says which component was missing.
    """

    from pharmaos_api.licensing import hwid as hwid_mod

    _posix_paths(tmp_path, monkeypatch, guid=None)

    with pytest.raises(HwidCollectionError) as raised:
        hwid_mod._collect_posix()
    assert raised.value.reason == HwidCollectionError.COLLECTOR_FAILED
    assert "machine_guid" in raised.value.missing


def test_deterministic_and_order_fixed() -> None:
    a = hwid_from_sources("B", "C", "D", "G")
    b = hwid_from_sources("D", "C", "B", "G")  # same parts, DIFFERENT order
    assert a != b  # component order is part of the identity
    assert a == hwid_from_sources("B", "C", "D", "G")


def test_the_machine_guid_alone_does_not_change_the_identity() -> None:
    """A Windows reinstall changes the MachineGuid and nothing else. It is the
    same machine, so it must be the same identity. Until 2026-12-14 it was not,
    and a reinstall broke the licence."""
    assert hwid_from_sources("B", "C", "D", "GUID-1") == hwid_from_sources("B", "C", "D", "GUID-2")


def test_cache_roundtrip(tmp_path: Path) -> None:
    cache = tmp_path / "hwid.cache"
    key = _ext_key()
    first = compute_hwid(cache_path=cache, ext_key=key)
    second = compute_hwid(cache_path=cache, ext_key=key)
    assert first == second


def test_cache_is_not_trusted_on_tamper(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = tmp_path / "hwid.cache"
    key = _ext_key()
    compute_hwid(cache_path=cache, ext_key=key)
    # tamper with the cached value (keep the MAC) — must recompute, not trust
    hwid, mac = cache.read_text(encoding="utf-8").split("\n", 1)
    cache.write_text(f"PHAR-EVIL-TAM-PER-XXXX\n{mac}", encoding="utf-8")

    def _fake_collect() -> tuple[str, str, str, str]:
        return ("real", "real", "real", "guid")

    monkeypatch.setattr("pharmaos_api.licensing.hwid.collect_sources", _fake_collect)
    result = compute_hwid(cache_path=cache, ext_key=key)
    assert result == hwid_from_sources("real", "real", "real", "guid")


def test_cache_skipped_without_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = tmp_path / "hwid.cache"
    cache.write_text("PHAR-AAAA-BBBB-CCCC-DDDD\nbadmac\n", encoding="utf-8")
    calls = {"n": 0}

    def _fake_collect() -> tuple[str, str, str, str]:
        calls["n"] += 1
        return ("a", "b", "c", "d")

    monkeypatch.setattr("pharmaos_api.licensing.hwid.collect_sources", _fake_collect)
    compute_hwid(cache_path=cache, ext_key=None)
    assert calls["n"] == 1  # no key ⇒ no cache trust, full recompute


class _Completed:
    def __init__(self, stdout: str) -> None:
        self.stdout = stdout


@pytest.fixture
def system_powershell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    exe = tmp_path / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    return exe


def test_collect_retries_timeout_then_succeeds(
    monkeypatch: pytest.MonkeyPatch, system_powershell: Path
) -> None:
    """A slow CIM call under boot load must not mint the degraded all-guid
    fingerprint: one timeout is retried, and the full result wins."""
    import subprocess

    from pharmaos_api.licensing import hwid as hwid_mod

    calls = {"n": 0}

    def _fake_run(*args: object, **kwargs: object) -> _Completed:
        assert isinstance(args[0], list)
        assert args[0][0] == str(system_powershell)
        calls["n"] += 1
        if calls["n"] == 1:
            raise subprocess.TimeoutExpired(cmd="powershell", timeout=15.0)
        return _Completed("baseboard=BB\nprocessor=CPU\ndisk=DISK\nmachine_guid=GUID\n")

    monkeypatch.setattr(hwid_mod.subprocess, "run", _fake_run)
    assert hwid_mod._collect_windows() == ("BB", "CPU", "DISK", "GUID")
    assert calls["n"] == 2


def test_a_source_powershell_reports_empty_raises_after_the_retries(
    monkeypatch: pytest.MonkeyPatch, system_powershell: Path
) -> None:
    """A missing middle value used to shift the hash and keep going. Now every
    attempt is tried (a transient $null is worth another run) and then the
    collector refuses to invent the component."""

    from pharmaos_api.licensing import hwid as hwid_mod

    calls = {"n": 0}

    def _fake_run(*args: object, **kwargs: object) -> _Completed:
        calls["n"] += 1
        return _Completed("baseboard=BB\nprocessor=\ndisk=DISK\nmachine_guid=GUID\n")

    monkeypatch.setattr(hwid_mod.subprocess, "run", _fake_run)
    with pytest.raises(HwidCollectionError) as raised:
        hwid_mod._collect_windows()
    assert raised.value.reason == HwidCollectionError.INCOMPLETE_SOURCES
    assert raised.value.missing == ("processor",)
    assert calls["n"] == 3, "the retries stay: a transient $null is worth another attempt"


def test_a_missing_powershell_raises_instead_of_minting_a_guid_only_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The absent-interpreter path, forced directly: SYSTEMROOT points at a tree
    with no WindowsPowerShell in it. Before this change that path returned
    ("", "", "", guid), a hash of the guid three times over."""

    from pharmaos_api.licensing import hwid as hwid_mod

    def unexpected_run(*args: object, **kwargs: object) -> _Completed:
        pytest.fail("missing absolute path must not fall back to a PATH search")

    monkeypatch.setattr(hwid_mod.sys, "platform", "win32")
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    monkeypatch.setattr(hwid_mod, "_machine_guid_winreg", lambda: "GUID")
    monkeypatch.setattr(hwid_mod.subprocess, "run", unexpected_run)

    with pytest.raises(HwidCollectionError) as raised:
        hwid_mod._collect_windows()
    assert raised.value.reason == HwidCollectionError.INTERPRETER_MISSING
    assert "system Windows PowerShell executable is missing" in caplog.text

    # The same failure through the entry point a licence check actually calls.
    with pytest.raises(HwidCollectionError):
        hwid_mod.compute_hwid()


def test_a_degraded_collector_cannot_produce_a_hash_that_looks_fine(
    monkeypatch: pytest.MonkeyPatch, system_powershell: Path
) -> None:
    """The original defect, reproduced end to end: PowerShell runs, returns the
    guid and nothing else. The old code returned a well-formed PHAR- identity
    here; nothing may return one now."""

    from pharmaos_api.licensing import hwid as hwid_mod

    def _fake_run(*args: object, **kwargs: object) -> _Completed:
        return _Completed("baseboard=\nprocessor=\ndisk=\nmachine_guid=GUID\n")

    monkeypatch.setattr(hwid_mod.sys, "platform", "win32")
    monkeypatch.setattr(hwid_mod.subprocess, "run", _fake_run)
    with pytest.raises(HwidCollectionError):
        hwid_mod.compute_hwid()


def test_hwid_cli_hashes_the_same_sample_it_reports_without_raw_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pharmaos_api.cli import main
    from pharmaos_api.licensing import hwid as hwid_mod

    samples = iter([("SYNTH-BOARD", "SYNTH-CPU", "SYNTH-DISK", "SYNTH-GUID")])
    monkeypatch.setattr(hwid_mod, "collect_sources", lambda: next(samples))
    assert main(["hwid"]) == 0
    output = capsys.readouterr().out
    assert "SYNTH-" not in output
    assert json.loads(output) == {
        "hwid": hwid_from_sources("SYNTH-BOARD", "SYNTH-CPU", "SYNTH-DISK", "SYNTH-GUID"),
        "sources_present": {
            "baseboard": True,
            "processor": True,
            "disk": True,
            "machine_guid": True,
        },
    }


def test_the_hwid_command_reports_a_collection_failure_instead_of_a_hash(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The rehearsal issues a licence from this command. It must see the failure
    in the same JSON shape, so its own assert names the missing source instead
    of binding a licence to a value that would stop matching."""

    from pharmaos_api.cli import main
    from pharmaos_api.licensing import hwid as hwid_mod

    def _fail() -> tuple[str, str, str, str]:
        raise HwidCollectionError(HwidCollectionError.INTERPRETER_MISSING)

    monkeypatch.setattr(hwid_mod, "collect_sources", _fail)
    assert main(["hwid"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["hwid"] is None
    assert payload["sources_present"] == dict.fromkeys(
        ("baseboard", "processor", "disk", "machine_guid"), False
    )
    assert "interpreter_missing" in payload["error"]
