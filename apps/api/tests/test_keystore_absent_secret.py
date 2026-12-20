"""An ABSENT device secret on a provisioned device is a recovery event, not a first run.

A keyring read that FAILS already raises in production (test_keystore_read_failure).
This file covers the quieter case: the read succeeds and the entry is simply not there.
Generating a replacement would invalidate every session (JWT), make existing encrypted
fields unreadable (field key), make every backup undecryptable (backup key), or lock
every till out of a gateway that still holds the old token - all while the app looks
fine.

The device marker is the PostgreSQL cluster: PG_VERSION present means this device has
data, so a missing key cannot be "first run".
"""

import pathlib

import pytest

from pharmaos_api import config as config_module
from pharmaos_api.security import keystore


class _ProdSettings:
    is_production = True


@pytest.fixture
def provisioned(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[pathlib.Path, list[str]]:
    """Production, a cluster on disk, every secret absent - and a record of every
    secret anything tries to WRITE, so "nothing was generated" is provable rather
    than assumed."""
    (tmp_path / "pgdata").mkdir()
    (tmp_path / "pgdata" / "PG_VERSION").write_text("17\n", encoding="utf-8")
    monkeypatch.setattr(config_module, "default_data_dir", lambda: tmp_path)
    monkeypatch.setattr(keystore, "get_settings", lambda: _ProdSettings())
    monkeypatch.setattr(keystore, "get_secret", lambda name: None)
    written: list[str] = []
    monkeypatch.setattr(keystore, "set_secret", lambda name, value: written.append(name))
    return tmp_path, written


@pytest.mark.parametrize(
    ("entry", "call"),
    [
        ("JWT_PRIVATE_KEY", keystore.ensure_jwt_keypair),
        ("ENCRYPTION_KEY", keystore.ensure_encryption_key),
        ("BACKUP_ENCRYPTION_KEY", keystore.ensure_backup_key),
        ("TILL_GATEWAY_TOKEN", keystore.ensure_till_gateway_token),
    ],
)
def test_absent_secret_on_a_provisioned_device_refuses(
    provisioned: tuple[pathlib.Path, list[str]], entry: str, call: object
) -> None:
    marker_dir, _ = provisioned
    with pytest.raises(keystore.KeystoreUnavailableError) as raised:
        call()  # type: ignore[operator]
    message = str(raised.value)
    assert entry in message, f"the error does not name the missing entry: {message}"
    assert keystore.SERVICE_NAME in message, f"the error does not name the store: {message}"
    assert (
        str(marker_dir / "pgdata" / "PG_VERSION") in message
    ), f"the error does not name the marker it checked: {message}"


def test_nothing_is_written_when_the_refusal_fires(
    provisioned: tuple[pathlib.Path, list[str]],
) -> None:
    """The refusal has to come BEFORE the generation, not after it.

    This asserts on the recorded writes rather than on a subsequent read: get_secret
    is stubbed to return None for everything in this fixture, so a read proves
    nothing about whether a key was generated. With _refuse_secret_regeneration made
    a no-op, this test fails on the first ensure_* call and names the entry that was
    written.
    """
    _, written = provisioned
    for call in (
        keystore.ensure_jwt_keypair,
        keystore.ensure_encryption_key,
        keystore.ensure_backup_key,
        keystore.ensure_till_gateway_token,
    ):
        with pytest.raises(keystore.KeystoreUnavailableError):
            call()
    assert written == [], f"a secret was generated before the refusal: {written}"


def test_first_run_with_no_cluster_still_generates(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A device with no cluster is a first run: generating is the correct behaviour."""
    monkeypatch.setattr(config_module, "default_data_dir", lambda: tmp_path)
    monkeypatch.setattr(keystore, "get_settings", lambda: _ProdSettings())
    monkeypatch.setattr(keystore, "get_secret", lambda name: None)
    written: dict[str, str] = {}
    monkeypatch.setattr(keystore, "set_secret", lambda name, value: written.update({name: value}))
    key = keystore.ensure_encryption_key()
    assert len(key) == 32
    assert "ENCRYPTION_KEY" in written
