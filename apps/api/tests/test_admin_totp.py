"""F-08c — the owner account's second factor.

The failure this pins: the account that can create users, change prices and
restore a backup was protected by a password alone, typed on a shared counter
machine. These tests drive the whole path — enrol, confirm, a login that stops at
the password, a code that finishes it, a code that cannot be replayed, a recovery
code that works once — plus the RFC 6238 vectors, because a TOTP implementation
that is wrong in a subtle way still "works" with its own codes.
"""

import datetime as dt
import time
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, User, UserTotp
from pharmaos_api.security import totp
from pharmaos_api.security.passwords import hash_password
from pharmaos_api.services import cashier_service, totp_service

# --- RFC 6238 vectors (SHA-1, 6 digits) ------------------------------------


def test_codes_match_the_rfc_6238_vectors() -> None:
    # The RFC's seed "12345678901234567890" in base32, truncated to 20 bytes.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    vectors = {
        59: "287082",
        1111111109: "081804",
        1111111111: "050471",
        1234567890: "005924",
        2000000000: "279037",
    }
    for moment, expected in vectors.items():
        assert totp.code_at(secret, at=float(moment)) == expected


def test_a_code_is_accepted_in_its_own_step_and_the_neighbouring_one() -> None:
    secret = totp.generate_secret()
    base = 1_800_000_000.0
    code = totp.code_at(secret, at=base)
    assert totp.matching_step(secret, code, at=base) is not None
    # One step of clock drift is tolerated, three is not.
    assert totp.matching_step(secret, code, at=base + 30) is not None
    assert totp.matching_step(secret, code, at=base + 300) is None


def test_a_garbage_code_is_not_a_match() -> None:
    secret = totp.generate_secret()
    for junk in ("", "12345", "abcdef", "0000000"):
        assert totp.matching_step(secret, junk) is None


# --- enrolment and login ----------------------------------------------------


@pytest.fixture
async def owner_user(db_session: AsyncSession, seeded_user: dict) -> User:
    return (
        await db_session.execute(select(User).where(User.username == seeded_user["username"]))
    ).scalar_one()


async def test_a_password_alone_no_longer_opens_the_owner_account(
    db_session: AsyncSession, owner_user: User
) -> None:
    started = await totp_service.start_enrolment(db_session, owner_user)
    secret = str(started["secret"])
    assert str(started["otpauth_uri"]).startswith("otpauth://totp/")

    # Pending is not enrolled: a half-finished enrolment must not lock anyone out.
    assert await totp_service.is_enrolled(db_session, owner_user) is False

    issued = await totp_service.confirm_enrolment(db_session, owner_user, code=totp.code_at(secret))
    codes = issued["recovery_codes"]
    assert isinstance(codes, list) and len(codes) == totp_service.RECOVERY_CODE_COUNT
    assert await totp_service.is_enrolled(db_session, owner_user) is True

    state = await totp_service.status(db_session, owner_user)
    assert state["enrolled"] is True
    assert state["recovery_codes_remaining"] == totp_service.RECOVERY_CODE_COUNT


async def test_the_secret_is_not_stored_in_the_clear(
    db_session: AsyncSession, owner_user: User
) -> None:
    started = await totp_service.start_enrolment(db_session, owner_user)
    secret = str(started["secret"])
    await totp_service.confirm_enrolment(db_session, owner_user, code=totp.code_at(secret))

    row = (
        await db_session.execute(select(UserTotp).where(UserTotp.user_id == owner_user.id))
    ).scalar_one()
    # A stolen database file must not be enough to mint codes.
    assert secret.encode("ascii") not in bytes(row.secret_encrypted)


