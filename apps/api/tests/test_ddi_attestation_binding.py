"""20261213000200: a row may only ship as reviewed when a named pharmacist signed
the exact content hash that ships.

The Python gate (`tools/ddi_release_gate.py`) decides what a build stages. These
tests cover the database rule, which is what a running POS trusts: if the trigger
lets a row through, the app has no way to know it was never signed.

Run: TEST_DATABASE_URL=... pytest apps/api/tests/test_ddi_attestation_binding.py
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import DdiDatasetVersion, Role, User
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import ddi_service

HASH_A = "a" * 64
HASH_B = "b" * 64


async def _user(db_session: AsyncSession, role_code: str) -> User:
    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    user = User(
        username=f"{role_code}_{uuid.uuid4().hex[:8]}",
        full_name=f"{role_code} person",
        password_hash=hash_password("T3st@user!"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.commit()
    return user


def _dataset_id() -> str:
    return f"ds-{uuid.uuid4().hex[:8]}"


def _version() -> str:
    return f"t-{uuid.uuid4().hex[:10]}"


async def _insert_attestation(
    owner_session: AsyncSession,
    *,
    dataset_id: str,
    dataset_version: str,
    scope_hash: str,
    reviewer_user_id: uuid.UUID | None,
    licence: str | None = "EG-PH-112233",
) -> uuid.UUID:
    attestation_id = (
        await owner_session.execute(
            text("""
                INSERT INTO ref.attestation (
                    dataset_id, dataset_version, scope_hash, reviewer_name,
                    reviewer_licence, reviewer_role, signed_at, signature,
                    public_key_id, statement_ar, reviewer_user_id
                ) VALUES (
                    :dataset_id, :dataset_version, :scope_hash, 'typed by hand',
                    :licence, 'typed by hand', NOW(), :signature,
                    'test-key', 'أقر بأنني راجعت هذه الأزواج', :reviewer_user_id
                ) RETURNING id
                """),
            {
                "dataset_id": dataset_id,
                "dataset_version": dataset_version,
                "scope_hash": scope_hash,
                "licence": licence,
                "signature": b"\x00",
                "reviewer_user_id": reviewer_user_id,
            },
        )
    ).scalar_one()
    await owner_session.commit()
    return attestation_id


async def _insert_dataset(
    owner_session: AsyncSession,
    *,
    dataset_id: str,
    version: str,
    content_hash: str,
    attestation_id: uuid.UUID | None,
    release_status: str = "REVIEWED",
) -> None:
    await owner_session.execute(
        text("""
            INSERT INTO ref.dataset (
                dataset_id, version, release_status, review_basis, built_at,
                content_hash, attestation_id
            ) VALUES (
                :dataset_id, :version, :release_status, 'human_attested', NOW(),
                :content_hash, :attestation_id
            )
            """),
        {
            "dataset_id": dataset_id,
            "version": version,
            "release_status": release_status,
            "content_hash": content_hash,
            "attestation_id": attestation_id,
        },
    )
    await owner_session.commit()


async def _insert_source(
    owner_session: AsyncSession,
    *,
    dataset_version: str,
    attestation_id: uuid.UUID,
) -> str:
    source_id = f"src_{uuid.uuid4().hex[:8]}"
    await owner_session.execute(
        text("""
            INSERT INTO ref.source (
                source_id, title, publisher, retrieved_at, document_sha256, licence,
                rights_basis, dataset_version, review_status, attestation_id
            ) VALUES (
                :source_id, 'Label', 'EMA', NOW(), :document_sha256, 'open_licence',
                'open_licence', :dataset_version, 'reviewed', :attestation_id
            )
            """),
        {
            "source_id": source_id,
            "document_sha256": "c" * 64,
            "dataset_version": dataset_version,
            "attestation_id": attestation_id,
        },
    )
    await owner_session.commit()
    return source_id


async def _insert_ingredient(
    owner_session: AsyncSession,
    *,
    source_id: str,
    dataset_version: str,
    attestation_id: uuid.UUID,
) -> str:
    ingredient_id = f"ing_{uuid.uuid4().hex[:8]}"
    await owner_session.execute(
        text("""
            INSERT INTO ref.ingredient (
                ingredient_id, preferred_name, namespace, source_id,
                dataset_version, review_status, attestation_id
            ) VALUES (
                :ingredient_id, :preferred_name, 'local', :source_id,
                :dataset_version, 'reviewed', :attestation_id
            )
            """),
        {
            "ingredient_id": ingredient_id,
            "preferred_name": f"Ingredient {ingredient_id}",
            "source_id": source_id,
            "dataset_version": dataset_version,
            "attestation_id": attestation_id,
        },
    )
    await owner_session.commit()
    return ingredient_id


async def _insert_interaction(
    owner_session: AsyncSession,
    *,
    source_id: str,
    ingredient_a: str,
    ingredient_b: str,
    dataset_version: str,
    attestation_id: uuid.UUID | None,
    review_status: str = "reviewed",
) -> None:
    # ref.interaction carries CHECK (ingredient_a < ingredient_b) and the two
    # ids are generated, so the pair arrives in random order. Sort it here so
    # every caller inserts a valid row and the tests below can be about the
    # attestation rules; the ordering rule itself is proved separately by
    # test_a_reversed_pair_is_rejected_by_the_pair_order_constraint rather than
    # worked around here.
    ingredient_a, ingredient_b = sorted((ingredient_a, ingredient_b))
    await owner_session.execute(
        text("""
            INSERT INTO ref.interaction (
                pair_id, ingredient_a, ingredient_b, severity_label, severity_taxonomy,
                evidence_type, source_section, runtime_action,
                source_id, dataset_version, review_status, attestation_id
            ) VALUES (
                :pair_id, :ingredient_a, :ingredient_b, 'contraindicated', 'x_d',
                'label', '4.5', 'alert_and_require_ack',
                :source_id, :dataset_version, :review_status, :attestation_id
            )
            """),
        {
            "pair_id": f"pair-{uuid.uuid4().hex[:8]}",
            "ingredient_a": ingredient_a,
            "ingredient_b": ingredient_b,
            "source_id": source_id,
            "dataset_version": dataset_version,
            "review_status": review_status,
            "attestation_id": attestation_id,
        },
    )
    await owner_session.commit()


async def _insert_interaction_raw(
    owner_session: AsyncSession,
    *,
    source_id: str,
    ingredient_a: str,
    ingredient_b: str,
    dataset_version: str,
    attestation_id: uuid.UUID | None,
) -> None:
    """Insert a pair without ordering it, so the constraint has to speak."""

    await owner_session.execute(
        text("""
            INSERT INTO ref.interaction (
                pair_id, ingredient_a, ingredient_b, severity_label, severity_taxonomy,
                evidence_type, source_section, runtime_action,
                source_id, dataset_version, review_status, attestation_id
            ) VALUES (
                :pair_id, :ingredient_a, :ingredient_b, 'contraindicated', 'x_d',
                'label', '4.5', 'alert_and_require_ack',
                :source_id, :dataset_version, 'reviewed', :attestation_id
            )
            """),
        {
            "pair_id": f"pair-{uuid.uuid4().hex[:8]}",
            "ingredient_a": ingredient_a,
            "ingredient_b": ingredient_b,
            "source_id": source_id,
            "dataset_version": dataset_version,
            "attestation_id": attestation_id,
        },
    )
    await owner_session.commit()


async def _signed_release(
    owner_session: AsyncSession, db_session: AsyncSession, pharmacist: User
) -> tuple[str, str, uuid.UUID]:
    """A REVIEWED release covered by an attestation, with one reviewed source."""

    dataset_id = _dataset_id()
    dataset_version = _version()
    attestation_id = await _insert_attestation(
        owner_session,
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        scope_hash=HASH_A,
        reviewer_user_id=pharmacist.id,
    )
    await _insert_dataset(
        owner_session,
        dataset_id=dataset_id,
        version=dataset_version,
        content_hash=HASH_A,
        attestation_id=attestation_id,
    )
    return dataset_id, dataset_version, attestation_id


async def test_attestation_from_a_cashier_is_refused(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    """A signature is a pharmacist act, not a role name typed into a column."""

    cashier = await _user(db_session, "cashier")
    with pytest.raises(DBAPIError, match="may not attest"):
        await _insert_attestation(
            owner_session,
            dataset_id=_dataset_id(),
            dataset_version=_version(),
            scope_hash=HASH_A,
            reviewer_user_id=cashier.id,
        )
    await owner_session.rollback()


async def test_attestation_without_a_user_row_is_refused(db_session: AsyncSession) -> None:
    """A free-text reviewer name is not a named person."""

    with pytest.raises(DBAPIError, match="reviewer_user_id"):
        await _insert_attestation(
            db_session,
            dataset_id=_dataset_id(),
            dataset_version=_version(),
            scope_hash=HASH_A,
            reviewer_user_id=None,
        )
    await db_session.rollback()


async def test_attestation_without_a_licence_number_is_refused(db_session: AsyncSession) -> None:
    """The licence held at signing is part of the signature, so it cannot be blank."""

    pharmacist = await _user(db_session, "pharmacist")
    with pytest.raises(DBAPIError, match="reviewer_licence"):
        await _insert_attestation(
            db_session,
            dataset_id=_dataset_id(),
            dataset_version=_version(),
            scope_hash=HASH_A,
            reviewer_user_id=pharmacist.id,
            licence="   ",
        )
    await db_session.rollback()


async def test_role_and_name_are_snapshotted_from_the_user(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    """What the pharmacist held at signing, not what the caller typed."""

    pharmacist = await _user(db_session, "pharmacist")
    dataset_version = _version()
    await _insert_attestation(
        owner_session,
        dataset_id=_dataset_id(),
        dataset_version=dataset_version,
        scope_hash=HASH_A,
        reviewer_user_id=pharmacist.id,
    )
    row = (
        await db_session.execute(
            text(
                "SELECT reviewer_name, reviewer_role, reviewer_role_code "
                "FROM ref.attestation WHERE dataset_version = :v"
            ),
            {"v": dataset_version},
        )
    ).one()
    assert row.reviewer_name == pharmacist.full_name
    assert row.reviewer_role == "pharmacist"
    assert row.reviewer_role_code == "pharmacist"


async def test_attestation_cannot_be_edited(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    """Append-only: a correction is a new attestation, not an edit."""

    pharmacist = await _user(db_session, "pharmacist")
    dataset_version = _version()
    await _insert_attestation(
        owner_session,
        dataset_id=_dataset_id(),
        dataset_version=dataset_version,
        scope_hash=HASH_A,
        reviewer_user_id=pharmacist.id,
    )
    # The ATTACK runs on the owner's connection for the same reason the insert does: the
    # serving role cannot touch this table at all, so its refusal would be the grant and the
    # append-only trigger underneath would never be reached. What is asserted is unchanged.
    with pytest.raises(DBAPIError, match="append-only"):
        await owner_session.execute(
            text(
                "UPDATE ref.attestation SET reviewer_licence = 'EG-PH-999' "
                "WHERE dataset_version = :v"
            ),
            {"v": dataset_version},
        )
        await owner_session.commit()
    await owner_session.rollback()


async def test_reviewed_dataset_needs_an_attestation_over_its_own_hash(
    db_session: AsyncSession,
    owner_session: AsyncSession,
) -> None:
    """Pointing at *some* attestation is not coverage."""

    pharmacist = await _user(db_session, "pharmacist")
    dataset_id = _dataset_id()
    dataset_version = _version()
    attestation_id = await _insert_attestation(
        owner_session,
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        scope_hash=HASH_A,
        reviewer_user_id=pharmacist.id,
    )
    with pytest.raises(DBAPIError, match="does not cover"):
        await _insert_dataset(
            owner_session,
            dataset_id=dataset_id,
            version=dataset_version,
            content_hash=HASH_B,
            attestation_id=attestation_id,
        )
    await db_session.rollback()


async def test_reviewed_row_needs_a_covered_release(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    """A reviewed row that cites another release's attestation is refused."""

    pharmacist = await _user(db_session, "pharmacist")
    _, dataset_version, attestation_id = await _signed_release(
        owner_session, db_session, pharmacist
    )
    source_id = await _insert_source(
        owner_session, dataset_version=dataset_version, attestation_id=attestation_id
    )
    ingredient_a = await _insert_ingredient(
        owner_session,
        source_id=source_id,
        dataset_version=dataset_version,
        attestation_id=attestation_id,
    )
    ingredient_b = await _insert_ingredient(
        owner_session,
        source_id=source_id,
        dataset_version=dataset_version,
        attestation_id=attestation_id,
    )
    with pytest.raises(DBAPIError, match="does not cover"):
        await _insert_interaction(
            owner_session,
            source_id=source_id,
            ingredient_a=ingredient_a,
            ingredient_b=ingredient_b,
            dataset_version=f"{dataset_version}-other",
            attestation_id=attestation_id,
        )
    await db_session.rollback()


