"""The provisioning checklist: names what is missing, and never prints a secret.

Unit tests only. The keystore is a dict, the settings object is a stub, and no device is involved;
what is asserted is the shape of the answer an operator sees and the read-back that makes a write
count as written.
"""

from __future__ import annotations

from pharmaos_api.services.compliance import eta_provisioning as prov


class Settings:
    eta_identity_url = "https://id.preprod.eta.gov.eg"
    eta_api_url = "https://api.preprod.eta.gov.eg"
    eta_portal_url = "https://preprod.invoicing.eta.gov.eg"
    eta_client_id = "client-id"
    eta_pos_serial = "POS-1"
    eta_pos_os_version = "Windows 11"
    eta_pos_model_framework = "1"


SECRETS = {"ETA_CLIENT_SECRET": "s3cret-value", "ETA_PRESHARED_KEY": "psk-value"}


def test_a_full_device_reports_complete_and_never_reveals_a_secret():
    report = prov.checklist(Settings(), read_secret=SECRETS.get)
    assert report["complete"] is True
    assert report["missing"] == []
    text = repr(report)
    assert "s3cret-value" not in text
    assert "psk-value" not in text
    # A fingerprint is there so two devices can be compared without either revealing the value.
    assert report["keystore"]["ETA_CLIENT_SECRET"]["sha256_prefix"]
    assert report["keystore"]["ETA_CLIENT_SECRET"]["length"] == len("s3cret-value")


def test_every_missing_thing_is_named_with_the_env_var_that_carries_it():
    class Bare(Settings):
        eta_client_id = None
        eta_pos_serial = ""

    report = prov.checklist(Bare(), read_secret={}.get)
    assert report["complete"] is False
    joined = " ".join(report["missing"])
    assert "keystore entry ETA_CLIENT_SECRET is not set" in joined
    assert "keystore entry ETA_PRESHARED_KEY is not set" in joined
    assert "setting eta_client_id (env ETA_CLIENT_ID) is not set" in joined
    assert "setting eta_pos_serial (env ETA_POS_SERIAL) is not set" in joined
    # A field that IS set is not named.
    assert "eta_api_url" not in joined


def test_secret_input_accepts_either_key_names():
    provided, problems = prov.parse_secret_input(
        {"client_secret": "a", "ETA_PRESHARED_KEY": "b"}
    )
    assert problems == []
    assert provided == {"ETA_CLIENT_SECRET": "a", "ETA_PRESHARED_KEY": "b"}


def test_an_empty_secret_is_named_rather_than_written():
    provided, problems = prov.parse_secret_input({"client_secret": "   "})
    assert provided == {}
    assert any("client_secret was given but empty" in item for item in problems)


def test_no_secret_at_all_says_what_was_expected():
    provided, problems = prov.parse_secret_input({})
    assert provided == {}
    assert problems and "client_secret" in problems[0] and "pre_shared_key" in problems[0]


def test_a_write_that_does_not_read_back_is_a_failure():
    store: dict[str, str] = {}

    def set_secret(name: str, value: str) -> None:
        if name == "ETA_PRESHARED_KEY":
            return  # a keystore that silently drops the second write
        store[name] = value

    written, problems = prov.write_secrets(
        {"ETA_CLIENT_SECRET": "a", "ETA_PRESHARED_KEY": "b"},
        set_secret=set_secret,
        read_secret=store.get,
    )
    assert written == ["ETA_CLIENT_SECRET", "ETA_PRESHARED_KEY"]
    assert problems == ["ETA_PRESHARED_KEY did not read back identically after writing"]


def test_the_serial_comparison_never_calls_an_empty_side_a_match():
    assert prov.serial_comparison(None, None) == {}
    assert prov.serial_comparison("abc", None) == {}
    # A device with no serial cannot match anything, and must not read as "fine".
    assert prov.serial_comparison(None, "abc")["matches"] is False
    assert prov.serial_comparison("", "abc")["matches"] is False


def test_the_serial_comparison_trims_but_does_not_normalise_case():
    assert prov.serial_comparison("abc123", " abc123 ")["matches"] is True
    assert prov.serial_comparison("abc123", "ABC123")["matches"] is False
    assert prov.serial_comparison("abc123", "abc124")["matches"] is False