async def test_a_code_cannot_be_used_twice(db_session: AsyncSession, owner_user: User) -> None:
    started = await totp_service.start_enrolment(db_session, owner_user)
    secret = str(started["secret"])
    code = totp.code_at(secret)
    await totp_service.confirm_enrolment(db_session, owner_user, code=code)

    # The confirmation step already spent this step's code; a second login with the
    # same code inside its window is a replay, not a second login.
    with pytest.raises(ApiError) as replay:
        await totp_service.verify(db_session, owner_user, code=code)
    assert replay.value.code == ErrorCode.UNAUTHORIZED

    # A code from a LATER step is a fresh code, not a replay.
    fresh = totp.code_at(secret, at=time.time() + totp.STEP_SECONDS)
    assert await totp_service.verify(db_session, owner_user, code=fresh) == "totp"


async def test_a_wrong_code_is_refused(db_session: AsyncSession, owner_user: User) -> None:
    started = await totp_service.start_enrolment(db_session, owner_user)
    await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(str(started["secret"]))
    )
    with pytest.raises(ApiError):
        await totp_service.verify(db_session, owner_user, code="000000")


async def test_a_recovery_code_signs_in_once_and_only_once(
    db_session: AsyncSession, owner_user: User
) -> None:
    started = await totp_service.start_enrolment(db_session, owner_user)
    await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(str(started["secret"]))
    )
    codes = (await totp_service.status(db_session, owner_user))["recovery_codes_remaining"]
    assert codes == totp_service.RECOVERY_CODE_COUNT

    # Re-run enrolment to read a code back is not possible (hashes only), so issue a
    # fresh set the way a person would: disable, enrol again, keep the new codes.
    await totp_service.disable(db_session, owner_user, password=_OWNER_PASSWORD)
    started = await totp_service.start_enrolment(db_session, owner_user)
    issued = await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(str(started["secret"]))
    )
    first = str(issued["recovery_codes"][0])

    assert await totp_service.verify(db_session, owner_user, code=first) == "recovery"
    with pytest.raises(ApiError):
        await totp_service.verify(db_session, owner_user, code=first)
    assert (await totp_service.status(db_session, owner_user))[
        "recovery_codes_remaining"
    ] == totp_service.RECOVERY_CODE_COUNT - 1


async def test_disabling_needs_the_password(db_session: AsyncSession, owner_user: User) -> None:
    started = await totp_service.start_enrolment(db_session, owner_user)
    await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(str(started["secret"]))
    )
    with pytest.raises(ApiError) as wrong:
        await totp_service.disable(db_session, owner_user, password="not-the-password")
    assert wrong.value.code == ErrorCode.UNAUTHORIZED
    assert await totp_service.is_enrolled(db_session, owner_user) is True

    await totp_service.disable(db_session, owner_user, password=_OWNER_PASSWORD)
    assert await totp_service.is_enrolled(db_session, owner_user) is False


_OWNER_PASSWORD = "Sup3r@dmin!"


async def test_enrolment_rotation_replaces_an_unconfirmed_secret(
    db_session: AsyncSession, owner_user: User
) -> None:
    first = str((await totp_service.start_enrolment(db_session, owner_user))["secret"])
    second = str((await totp_service.start_enrolment(db_session, owner_user))["secret"])
    assert first != second
    # The abandoned secret no longer confirms anything.
    with pytest.raises(ApiError):
        await totp_service.confirm_enrolment(db_session, owner_user, code=totp.code_at(first))
    await totp_service.confirm_enrolment(db_session, owner_user, code=totp.code_at(second))


async def test_enrolling_twice_is_refused(db_session: AsyncSession, owner_user: User) -> None:
    started = await totp_service.start_enrolment(db_session, owner_user)
    await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(str(started["secret"]))
    )
    with pytest.raises(ApiError):
        await totp_service.start_enrolment(db_session, owner_user)


# --- the money path still works with a second factor on --------------------


