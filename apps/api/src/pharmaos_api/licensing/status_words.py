"""The status vocabulary, in a module that imports nothing.

IT LIVES APART FROM runtime.py BECAUSE THE MODEL NEEDS IT. The ORM's CheckConstraint and the
migration that owns license_state's CHECK are generated from this tuple, so that the status word
has one source instead of four. Importing runtime.py into the model instead pulled `datetime.UTC`
(3.11+) into the models-versus-migrations check, which runs on the system interpreter - a
cross-file break the licensing tests could not see. This module is data: no imports, no logic.
"""

# Frozen status vocabulary (P4 §3) — mirrored by the license_state CHECK.
STATUS_UNLICENSED = "unlicensed"
STATUS_ACTIVE = "active"
STATUS_GRACE = "grace"
STATUS_READ_ONLY = "read_only"
#: The owner withdrew this licence (refund / abandoned install). Enforced like
#: READ_ONLY: the pharmacy keeps reading and exporting its data, and only a NEW
#: licence file (a different license_id) clears it. See licensing/revocation.py.
STATUS_REVOKED = "revoked"
STATUS_CLOCK_ERROR = "clock_error"
STATUS_KEY_LOST = "key_lost"
STATUS_ERROR = "error"
STATUS_TAMPER = "tamper"
#: The clock HMAC key could not be resolved through any link of its chain (OS
#: keyring, then <data_dir>/licence-clock.key). This is the machine failing to
#: hold a key, NOT the owner rolling a chain back: it has its own recovery, and
#: conflating the two accuses a paying pharmacy of fraud on its first reboot.
STATUS_CLOCK_KEY_UNAVAILABLE = "clock_key_unavailable"
#: THE ONE LIST. The status word exists in four places - this vocabulary, the ORM
#: model's CheckConstraint, the migration that owns the table's CHECK, and the
#: chain's closed event Literal - and until 25 Dec 2026 nothing made them agree.
#: A migration that re-added the table's CHECK without 'revoked' cost an afternoon
#: of red tests in suites that had nothing to do with it: the row was refused by
#: the database, the evaluation caught the IntegrityError and answered `error`, and
#: every test asserting a status saw `error` instead. The model and the migration
#: are now generated from this tuple, and
#: tests/licensing/test_the_status_vocabulary_is_one_list.py fails if the database
#: the tests actually run on disagrees with it.
STATUS_VOCABULARY: tuple[str, ...] = (
    STATUS_UNLICENSED,
    STATUS_ACTIVE,
    STATUS_GRACE,
    STATUS_READ_ONLY,
    STATUS_REVOKED,
    STATUS_CLOCK_ERROR,
    STATUS_KEY_LOST,
    STATUS_ERROR,
    STATUS_TAMPER,
    STATUS_CLOCK_KEY_UNAVAILABLE,
)
