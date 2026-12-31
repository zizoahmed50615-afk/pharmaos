"""The rehearsal must not require more of a device than the product does.

On 31 Dec 2026 installer-windows.yml ran for the first time. It built the installer, installed it
on a clean hosted Windows runner, provisioned the device, started its own PostgreSQL, applied its
schema and minted the durable licence-clock key - and then stopped at rehearsal step 2 with

    Assertion failed: HWID sources complete; missing or unverified: disk

The product was fine. `hwid_from_sources` (apps/api/src/pharmaos_api/licensing/hwid.py) requires
baseboard and processor and nothing else; its own docstring says disk and machine_guid are accepted,
logged and NOT hashed, because "a disk swap and a Windows reinstall do not make it a different
pharmacy". The rehearsal demanded all four, so a harness rule stricter than the thing it rehearses
refused a device the product accepts - and the transcript's four "source ... present" lines made it
read like a product rule to everyone who was not there.

This file pins the two together, in the direction that matters: the product's required set is
DERIVED by calling `hwid_from_sources` with each source removed in turn, not by reading a list out
of the module, so the day the product starts requiring disk this test fails rather than agreeing
with a stale sentence. The rehearsal declares its two lists in one place for the same reason.
"""

from __future__ import annotations

import re
from pathlib import Path

from pharmaos_api.licensing.hwid import HwidCollectionError, hwid_from_sources

_REPO = Path(__file__).resolve().parents[3]
_REHEARSAL = _REPO / "installer" / "launch-rehearsal.ps1"

#: Every source the product knows about, with a usable value for each.
_SOURCES = {
    "baseboard": "BOARD-SERIAL-1",
    "processor": "CPU-SERIAL-1",
    "disk": "DISK-SERIAL-1",
    "machine_guid": "11111111-2222-3333-4444-555555555555",
}


def _product_required_sources() -> set[str]:
    """The sources the product refuses to do without, measured rather than quoted."""
    required: set[str] = set()
    for removed in _SOURCES:
        try:
            hwid_from_sources(**{**_SOURCES, removed: None})
        except HwidCollectionError as refused:
            assert refused.reason == HwidCollectionError.INCOMPLETE_SOURCES, (
                f"removing {removed} failed for a reason other than an incomplete source set: "
                f"{refused.reason}"
            )
            required.add(removed)
    return required


def _declared(name: str) -> list[str]:
    """A `$Name = @('a', 'b')` list out of the rehearsal, as a list of strings."""
    text = _REHEARSAL.read_text(encoding="utf-8")
    match = re.search(rf"^\s*\${name}\s*=\s*@\(([^)]*)\)", text, re.MULTILINE)
    assert match, f"the rehearsal no longer declares ${name} as a single @() list"
    return re.findall(r"'([^']+)'", match.group(1))


def test_the_rehearsal_requires_exactly_what_the_product_requires() -> None:
    product = _product_required_sources()
    rehearsal = set(_declared("RequiredHwidSources"))
    assert rehearsal == product, (
        "the rehearsal and the product disagree about which HWID sources are required: "
        f"rehearsal {sorted(rehearsal)}, product {sorted(product)}. A rehearsal that requires more "
        "than the product refuses a device the product accepts - that was the 31 Dec red - and one "
        "that requires less would activate on a fingerprint the product would have refused"
    )


def test_every_reported_source_is_a_source_the_product_knows() -> None:
    reported = _declared("ReportedHwidSources")
    assert set(reported) <= set(_SOURCES), (
        "the rehearsal reports a source the product does not collect: "
        f"{sorted(set(reported) - set(_SOURCES))}"
    )
    assert set(_declared("RequiredHwidSources")) <= set(reported), (
        "a required source that is never reported cannot be asserted on"
    )


def test_the_product_computes_a_fingerprint_without_the_sources_it_does_not_hash() -> None:
    # The behavioural half, stated on its own so a reader does not have to infer it from the set
    # comparison above: disk and machine_guid absent is a complete identity.
    hwid = hwid_from_sources(
        baseboard=_SOURCES["baseboard"],
        processor=_SOURCES["processor"],
        disk=None,
        machine_guid=None,
    )
    assert re.fullmatch(r"PHAR-[A-Z0-9]{4}(-[A-Z0-9]{4}){3}", hwid), (
        "the product's own rule did not produce a fingerprint from baseboard + processor alone: "
        f"{hwid}"
    )


def test_the_transcript_names_the_sources_it_did_not_require() -> None:
    # A line that prints four present sources reads as four required sources to anyone who was not
    # there, and that indistinction is what made the 31 Dec red look like a product rule. The
    # rehearsal must say, in its own output, which sources the product did not need on this machine.
    text = _REHEARSAL.read_text(encoding="utf-8")
    assert "HWID reported and NOT required" in text, (
        "the rehearsal no longer prints a line naming the sources it did not require - "
        "without it a PASS can be read as a full four-source fingerprint on a real device"
    )
    assert "not hashed" in text, (
        "the transcript must say why the extra sources are not required (the product does not hash "
        "disk or machine_guid), not only that they were absent"
    )