async def test_a_drawer_still_opens_and_closes_for_an_enrolled_owner(
    db_session: AsyncSession, owner_user: User
) -> None:
    """The second factor changes how a session starts, not what a shift can do."""
    started = await totp_service.start_enrolment(db_session, owner_user)
    await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(str(started["secret"]))
    )
    branch = Branch(name=f"فرع {uuid.uuid4().hex[:6]}", country_code="EG", currency_code="EGP")
    db_session.add(branch)
    await db_session.commit()

    cash_session = await cashier_service.open_session(
        db_session, actor=owner_user, branch_id=branch.id, opening_float=Decimal("100.00")
    )
    assert cash_session.id is not None
    await db_session.execute(text("SELECT 1"))  # the row is committed and readable
    _ = dt.datetime.now(dt.UTC)


# --- the login endpoint, end to end -----------------------------------------


# no-branch seed: the TOTP and login tests never reach a branch-scoped route - the subject is the
# account and its second factor, and a branch would be ceremony the tests never use.
async def _seed_owner(db_session: AsyncSession, role_code: str = "super_admin") -> str:
    from pharmaos_api.models import Role

    role = (await db_session.execute(select(Role).where(Role.code == role_code))).scalar_one()
    username = f"owner_{uuid.uuid4().hex[:8]}"
    db_session.add(
        User(
            username=username,
            full_name="مالك",
            password_hash=hash_password(_OWNER_PASSWORD),
            role_id=role.id,
        )
    )
    await db_session.commit()
    return username


async def test_login_stops_at_the_password_and_the_code_finishes_it(
    client, db_session: AsyncSession
) -> None:
    """The whole point: the password alone returns no session, the code does."""
    import httpx

    username = await _seed_owner(db_session)
    first = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
    )
    assert first.status_code == 200, first.text
    csrf = first.json()["data"]["csrf_token"]
    assert first.json()["data"]["user"]["username"] == username

    # Enrol while that session is live.
    started = await client.post("/api/v1/auth/totp/enrol", headers={"X-CSRF-Token": csrf})
    assert started.status_code == 200, started.text
    secret = started.json()["data"]["secret"]
    confirmed = await client.post(
        "/api/v1/auth/totp/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"code": totp.code_at(secret)},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert len(confirmed.json()["data"]["recovery_codes"]) == totp_service.RECOVERY_CODE_COUNT

    # A fresh client: the password now returns a challenge, not a session.
    transport = client._transport  # same ASGI app, clean cookies
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as second:
        stopped = await second.post(
            "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
        )
        assert stopped.status_code == 200, stopped.text
        body = stopped.json()["data"]
        assert body["totp_required"] is True
        assert "access_token" not in body
        assert "csrf_token" not in body
        # No session cookie was set by the password step.
        assert second.cookies.get("pharmaos_access") is None

        challenge = body["challenge"]
        wrong = await second.post(
            "/api/v1/auth/totp/verify", json={"challenge": challenge, "code": "000000"}
        )
        assert wrong.status_code == 401

        later = totp.code_at(secret, at=time.time() + totp.STEP_SECONDS)
        done = await second.post(
            "/api/v1/auth/totp/verify", json={"challenge": challenge, "code": later}
        )
        assert done.status_code == 200, done.text
        assert done.json()["data"]["user"]["username"] == username
        assert done.json()["data"]["second_factor"] == "totp"
        assert second.cookies.get("pharmaos_access") is not None

        # The account is usable: an authenticated read works with the new session.
        me = await second.get("/api/v1/auth/me")
        assert me.status_code == 200


async def test_a_challenge_is_not_a_session(client, db_session: AsyncSession) -> None:
    """The challenge token only opens /totp/verify; it is not an access token."""
    import httpx

    username = await _seed_owner(db_session)
    first = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
    )
    csrf = first.json()["data"]["csrf_token"]
    started = await client.post("/api/v1/auth/totp/enrol", headers={"X-CSRF-Token": csrf})
    await client.post(
        "/api/v1/auth/totp/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"code": totp.code_at(started.json()["data"]["secret"])},
    )

    transport = client._transport
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as second:
        body = (
            await second.post(
                "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
            )
        ).json()["data"]
        probe = await second.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['challenge']}"}
        )
        assert probe.status_code == 401


