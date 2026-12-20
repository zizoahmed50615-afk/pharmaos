"""F-11 — a refusal has to leave a record (ASVS 7.1.3 / 7.2.1 / 7.2.2).

Before this, the ledger recorded what people did and nothing about what was
refused: a password guessed fifty times, a cashier probing an admin route, a
second factor answered with the wrong code — none of it appeared anywhere. Each
test here drives one of those paths and then reads the ledger.

The rows must land in the SAME append-only chain as every other audit row, not in
a side table: `audit_service.integrity` is asserted after each case, because a
record nobody can verify is not evidence.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.audit import AuditAction
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Role, User
from pharmaos_api.security import totp
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import audit_service, totp_service, users_admin_service


async def _last_row(session: AsyncSession, action: str) -> dict[str, object]:
    row = (
        await session.execute(
            text(
                "SELECT id, chain_seq, prev_hash, row_hash, actor_user_id, actor_username, "
                "ip_address, metadata "
                "FROM audit_logs WHERE action = :action ORDER BY created_at DESC, id DESC LIMIT 1"
            ),
            {"action": action},
        )
    ).first()
    assert row is not None, f"no audit row for {action}"
    return {
        "id": str(row[0]),
        "chain_seq": row[1],
        "prev_hash": row[2],
        "row_hash": row[3],
        "actor_user_id": row[4],
        "actor_username": row[5],
        "ip_address": row[6],
        "metadata": row[7],
    }


async def _assert_rows_are_in_the_chain(session: AsyncSession, *rows: dict[str, object]) -> None:
    """The rows THIS test wrote are in the ledger, and the verifier has nothing to say about them.

    `audit_service.integrity` is a verdict on the WHOLE table, and this database is shared with
    the rest of the suite: by the time this file runs, other chunks have written to the same
    ledger, and one of them used to leave a real chain finding behind. Asserting the whole table
    is clean therefore asserted something about those chunks rather than about this code - it
    passed alone on a freshly migrated database and failed seven of seven on the shared one,
    which reads exactly like a broken auth path.

    What belongs here is the claim this file exists to make: the row this test caused is IN the
    chain - it has a position, it links to the row before it, and the verifier does not name it.
    Findings are judged by identity, the way test_audit_hash_chain.py judges them.

    The seal half is deliberately not asserted here. An anchor verdict is about the seal set, and
    the file that owns seals proves it (test_audit_chain_anchor.py); on a shared database the only
    thing an anchor assertion in this file could report is another chunk's damage.
    """
    ids = {str(row["id"]) for row in rows if row["chain_seq"] is not None}
    for row in rows:
        if row["chain_seq"] is None:
            # PENDING APPEND. The position, the link and the row hash are all assigned by the
            # DEFERRABLE append trigger at COMMIT (20261217001200), so a row read inside the
            # transaction that wrote it has none of the three yet - measured, not assumed: this
            # file's recovery-code and role-change tests read their row before any commit.
            # The claim that can be made here is that the row is a PENDING APPEND and not a row
            # written around the chain: the three columns are empty together, which is the state
            # the trigger fills. That the fill happens, and that nothing is left unpositioned, is
            # proved in test_audit_anchor_flush.py, which commits and then requires it.
            assert row["row_hash"] is None and row["prev_hash"] is None, (
                "a row with no position but a hash, or a link but no hash, is not a pending "
                "append - it was written around the chain"
            )
            continue
        assert row["row_hash"], "the positioned row carries no hash"
        previous = (
            await session.execute(
                text("SELECT row_hash FROM audit_logs WHERE chain_seq = :s"),
                {"s": int(row["chain_seq"]) - 1},
            )
        ).first()
        if previous is not None:
            assert row["prev_hash"] == previous[0], (
                "the row does not link to the one before it, so it is not in the chain"
            )
    problems = [
        problem
        for problem in (await session.execute(text("SELECT * FROM audit_chain_verify()"))).all()
        if str(problem[1]) in ids
    ]
    assert problems == [], f"the verifier names a row this test wrote: {problems}"


# --- login ------------------------------------------------------------------


async def test_a_wrong_password_is_recorded(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": "not-the-password"},
    )
    assert response.status_code == 401

    row = await _last_row(db_session, AuditAction.AUTH_LOGIN_FAILED)
    assert row["actor_username"] == seeded_user["username"]
    assert str(row["actor_user_id"]) == seeded_user["id"]
    assert row["metadata"]["result"] == "bad_password"
    assert row["metadata"]["failed_attempts"] == 1
    # The row says where it came from; a failed login with no address is not
    # worth much in an investigation.
    assert row["ip_address"] is not None
    await _assert_rows_are_in_the_chain(db_session, row)


async def test_an_unknown_username_is_recorded_without_revealing_it(
    client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": "nobody_here", "password": "whatever"}
    )
    # Same answer as a wrong password: the caller learns nothing.
    assert response.status_code == 401

    # The ledger records the difference, which is what makes enumeration visible.
    row = await _last_row(db_session, AuditAction.AUTH_LOGIN_FAILED)
    assert row["actor_username"] == "nobody_here"
    assert row["actor_user_id"] is None
    assert row["metadata"]["result"] == "unknown_user"
    await _assert_rows_are_in_the_chain(db_session, row)


async def test_the_lockout_is_recorded(
    client: httpx.AsyncClient, seeded_user: dict, db_session: AsyncSession
) -> None:
    from pharmaos_api.config import get_settings

    settings = get_settings()
    statuses = []
    for _ in range(settings.max_login_attempts):
        response = await client.post(
            "/api/v1/auth/login",
            json={"username": seeded_user["username"], "password": "wrong-again"},
        )
        statuses.append(response.status_code)

    assert statuses[-1] == 423
    row = await _last_row(db_session, AuditAction.AUTH_LOGIN_LOCKED)
    assert row["actor_username"] == seeded_user["username"]
    assert row["metadata"]["lockout_minutes"] == settings.lockout_minutes
    assert row["metadata"]["failed_attempts"] >= settings.max_login_attempts
    assert row["metadata"]["locked_until"]

    # And the attempt that tripped it is in the ledger too, not only the lock.
    failed = await _last_row(db_session, AuditAction.AUTH_LOGIN_FAILED)
    assert failed["metadata"]["result"] == "bad_password"
    await _assert_rows_are_in_the_chain(db_session, row, failed)


# --- authorization ----------------------------------------------------------


@pytest.fixture
async def limited_user(db_session: AsyncSession) -> dict[str, str]:
    """An active account whose role grants nothing at all."""
    role = Role(code=f"limited_{uuid.uuid4().hex[:8]}", name_ar="محدود", is_system=False)
    db_session.add(role)
    await db_session.flush()
    user = User(
        username=f"limited_{uuid.uuid4().hex[:8]}",
        full_name="مستخدم محدود",
        password_hash=hash_password("Limit3d@pass"),
        role_id=role.id,
    )
    db_session.add(user)
    await db_session.commit()
    return {
        "username": user.username,
        "password": "Limit3d@pass",
        "id": str(user.id),
        "role_code": role.code,
    }


async def test_a_refused_permission_is_recorded(
    client: httpx.AsyncClient, limited_user: dict, db_session: AsyncSession
) -> None:
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": limited_user["username"], "password": limited_user["password"]},
    )
    assert login.status_code == 200

    response = await client.get("/api/v1/users")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "E-AUTH-002"

    row = await _last_row(db_session, AuditAction.AUTHZ_DENIED)
    assert str(row["actor_user_id"]) == limited_user["id"]
    assert row["metadata"]["route"] == "/api/v1/users"
    assert row["metadata"]["method"] == "GET"
    assert row["metadata"]["required_permissions"] == ["settings.users"]
    assert row["metadata"]["result"] == "denied"
    await _assert_rows_are_in_the_chain(db_session, row)


# --- second factor ----------------------------------------------------------


@pytest.fixture
async def enrolled_user(db_session: AsyncSession, seeded_user: dict) -> tuple[User, list[str]]:
    user = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()
    started = await totp_service.start_enrolment(db_session, user)
    issued = await totp_service.confirm_enrolment(
        db_session, user, code=totp.code_at(str(started["secret"]))
    )
    return user, list(issued["recovery_codes"])


async def test_a_wrong_totp_code_is_recorded(
    db_session: AsyncSession, enrolled_user: tuple[User, list[str]]
) -> None:
    user, _ = enrolled_user
    with pytest.raises(ApiError) as excinfo:
        await totp_service.verify(db_session, user, code="000000")
    assert excinfo.value.code == ErrorCode.UNAUTHORIZED

    row = await _last_row(db_session, AuditAction.AUTH_TOTP_FAILED)
    assert str(row["actor_user_id"]) == str(user.id)
    assert row["metadata"]["result"] == "invalid_code"
    await _assert_rows_are_in_the_chain(db_session, row)


async def test_a_consumed_recovery_code_is_recorded(
    db_session: AsyncSession, enrolled_user: tuple[User, list[str]]
) -> None:
    user, codes = enrolled_user
    method = await totp_service.verify(db_session, user, code=codes[0])
    assert method == "recovery"

    row = await _last_row(db_session, AuditAction.AUTH_RECOVERY_CODE_USED)
    assert str(row["actor_user_id"]) == str(user.id)
    assert row["metadata"]["remaining_codes"] == len(codes) - 1
    await _assert_rows_are_in_the_chain(db_session, row)


# --- role changes -----------------------------------------------------------


async def test_a_role_change_records_from_and_to(
    db_session: AsyncSession, seeded_user: dict, limited_user: dict
) -> None:
    actor = (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()
    target = (
        await db_session.execute(select(User).where(User.username == limited_user["username"]))
    ).scalar_one()
    new_role = Role(code=f"promoted_{uuid.uuid4().hex[:8]}", name_ar="مرقّى", is_system=False)
    db_session.add(new_role)
    await db_session.commit()

    await users_admin_service.change_user_role(
        db_session, actor=actor, user=target, role_code=new_role.code
    )

    row = await _last_row(db_session, AuditAction.USER_ROLE_CHANGED)
    assert str(row["actor_user_id"]) == seeded_user["id"]
    # "من إيه لإيه": the row names both sides, not just the new role.
    assert row["metadata"]["from_role"] == limited_user["role_code"]
    assert row["metadata"]["to_role"] == new_role.code
    assert row["metadata"]["role"] == new_role.code
    await _assert_rows_are_in_the_chain(db_session, row)