async def test_a_signed_row_inside_the_covered_release_is_accepted(
    db_session: AsyncSession,
    owner_session: AsyncSession,
) -> None:
    pharmacist = await _user(db_session, "pharmacist")
    _, dataset_version, attestation_id = await _signed_release(
        owner_session, db_session, pharmacist
    )
    source_id = await _insert_source(
        owner_session, dataset_version=dataset_version, attestation_id=attestation_id
    )
    ingredient_a = await _insert_ingredient(
        owner_session,
        source_id=source_id,
        dataset_version=dataset_version,
        attestation_id=attestation_id,
    )
    ingredient_b = await _insert_ingredient(
        owner_session,
        source_id=source_id,
        dataset_version=dataset_version,
        attestation_id=attestation_id,
    )
    await _insert_interaction(
        owner_session,
        source_id=source_id,
        ingredient_a=ingredient_a,
        ingredient_b=ingredient_b,
        dataset_version=dataset_version,
        attestation_id=attestation_id,
    )


async def test_signer_need_not_equal_the_version_row_reviewer(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    """The bug this rule must never reintroduce.

    The first design required the sign-off reviewer to equal
    `public.ddi_dataset_versions.pharmacist_reviewer_id`, and
    `attest_dataset_review()` overwrote that column with whoever attested: two
    copies of one fact written by two paths, so a valid signature was refused
    whenever the paths disagreed. The attestation is the fact; the copy is not.
    """

    pharmacist_a = await _user(db_session, "pharmacist")
    pharmacist_b = await _user(db_session, "pharmacist")

    # The shipped record names pharmacist B as the dataset's reviewer.
    version_row = DdiDatasetVersion(
        dataset_id=_dataset_id(),
        dataset_version=_version(),
        release_status="CLINICALLY_APPROVED",
        pharmacist_reviewer_id=pharmacist_b.id,
        reviewed_at=datetime.now(UTC),
    )
    db_session.add(version_row)
    await db_session.commit()

    # Pharmacist A signs the artifact. That must be accepted on its own terms.
    attestation_id = await _insert_attestation(
        owner_session,
        dataset_id=version_row.dataset_id,
        dataset_version=version_row.dataset_version,
        scope_hash=HASH_A,
        reviewer_user_id=pharmacist_a.id,
    )
    stored = (
        await db_session.execute(
            text("SELECT reviewer_user_id FROM ref.attestation WHERE id = :id"),
            {"id": attestation_id},
        )
    ).scalar_one()
    assert stored == pharmacist_a.id


async def test_dataset_attestation_state_reports_coverage(
    db_session: AsyncSession, owner_session: AsyncSession
) -> None:
    """The POS asks the same question the trigger answers, and gets the same answer."""

    pharmacist = await _user(db_session, "pharmacist")
    _, dataset_version, _ = await _signed_release(owner_session, db_session, pharmacist)

    covered = await ddi_service.dataset_attestation_state(db_session, dataset_version, HASH_A)
    assert covered["attested"] is True
    assert covered["reviewer_name"] == pharmacist.full_name
    assert covered["reviewer_licence"] == "EG-PH-112233"

    unsigned = await ddi_service.dataset_attestation_state(db_session, dataset_version, HASH_B)
    assert unsigned["attested"] is False
    assert unsigned["reason"] == "no_covering_attestation"

    unknown = await ddi_service.dataset_attestation_state(db_session, None, None)
    assert unknown["attested"] is False


async def test_an_unsigned_release_is_not_reported_as_no_interactions(
    db_session: AsyncSession, tmp_path
) -> None:
    """dataset_unattested is a different statement from "checked, nothing found"."""

    root = tmp_path / "artifact"
    (root / "ddi").mkdir(parents=True)
    (root / "catalog").mkdir(parents=True)
    (root / "catalog" / "global-ingredients.jsonl").write_text(
        '{"ingredient_id": "ing_a", "name": "Warfarin"}\n'
        '{"ingredient_id": "ing_b", "name": "Clarithromycin"}\n',
        encoding="utf-8",
    )
    (root / "ddi" / "approved-interactions.jsonl").write_text(
        '{"ingredient_a": "ing_a", "ingredient_b": "ing_b", '
        '"clinical_review_status": "approved", "runtime_action": "alert_and_require_ack"}\n',
        encoding="utf-8",
    )
    (root / "manifest.json").write_text(
        '{"dataset_id": "ds", "dataset_version": "t-unsigned", '
        '"release_status": "CLINICALLY_APPROVED"}',
        encoding="utf-8",
    )

    # A basket that touches one ingredient only: nothing fires either way.
    unsigned = ddi_service.check_basket(
        root,
        ingredient_ids=["ing_a"],
        attestation={"attested": False, "reason": "no_covering_attestation"},
    )
    assert unsigned["status"] == "dataset_unattested"
    assert unsigned["message_ar"]
    assert unsigned["dataset_attested"] is False

    signed = ddi_service.check_basket(
        root,
        ingredient_ids=["ing_a"],
        attestation={"attested": True},
    )
    # Same basket, same files: only the sign-off state changed the answer.
    assert signed["status"] == "completed_no_approved_interactions"
    assert signed["dataset_attested"] is True


async def test_a_reversed_pair_is_rejected_by_the_pair_order_constraint(
    db_session: AsyncSession,
    owner_session: AsyncSession,
) -> None:
    """The pair order is enforced by the database, not by the insert helper.

    _insert_interaction sorts its ids so the attestation tests are not also
    testing a CHECK they do not care about. This test bypasses the helper to
    prove that the CHECK is still there underneath: a pair handed over the wrong
    way round is refused by name.
    """

    pharmacist = await _user(db_session, "pharmacist")
    _, dataset_version, attestation_id = await _signed_release(
        owner_session, db_session, pharmacist
    )
    source_id = await _insert_source(
        owner_session, dataset_version=dataset_version, attestation_id=attestation_id
    )
    first = await _insert_ingredient(
        owner_session,
        source_id=source_id,
        dataset_version=dataset_version,
        attestation_id=attestation_id,
    )
    second = await _insert_ingredient(
        owner_session,
        source_id=source_id,
        dataset_version=dataset_version,
        attestation_id=attestation_id,
    )
    lower, higher = sorted((first, second))

    with pytest.raises(DBAPIError, match="chk_ref_interaction_pair_order"):
        await _insert_interaction_raw(
            owner_session,
            source_id=source_id,
            ingredient_a=higher,
            ingredient_b=lower,
            dataset_version=dataset_version,
            attestation_id=attestation_id,
        )
    await db_session.rollback()