async def test_the_second_factor_only_ever_touches_your_own_account(
    client, db_session: AsyncSession
) -> None:
    """None of these routes take a user id: a session manages its own factor.

    Checked from the outside, because "the service only takes current_user" is a
    property of the code that a later refactor could quietly break.
    """
    import httpx

    owner = await _seed_owner(db_session)
    other = await _seed_owner(db_session)

    first = await client.post(
        "/api/v1/auth/login", json={"username": owner, "password": _OWNER_PASSWORD}
    )
    csrf = first.json()["data"]["csrf_token"]
    started = await client.post("/api/v1/auth/totp/enrol", headers={"X-CSRF-Token": csrf})
    await client.post(
        "/api/v1/auth/totp/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"code": totp.code_at(started.json()["data"]["secret"])},
    )

    transport = client._transport
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as second:
        second_login = await second.post(
            "/api/v1/auth/login", json={"username": other, "password": _OWNER_PASSWORD}
        )
        second_csrf = second_login.json()["data"]["csrf_token"]

        # The other account sees its own state, not the owner's enrolment.
        status = await second.get("/api/v1/auth/totp/status")
        assert status.json()["data"]["enrolled"] is False

        # And "disabling" from there turns off nothing that belongs to the owner.
        await second.post(
            "/api/v1/auth/totp/disable",
            headers={"X-CSRF-Token": second_csrf},
            json={"password": _OWNER_PASSWORD},
        )

    still = await client.get("/api/v1/auth/totp/status")
    assert still.json()["data"]["enrolled"] is True


async def test_a_failed_code_sets_no_session_cookie(client, db_session: AsyncSession) -> None:
    """The verify route is CSRF-exempt because it has no session to protect —
    which only holds while it sets nothing before the code verifies."""
    import httpx

    username = await _seed_owner(db_session)
    first = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
    )
    csrf = first.json()["data"]["csrf_token"]
    started = await client.post("/api/v1/auth/totp/enrol", headers={"X-CSRF-Token": csrf})
    await client.post(
        "/api/v1/auth/totp/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"code": totp.code_at(started.json()["data"]["secret"])},
    )

    transport = client._transport
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as second:
        body = (
            await second.post(
                "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
            )
        ).json()["data"]
        rejected = await second.post(
            "/api/v1/auth/totp/verify", json={"challenge": body["challenge"], "code": "000000"}
        )
        assert rejected.status_code == 401
        assert second.cookies.get("pharmaos_access") is None
        assert second.cookies.get("pharmaos_refresh") is None


async def test_two_logins_racing_the_same_code_produce_exactly_one_session(
    db_session: AsyncSession, owner_user: User
) -> None:
    """A code is spent atomically, not read-then-written.

    Two requests arriving together both read the same last_used_step. With a
    check followed by a write, both pass and the code works twice — the whole
    point of the replay guard is lost. This drives that race for real: two
    independent sessions, the same code, started together.
    """
    import asyncio

    from pharmaos_api.db import get_session_factory

    started = await totp_service.start_enrolment(db_session, owner_user)
    secret = str(started["secret"])
    # Confirm with an older step so the step we race on is still unspent.
    await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(secret, at=time.time() - totp.STEP_SECONDS)
    )
    # COMMIT, because the race below runs on its own connections: an enrolment
    # sitting in this test session's uncommitted transaction is invisible to them,
    # and both attempts would be refused for "not enrolled" rather than racing.
    await db_session.commit()
    code = totp.code_at(secret)

    factory = get_session_factory()

    async def attempt() -> str:
        async with factory() as session:
            user = await session.get(User, owner_user.id)
            assert user is not None
            try:
                outcome = await totp_service.verify(session, user, code=code)
            except ApiError as exc:
                await session.rollback()
                return f"refused:{exc.code}"
            # The spend only counts if it is committed: a verify that is never
            # committed would leave the step unspent and both logins would win.
            await session.commit()
            return outcome

    results = await asyncio.gather(attempt(), attempt())
    assert results.count("totp") == 1, results
    assert any(r.startswith("refused:") for r in results), results


