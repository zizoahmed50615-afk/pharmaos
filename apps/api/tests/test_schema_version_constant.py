"""The runtime's supported schema version must be the newest migration.

Run 49345885779, step 9: the rehearsal made a backup and the restore refused it.

  owner restore rejected: backup schema 20261214000100 is NEWER than this runtime
  supports (20261213000200) - upgrade PharmaOS first

The constant is maintained by hand next to the migrations, and nothing checked it.
So a migration could be added - and was, 20261214000100 - while the runtime still
believed its schema was one release older, and then rejected the backups it had just
written itself. This test is the check that was missing: it fails the moment the two
disagree, which is before a device can produce a backup it cannot restore.
"""

from pathlib import Path

from pharmaos_api.services.backup_service import SUPPORTED_SCHEMA_VERSION

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "supabase" / "migrations"


def test_supported_schema_version_is_the_newest_migration() -> None:
    versions = sorted(path.stem.split("_")[0] for path in MIGRATIONS_DIR.glob("*.sql"))
    assert versions, f"no migrations found under {MIGRATIONS_DIR}"
    newest = versions[-1]
    assert newest == SUPPORTED_SCHEMA_VERSION, (
        "backup_service.SUPPORTED_SCHEMA_VERSION is "
        f"{SUPPORTED_SCHEMA_VERSION!r} but the newest migration is {newest!r}. A "
        "runtime that believes its schema is older than it is rejects its own "
        "backups as too new, which is exactly what the rehearsal hit at step 9."
    )
