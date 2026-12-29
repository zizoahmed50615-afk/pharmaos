"""Update-package verification failures (F-07b).

Separate from the licence error map on purpose: this runs in the CLI and in the
installer, not behind an HTTP route, and an update that cannot be verified is a
different event from a licence that cannot be read. `code` is the stable string
the installer and the support bundle print; `reason` says what failed.
"""


class UpdateVerificationError(Exception):
    """An update package could not be proven to come from the vendor."""

    def __init__(self, code: str, reason: str | None = None, message: str | None = None) -> None:
        self.code = code
        self.reason = reason
        super().__init__(message or (f"{code}: {reason}" if reason else code))


UPDATE_UNSIGNED = "update_unsigned"
UPDATE_KEY_NOT_BAKED = "update_key_not_baked"
UPDATE_UNKNOWN_KEY = "update_unknown_key"
UPDATE_INVALID_SIGNATURE = "update_invalid_signature"
UPDATE_MANIFEST_INVALID = "update_manifest_invalid"
UPDATE_TAMPERED = "update_tampered"
UPDATE_SCHEMA_DOWNGRADE = "update_schema_downgrade"