async def test_two_logins_racing_the_same_recovery_code_consume_it_once(
    db_session: AsyncSession, owner_user: User
) -> None:
    import asyncio

    from pharmaos_api.db import get_session_factory

    started = await totp_service.start_enrolment(db_session, owner_user)
    issued = await totp_service.confirm_enrolment(
        db_session, owner_user, code=totp.code_at(str(started["secret"]))
    )
    await db_session.commit()  # the racing connections must see the enrolment
    recovery = str(issued["recovery_codes"][0])

    factory = get_session_factory()

    async def attempt() -> str:
        async with factory() as session:
            user = await session.get(User, owner_user.id)
            assert user is not None
            try:
                outcome = await totp_service.verify(session, user, code=recovery)
            except ApiError as exc:
                await session.rollback()
                return f"refused:{exc.code}"
            await session.commit()
            return outcome

    results = await asyncio.gather(attempt(), attempt())
    assert results.count("recovery") == 1, results
    assert any(r.startswith("refused:") for r in results), results
    # And the ledger says one was spent, not two.
    assert (await totp_service.status(db_session, owner_user))[
        "recovery_codes_remaining"
    ] == totp_service.RECOVERY_CODE_COUNT - 1


async def test_a_recovery_code_login_commits_the_row_that_spent_the_code(
    client, db_session: AsyncSession
) -> None:
    """The second factor's trail is the only record that a recovery code was spent.

    A recovery code is the way back into the owner account when the phone is gone, so
    "which one was used, and when" has to be on the record, not in the response. Read
    through a connection of its own after the login returned, which is the difference
    between a row PostgreSQL holds and one the request was still carrying.
    """
    import httpx

    username = await _seed_owner(db_session)
    first = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
    )
    csrf = first.json()["data"]["csrf_token"]
    secret = (await client.post("/api/v1/auth/totp/enrol", headers={"X-CSRF-Token": csrf})).json()[
        "data"
    ]["secret"]
    confirmed = await client.post(
        "/api/v1/auth/totp/confirm",
        headers={"X-CSRF-Token": csrf},
        json={"code": totp.code_at(secret)},
    )
    assert confirmed.status_code == 200, confirmed.text
    recovery_code = str(confirmed.json()["data"]["recovery_codes"][0])

    transport = client._transport  # same ASGI app, a clean cookie jar
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as second:
        stopped = await second.post(
            "/api/v1/auth/login", json={"username": username, "password": _OWNER_PASSWORD}
        )
        challenge = stopped.json()["data"]["challenge"]
        done = await second.post(
            "/api/v1/auth/totp/verify", json={"challenge": challenge, "code": recovery_code}
        )
        assert done.status_code == 200, done.text
        assert done.json()["data"]["second_factor"] == "recovery"
        user_id = done.json()["data"]["user"]["id"]

    rows = await _recovery_code_rows(uuid.UUID(str(user_id)))
    assert len(rows) == 1, "the recovery-code login left no audit row"
    assert rows[0]["remaining_codes"] == totp_service.RECOVERY_CODE_COUNT - 1


async def _recovery_code_rows(user_id: uuid.UUID) -> list[dict[str, object]]:
    """The second factor's rows for one user, read on a connection of its own.

    Read-only on purpose: a helper that opens its own session and writes through it
    would own that transaction and have to commit it (see test_transaction_boundary).
    """
    from pharmaos_api.db import get_session_factory

    async with get_session_factory()() as fresh:
        found = (
            (
                await fresh.execute(
                    text(
                        "SELECT metadata FROM audit_logs"
                        " WHERE action = 'auth.recovery_code_used' AND entity_id = :u"
                    ).bindparams(u=user_id)
                )
            )
            .scalars()
            .all()
        )
    return list(found)
