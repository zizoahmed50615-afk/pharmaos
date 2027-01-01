"""An e-receipt's reason is a code and its facts, and the sentence is derived from the code.

The column used to hold an English sentence written at fourteen call sites, and the Arabic
compliance screen printed it verbatim (measured on the 1440 frame of 2026-12-27). These tests hold
the three properties the fix rests on:

  1. the set of codes is CLOSED, and every code the service writes is in it - a misspelt code
     raises rather than storing a row whose reason nothing can render;
  2. `last_error` is DERIVED from the code, so the diagnostic column and the screen cannot tell two
     different stories about the same row;
  3. the authority's own words are carried as a quotation and are never confused with ours.

The population is read from the service's own source rather than from a list kept here: a test that
asserts against a copy of the call sites passes while the real one drifts.
"""

from __future__ import annotations

import pathlib
import re
import string

import pytest

from pharmaos_api.services.compliance import ereceipt_reasons as reasons
from pharmaos_api.services.compliance import ereceipt_service

SERVICE = (
    pathlib.Path(__file__).resolve().parents[1]
    / "src"
    / "pharmaos_api"
    / "services"
    / "compliance"
    / "ereceipt_service.py"
)


class _Row:
    """Just the three columns the reason helpers write."""

    last_error: str | None = None
    last_error_code: str | None = None
    last_error_params: dict[str, object] | None = None


def codes_written_by_the_service() -> set[str]:
    source = SERVICE.read_text(encoding="utf-8")
    found = set(re.findall(r'_record_reason\(\s*row,\s*"([a-z_]+)"', source))
    found |= set(re.findall(r'_reason_columns\("([a-z_]+)"', source))
    return found


def test_the_service_really_does_write_codes():
    # A reader that silently finds nothing would pass the guard below.
    written = codes_written_by_the_service()
    assert len(written) >= 12, written
    assert "no_device" in written and "authority_refused" in written


def test_every_code_the_service_writes_is_in_the_closed_set():
    written = codes_written_by_the_service()
    assert written <= set(reasons.SENTENCES), sorted(written - set(reasons.SENTENCES))


def test_a_misspelt_code_raises_instead_of_storing_nothing():
    with pytest.raises(ValueError):
        reasons.say("no_installation_identity")


def test_every_sentence_renders_with_its_own_parameters():
    """Every sentence renders when it is given ITS OWN parameters.

    THE FIXTURE IS PART OF THE CLAIM (30 Dec 2026). `sale_tax_system_unknown` is filed with
    `system=` at its only call site and had no entry here, so the renderer's deliberately
    tolerant fallback handed this test a raw template and the assertion below read a brace that
    no screen ever sees. Adding the entry alone would leave the same hole open for the next
    sentence, so the placeholder check below walks the templates first: a sentence that names a
    parameter the fixture does not supply fails HERE, by name, instead of printing a brace on a
    pharmacist's compliance screen.
    """
    params = {
        "branch_cannot_issue": {"detail": "EtaConfigError: no key"},
        "payload_build_failed": {"detail": "KeyError: 'seller'"},
        "document_unbuildable": {"detail": "the seller block is missing"},
        "unconfirmed": {"detail": "ETIMEDOUT"},
        "unconfirmed_exhausted": {"detail": "ETIMEDOUT", "attempts": 3},
        "retryable_exhausted": {"detail": "503", "attempts": 3},
        "config_fault": {"detail": "bad key", "delay_seconds": 60},
        "adapter_error": {"detail": "connection reset"},
        "authority_refused": {"authority_message": "issuer RIN does not match"},
        "verdict_unavailable": {"detail": "404"},
        "authority_marked_invalid": {"status": "Invalid", "reasons": ["item code"]},
        # Filed with the branch's own e-invoice system at the only call site that writes it
        # (`_file_credit_note` in ereceipt_service), which is the fact the sentence is about.
        "sale_tax_system_unknown": {"system": "eta_ereceipt"},
    }
    unsupplied = {
        code: sorted(
            {
                field
                for _literal, field, _spec, _conversion in string.Formatter().parse(template)
                if field and field not in params.get(code, {})
            }
        )
        for code, template in reasons.SENTENCES.items()
    }
    unsupplied = {code: fields for code, fields in unsupplied.items() if fields}
    assert not unsupplied, (
        "these sentences name parameters this fixture does not supply, so the test would read a "
        f"template instead of a sentence: {unsupplied}"
    )
    for code in reasons.SENTENCES:
        text = reasons.english(reasons.say(code, **params.get(code, {})))
        assert "{" not in text, (code, text)
        assert text.strip() != "", code


def test_record_reason_writes_the_three_columns_together():
    row = _Row()
    ereceipt_service._record_reason(row, "config_fault", detail="bad key", delay_seconds=60)
    assert row.last_error_code == "config_fault"
    assert row.last_error_params == {"detail": "bad key", "delay_seconds": 60}
    # The sentence is the code's, not a site's: the same inputs give the same wording.
    expected = reasons.english(reasons.say("config_fault", detail="bad key", delay_seconds=60))
    assert row.last_error == expected


def test_clear_reason_clears_the_code_with_the_sentence():
    row = _Row()
    ereceipt_service._record_reason(row, "no_device")
    ereceipt_service._clear_reason(row)
    assert (row.last_error, row.last_error_code, row.last_error_params) == (None, None, None)


def test_reason_columns_are_the_three_values_a_constructor_needs():
    columns = ereceipt_service._reason_columns("no_device_credit_note")
    assert columns["last_error_code"] == "no_device_credit_note"
    assert columns["last_error_params"] == {}
    assert columns["last_error"] == reasons.SENTENCES["no_device_credit_note"]


def test_the_authority_words_are_a_quotation_and_ours_are_not():
    refused = reasons.say("authority_refused", authority_message="issuer RIN does not match")
    assert reasons.quotation(refused) == "issuer RIN does not match"
    invalid = reasons.say("authority_marked_invalid", status="Invalid", reasons=["item code"])
    assert reasons.quotation(invalid) == "item code"
    assert reasons.english(invalid) == "the authority marked this receipt Invalid: item code"
    # Ours carries the technical detail as a parameter and no quotation at all.
    ours = reasons.say("payload_build_failed", detail="KeyError: 'seller'")
    assert reasons.quotation(ours) is None
    assert "KeyError: 'seller'" in reasons.english(ours)


def test_every_quoted_code_names_the_parameter_its_quotation_arrives_in():
    for code in reasons.QUOTED:
        assert code in reasons.SENTENCES
        assert code in reasons.QUOTATION_PARAM, code
