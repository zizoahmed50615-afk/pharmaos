"""M1: the reference schema cannot hold a row that does not say where it came from.

The migration is the rule; this test is what stops the rule from eroding. It
parses the migration text rather than a live database so it runs everywhere, and
it fails when someone adds a `ref.*` table without provenance, or relaxes a
NOT NULL.

Structure enforced on every reference row table (ref.source, ref.ingredient,
ref.alias, ref.product, ref.product_ingredient, ref.interaction):
    source_id       NOT NULL
    dataset_version NOT NULL
    review_status   NOT NULL
    attestation_id  present, and NOT NULL whenever review_status = 'reviewed'
ref.source is exempt from source_id: it IS the source.
ref.attestation, ref.dataset and ref.change_report are not row tables and are
listed as exemptions here so a new table cannot silently join them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO_ROOT / "supabase" / "migrations"
DOWNS = REPO_ROOT / "packages" / "db" / "downs"

REF_MIGRATION = MIGRATIONS / "20261212002300_ref_schema.sql"
REF_DOWN = DOWNS / "20261212002300_ref_schema_down.sql"
REVIEW_BASIS_MIGRATION = MIGRATIONS / "20261212002200_ddi_review_basis.sql"
REVIEW_BASIS_DOWN = DOWNS / "20261212002200_ddi_review_basis_down.sql"

# Tables that must carry the four provenance columns.
PROVENANCE_TABLES = (
    "source",
    "ingredient",
    "alias",
    "product",
    "product_ingredient",
    "interaction",
)
# Documented exemptions (not row tables).
EXEMPT_TABLES = ("attestation", "dataset", "change_report")
# ref.source is the source registry itself, so it has no source_id column.
TABLES_WITHOUT_SOURCE_ID = ("source",)


def _table_body(sql: str, table: str) -> str:
    match = re.search(
        rf"CREATE TABLE (?:IF NOT EXISTS )?ref\.{table} \((.*?)\n\);",
        sql,
        re.DOTALL,
    )
    assert match is not None, f"CREATE TABLE ref.{table} not found in the migration"
    return match.group(1)


@pytest.fixture(scope="module")
def ref_sql() -> str:
    return REF_MIGRATION.read_text(encoding="utf-8")


def test_migration_creates_the_ref_schema(ref_sql: str) -> None:
    assert "CREATE SCHEMA IF NOT EXISTS ref;" in ref_sql


def test_every_ref_table_is_classified(ref_sql: str) -> None:
    """A new ref table must be either provenance-bearing or a documented exemption."""

    created = set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?ref\.(\w+) \(", ref_sql))

    assert created == set(PROVENANCE_TABLES) | set(EXEMPT_TABLES)


@pytest.mark.parametrize("table", PROVENANCE_TABLES)
def test_provenance_columns_are_required(ref_sql: str, table: str) -> None:
    body = _table_body(ref_sql, table)

    if table not in TABLES_WITHOUT_SOURCE_ID:
        assert re.search(
            r"source_id\s+VARCHAR\(\d+\)\s+NOT NULL", body
        ), f"ref.{table}.source_id must be NOT NULL"
    assert re.search(
        r"dataset_version\s+VARCHAR\(\d+\)\s+NOT NULL", body
    ), f"ref.{table}.dataset_version must be NOT NULL"
    assert re.search(
        r"review_status\s+VARCHAR\(\d+\)\s+NOT NULL", body
    ), f"ref.{table}.review_status must be NOT NULL"
    assert re.search(
        r"attestation_id\s+UUID\s+REFERENCES ref\.attestation\(id\)", body
    ), f"ref.{table}.attestation_id must reference ref.attestation"


@pytest.mark.parametrize("table", PROVENANCE_TABLES)
def test_reviewed_requires_an_attestation(ref_sql: str, table: str) -> None:
    """'reviewed' without a signature is the exact defect M0 exists to prevent."""

    body = _table_body(ref_sql, table)

    assert (
        "review_status <> 'reviewed' OR attestation_id IS NOT NULL" in body
    ), f"ref.{table} must forbid review_status='reviewed' without attestation_id"


def test_dataset_release_cannot_be_reviewed_without_attestation(ref_sql: str) -> None:
    body = _table_body(ref_sql, "dataset")

    assert "release_status <> 'REVIEWED'" in body
    assert "review_basis = 'human_attested'" in body
    assert "attestation_id IS NOT NULL" in body


def test_interaction_pairs_have_one_canonical_order(ref_sql: str) -> None:
    body = _table_body(ref_sql, "interaction")

    assert "CHECK (ingredient_a < ingredient_b)" in body


def test_ref_down_migration_drops_every_table(ref_sql: str) -> None:
    down = REF_DOWN.read_text(encoding="utf-8")

    for table in set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?ref\.(\w+) \(", ref_sql)):
        assert f"DROP TABLE IF EXISTS ref.{table};" in down, f"down migration misses ref.{table}"
    assert "DROP SCHEMA IF EXISTS ref;" in down


def test_review_basis_migration_states_its_default() -> None:
    """An absent basis must read as 'unknown', never as a review."""

    sql = REVIEW_BASIS_MIGRATION.read_text(encoding="utf-8")

    assert "ADD COLUMN IF NOT EXISTS review_basis VARCHAR(30) NOT NULL DEFAULT 'unknown'" in sql
    for basis in ("human_attested", "machine_extracted", "unknown"):
        assert f"'{basis}'" in sql
    assert "review_basis IN (" in sql


def test_review_basis_down_migration_removes_the_column() -> None:
    down = REVIEW_BASIS_DOWN.read_text(encoding="utf-8")

    assert "DROP COLUMN IF EXISTS review_basis" in down
    assert "DROP CONSTRAINT IF EXISTS chk_ddi_dataset_review_basis" in down


def test_supported_schema_version_matches_the_newest_migration() -> None:
    """The backup gate compares against this constant.

    If a migration lands without bumping it, a device carrying the new schema
    stamps a version the same build then refuses to restore (backup_service
    rejects any backup NEWER than SUPPORTED_SCHEMA_VERSION). That is a silent
    restore failure, so the constant is checked against the newest file here.
    """

    from pharmaos_api.services import backup_service

    stamps = sorted(path.name.split("_", 1)[0] for path in MIGRATIONS.glob("*.sql"))

    assert (
        stamps[-1] == backup_service.SUPPORTED_SCHEMA_VERSION
    ), "SUPPORTED_SCHEMA_VERSION must equal the newest migration stamp"


def test_renumbered_migrations_clean_the_old_tracking_rows() -> None:
    """A device that ran the old numbering tracks the old file stems.

    The renamed files must remove those rows, or the tracking table keeps
    pointing at files that no longer exist. Both statements are guarded by
    to_regclass so a plain psql application (CI) still works.
    """

    for path, stale in (
        (REVIEW_BASIS_MIGRATION, "20261212000100_ddi_review_basis"),
        (REF_MIGRATION, "20261212000200_ref_schema"),
    ):
        sql = path.read_text(encoding="utf-8")
        assert "to_regclass('_pharmaos_migrations') IS NOT NULL" in sql
        assert f"version = '{stale}'" in sql


RECORD_CORRECTION = MIGRATIONS / "20261212002400_ddi_release_record_correction.sql"
RECORD_CORRECTION_DOWN = DOWNS / "20261212002400_ddi_release_record_correction_down.sql"


def test_release_record_correction_states_what_ships() -> None:
    """The row said CLINICALLY_APPROVED for a dataset the installer does not carry.

    A record that an auditor or a future feature reads as truth must describe the
    device, not the artifact on somebody's build machine.
    """

    sql = RECORD_CORRECTION.read_text(encoding="utf-8")

    assert "'NOT_BUNDLED'" in sql
    # scoped to the two machine-produced versions, not to every approved row
    assert "'0.4.0-approved', '0.5.0-approved'" in sql
    assert "release_status       = 'NOT_BUNDLED'" in sql
    assert "review_basis         = 'machine_extracted'" in sql
    # the reviewer attribution was produced by a migration, so it is cleared
    assert "pharmacist_reviewer_id = NULL" in sql
    # the old CHECK is found by description, so a renamed constraint cannot break it
    assert "pg_get_constraintdef(c.oid) ILIKE '%release_status%'" in sql


def test_release_record_correction_down_is_deliberately_not_a_rollback() -> None:
    down = RECORD_CORRECTION_DOWN.read_text(encoding="utf-8")

    assert "لا يعكس شيئًا" in down
    # a mechanical rollback would restore the false claim; the file says so
    assert "CLINICALLY_APPROVED" in down


INSTALLER_RELEASE_SPEC = REPO_ROOT / "installer" / "ddi-runtime-release.json"


def test_installer_spec_declares_no_dataset_when_none_is_bundled() -> None:
    """The build input must not claim a dataset the installer does not carry.

    A spec that kept CLINICALLY_APPROVED beside a machine_extracted basis would
    be worse than the original: a reader who sees the basis assumes the status
    was corrected too.
    """

    spec = json.loads(INSTALLER_RELEASE_SPEC.read_text(encoding="utf-8"))

    assert spec["release_status"] == "NOT_BUNDLED"
    assert spec["review_basis"] == "machine_extracted"
    # an empty list is the statement that nothing is bundled
    assert spec["required_runtime_files"] == []
    assert "note_ar" in spec


def test_the_release_spec_file_list_is_a_claim_the_build_can_keep() -> None:
    """The runtime file list has to be true at both ends, not just one.

    test_installer_spec_declares_no_dataset_when_none_is_bundled pins the empty
    list for NOT_BUNDLED, and it is right: a list of required files is a claim
    about what ships, so under NOT_BUNDLED the honest value is empty. What that
    test cannot do is fail when the list is populated, because it never looks at
    a bundled release. This one does, so a spec that lists files for a release
    that bundles nothing, or lists none for a release that bundles something,
    is red here rather than found later by an installer that shipped neither.
    """

    spec = json.loads(INSTALLER_RELEASE_SPEC.read_text(encoding="utf-8"))

    if spec["release_status"] == "NOT_BUNDLED":
        assert (
            spec["required_runtime_files"] == []
        ), "NOT_BUNDLED means nothing ships, so no runtime file can be required"
    else:
        assert spec[
            "required_runtime_files"
        ], "a release that is bundled must name the runtime files it ships"


def test_record_correction_down_contains_no_executable_statement() -> None:
    """The down file is inert by design, and that is asserted, not assumed.

    verify-up-down.sh can only prove the schema converges after 02400, not that
    the change reverses, because a reverse would restore a false claim. This
    test pins the intent: if someone later pastes real SQL into that down file,
    it fails and forces the decision instead of quietly passing the gate.
    """

    lines = RECORD_CORRECTION_DOWN.read_text(encoding="utf-8").splitlines()
    statements = [
        line.strip() for line in lines if line.strip() and not line.strip().startswith("--")
    ]

    assert statements == []
