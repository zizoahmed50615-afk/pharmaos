"""The audit trail's read routes, through HTTP: session, permission, filters, envelope.

Why a route test and not a service test: the service can be perfect and the route can
answer 500, or answer without the permission, or hand back an envelope the screen cannot
read. This product has paid for that twice (round 2 registered five routes and all five
answered 500). So this file logs in, calls the URLs the screen calls, and reads the body.

What it also pins, because it is the screen's whole point:

* money arrives WITH its unit — a row whose metadata names an amount but no currency
  returns `amount: null`, not a bare figure, and the row's branch currency fills in only
  when the row has a branch;
* the subject arrives in a person's words (`entity_reference` from the writer's
  `invoice_number`), not only as a UUID;
* the window is half-open on local days and refuses an inverted or year-long range.
"""

import datetime as dt
import json
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session_factory
from pharmaos_api.timeutil import pharmacy_today

LOG_URL = "/api/v1/audit/log"
ACTORS_URL = "/api/v1/audit/actors"
INTEGRITY_URL = "/api/v1/audit/integrity"


async def _login(client: httpx.AsyncClient, user: dict) -> str:
    r = await client.post(
        "/api/v1/auth/login", json={"username": user["username"], "password": user["password"]}
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


@pytest.fixture
async def branch_id() -> uuid.UUID:
    factory = get_session_factory()
    async with factory() as s:
        found = (
            await s.execute(text("select id from branches order by created_at limit 1"))
        ).first()
    if found is not None:
        return found[0]
    factory = get_session_factory()
    async with factory() as s, s.begin():
        new_id = uuid.uuid4()
        await s.execute(
            text(
                "insert into branches (id, name, country_code, currency_code) "
                "values (:i, :n, 'EG', 'EGP')"
            ),
            {"i": new_id, "n": f"فرع تدقيق {uuid.uuid4().hex[:6]}"},
        )
    return new_id


@pytest.fixture
async def written_rows(branch_id: uuid.UUID) -> dict[str, str]:
    """Three rows a real writer produces, with the metadata keys real writers use."""
    today = pharmacy_today()
    stamp = dt.datetime.combine(today, dt.time(12, 0), tzinfo=dt.UTC)
    marker = uuid.uuid4().hex[:8]
    invoice_number = f"INV-TEST-{marker}"
    factory = get_session_factory()
    async with factory() as s, s.begin():
        await s.execute(
            text(
                "insert into audit_logs "
                "(action, actor_username, branch_id, entity_type, entity_id, metadata, created_at) values "  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
                "('invoice.discount_applied', :who, :b, 'invoice', :e1, "
                " CAST(:m1 AS jsonb), :t), "
                "('stock.adjusted', :who, :b, 'batch', :e2, CAST(:m2 AS jsonb), :t), "
                "('license.tamper_cleared', :who, NULL, 'license_state', :e3, "
                " CAST(:m3 AS jsonb), :t)"
            ),
            {
                "who": f"auditor_{marker}",
                "b": branch_id,
                "e1": uuid.uuid4(),
                "e2": uuid.uuid4(),
                "e3": uuid.uuid4(),
                "m1": (
                    f'{{"invoice_number": "{invoice_number}", "discount_amount": "37.50", '
                    '"currency_code": "EGP", "reason": "خصم مدير معتمد"}'
                ),
                # money with no currency on a BRANCH row: the branch's own currency
                # is the unit, and it is the currency the branch's money uses
                "m2": '{"batch_code": "B-TEST-1", "quantity": "-2.000", "amount": "99.00"}',
                # money with no currency and NO branch: nothing can name the unit
                "m3": ('{"reason": "ساعة الجهاز اترجعت", "scope": "clock", "amount": "50.00"}'),
                "t": stamp,
            },
        )
    return {
        "actor": f"auditor_{marker}",
        "invoice_number": invoice_number,
        "date_from": today.isoformat(),
        "date_to": today.isoformat(),
    }


async def test_the_trail_reads_back_what_the_writers_wrote(
    client: httpx.AsyncClient, seeded_user: dict, written_rows: dict[str, str]
) -> None:
    await _login(client, seeded_user)
    r = await client.get(
        LOG_URL,
        params={
            "date_from": written_rows["date_from"],
            "date_to": written_rows["date_to"],
            "actor": written_rows["actor"],
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success"] is True
    data = body["data"]
    assert data["total"] == 3
    assert len(data["rows"]) == 3
    # newest first by chain position, and every row carries its position
    seqs = [row["chain_seq"] for row in data["rows"]]
    assert seqs == sorted(seqs, reverse=True)
    assert all(seq is not None for seq in seqs)

    by_action = {row["action"]: row for row in data["rows"]}
    discount = by_action["invoice.discount_applied"]
    # money with its unit, and the subject in a person's words
    assert discount["amount"] == "37.50"
    assert discount["currency_code"] == "EGP"
    assert discount["entity_reference"] == written_rows["invoice_number"]
    assert discount["metadata"]["reason"] == "خصم مدير معتمد"
    assert discount["family"] == "sales"

    # money with no currency of its own takes its BRANCH's currency: the unit is
    # known, so the figure is safe to print
    stock = by_action["stock.adjusted"]
    assert stock["amount"] == "99.00"
    assert stock["currency_code"] == "EGP"
    assert stock["entity_reference"] == "B-TEST-1"

    # a row with no branch has no branch currency to borrow either
    # money with no currency AND no branch has no unit anywhere: it is not returned
    # as a figure at all, and it stays in metadata labelled by its key
    licence = by_action["license.tamper_cleared"]
    assert licence["amount"] is None
    assert licence["currency_code"] is None
    assert licence["metadata"]["amount"] == "50.00"
    assert licence["branch_name"] is None
    assert licence["family"] == "settings"
    assert licence["metadata"]["reason"] == "ساعة الجهاز اترجعت"


async def test_the_window_refuses_an_inverted_or_year_long_range(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    await _login(client, seeded_user)
    today = pharmacy_today()
    inverted = await client.get(
        LOG_URL,
        params={
            "date_from": today.isoformat(),
            "date_to": (today - dt.timedelta(days=1)).isoformat(),
        },
    )
    assert inverted.status_code == 422, inverted.text
    year_long = await client.get(
        LOG_URL,
        params={
            "date_from": (today - dt.timedelta(days=400)).isoformat(),
            "date_to": today.isoformat(),
        },
    )
    assert year_long.status_code == 422, year_long.text
    unknown_family = await client.get(
        LOG_URL,
        params={
            "date_from": today.isoformat(),
            "date_to": today.isoformat(),
            "family": "not_a_family",
        },
    )
    assert unknown_family.status_code == 422, unknown_family.text


async def test_the_trail_needs_a_session_and_the_audit_permission(
    client: httpx.AsyncClient, seeded_user: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    today = pharmacy_today().isoformat()
    params = {"date_from": today, "date_to": today}
    anonymous = await client.get(LOG_URL, params=params)
    assert anonymous.status_code in (401, 403), anonymous.text

    # The permission is the route's own gate, not a role name: deny it and the answer
    # is 403 even for the account that holds every other permission.
    #
    # THE SEAM MOVED, AND THIS PATCH FOLLOWS IT. It used to replace `deps.user_has_permission`,
    # which the guard called once per request. Since 6511c425 the guard resolves the codes through
    # `deps.request_permission_codes`, so patching the old name installed a denial nothing
    # consulted: the route answered 200 with the trail and this test went red for a reason that had
    # nothing to do with permissions. A patch that nothing calls is indistinguishable from a patch
    # that works, so the replacement RECORDS that it was called and the test asserts that before the
    # status code.
    from pharmaos_api import deps

    calls: list[object] = []

    async def deny(*args: object, **_kwargs: object) -> frozenset[str]:
        calls.append(args)
        return frozenset()

    await _login(client, seeded_user)
    monkeypatch.setattr(deps, "request_permission_codes", deny)
    refused = await client.get(LOG_URL, params=params)
    assert calls, (
        "the denial was never consulted: the guard no longer resolves permissions through "
        "deps.request_permission_codes, so this test is patching a seam that is not on the path"
    )
    assert refused.status_code == 403, refused.text
    refused_actors = await client.get(ACTORS_URL, params=params)
    assert refused_actors.status_code == 403, refused_actors.text
    refused_integrity = await client.get(INTEGRITY_URL)
    assert refused_integrity.status_code == 403, refused_integrity.text


async def test_the_actors_list_names_who_appears_in_the_window(
    client: httpx.AsyncClient, seeded_user: dict, written_rows: dict[str, str]
) -> None:
    await _login(client, seeded_user)
    r = await client.get(
        ACTORS_URL,
        params={"date_from": written_rows["date_from"], "date_to": written_rows["date_to"]},
    )
    assert r.status_code == 200, r.text
    usernames = [row["username"] for row in r.json()["data"]]
    assert written_rows["actor"] in usernames


async def test_the_integrity_route_answers_with_a_verdict(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    await _login(client, seeded_user)
    r = await client.get(INTEGRITY_URL)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert set(data) >= {"chain", "anchors", "anchor_log", "gap", "intact"}
    assert isinstance(data["intact"], bool)
    assert {"sealed_seq", "head_seq", "rows_unsealed", "seal_age_minutes"} <= set(data["gap"])


async def test_a_search_finds_a_row_by_its_invoice_number(
    client: httpx.AsyncClient, seeded_user: dict, written_rows: dict[str, str]
) -> None:
    await _login(client, seeded_user)
    r = await client.get(
        LOG_URL,
        params={
            "date_from": written_rows["date_from"],
            "date_to": written_rows["date_to"],
            "q": written_rows["invoice_number"],
        },
    )
    assert r.status_code == 200, r.text
    rows = r.json()["data"]["rows"]
    assert [row["action"] for row in rows] == ["invoice.discount_applied"]


# ---------------------------------------------------------------------------
# The branch manager's scope (owner's decision, 19 Dec 2026).
#
# A manager reads their own branch's trail, read-only. The refusal is the part that
# matters: a filter a caller can remove is a suggestion, so the scope is applied in
# the query's own WHERE clause and a manager asking for another branch is refused
# rather than quietly narrowed.
# ---------------------------------------------------------------------------


async def _branch(name: str) -> uuid.UUID:
    factory = get_session_factory()
    new_id = uuid.uuid4()
    async with factory() as s, s.begin():
        await s.execute(
            text(
                "insert into branches (id, name, country_code, currency_code) "
                "values (:i, :n, 'EG', 'EGP')"
            ),
            {"i": new_id, "n": name},
        )
    return new_id


@pytest.fixture
async def manager_user() -> dict[str, str]:
    """A branch_manager who belongs to ONE branch, with a password to sign in with.

    Written as raw SQL rather than through the ORM because the QA conftest already
    grants every new user a membership of the scratch branch: the ORM insert collided
    with that shim's row on `uq_user_branches`, which is the shim doing its job. The
    membership this test needs is the one it writes, so the write is idempotent.
    """
    from pharmaos_api.security.passwords import hash_password

    own = await _branch(f"فرع المدير {uuid.uuid4().hex[:6]}")
    other = await _branch(f"فرع تاني {uuid.uuid4().hex[:6]}")
    username = f"mgr_{uuid.uuid4().hex[:8]}"
    password = "Sup3r@dmin!"
    factory = get_session_factory()
    async with factory() as s, s.begin():
        role_id = (
            await s.execute(text("select id from roles where code = 'branch_manager'"))
        ).scalar_one()
        user_id = (
            await s.execute(
                text(
                    "insert into users (username, full_name, password_hash, role_id) "
                    "values (:u, :f, :p, :r) returning id"
                ),
                {
                    "u": username,
                    "f": "مدير الفرع",
                    "p": hash_password(password),
                    "r": role_id,
                },
            )
        ).scalar_one()
        await s.execute(
            text(
                "insert into user_branches (user_id, branch_id) values (:u, :b) "
                "on conflict do nothing"
            ),
            {"u": user_id, "b": own},
        )
        # The QA shim's trigger grants every new user EVERY branch. That is the shim
        # doing its job for the rest of the suite, and it is exactly the state this
        # test must not measure: a manager who belongs to everything has no scope to
        # prove. Keep the one membership this test writes.
        await s.execute(
            text("delete from user_branches where user_id = :u and branch_id <> :b"),
            {"u": user_id, "b": own},
        )
    return {
        "username": username,
        "password": password,
        "own": str(own),
        "other": str(other),
        "marker": uuid.uuid4().hex[:8],
    }


@pytest.fixture
async def two_branch_rows(manager_user: dict[str, str]) -> dict[str, str]:
    today = pharmacy_today()
    stamp = dt.datetime.combine(today, dt.time(13, 0), tzinfo=dt.UTC)
    marker = manager_user["marker"]
    factory = get_session_factory()
    async with factory() as s, s.begin():
        await s.execute(
            text(
                "insert into audit_logs "
                "(action, actor_username, branch_id, entity_type, metadata, created_at) values "
                "('stock.adjusted', :own_actor, :own, 'batch', '{}'::jsonb, :t), "
                "('stock.adjusted', :other_actor, :other, 'batch', '{}'::jsonb, :t)"
            ),
            {
                "own_actor": f"own_{marker}",
                "other_actor": f"other_{marker}",
                "own": uuid.UUID(manager_user["own"]),
                "other": uuid.UUID(manager_user["other"]),
                "t": stamp,
            },
        )
    return {"own_actor": f"own_{marker}", "other_actor": f"other_{marker}"}


async def test_a_branch_manager_reads_their_own_branch_and_is_refused_another(
    client: httpx.AsyncClient,
    manager_user: dict[str, str],
    two_branch_rows: dict[str, str],
    strict_branches: None,
) -> None:
    today = pharmacy_today().isoformat()
    await _login(client, manager_user)

    # Asking for nothing gets their own branch, not every branch.
    unscoped = await client.get(LOG_URL, params={"date_from": today, "date_to": today})
    assert unscoped.status_code == 200, unscoped.text
    actors = {row["actor_username"] for row in unscoped.json()["data"]["rows"]}
    assert two_branch_rows["own_actor"] in actors
    assert two_branch_rows["other_actor"] not in actors

    # Asking for their own branch explicitly works.
    own = await client.get(
        LOG_URL,
        params={"date_from": today, "date_to": today, "branch_id": manager_user["own"]},
    )
    assert own.status_code == 200, own.text

    # Asking for another branch is REFUSED, not silently narrowed.
    other = await client.get(
        LOG_URL,
        params={"date_from": today, "date_to": today, "branch_id": manager_user["other"]},
    )
    assert other.status_code == 403, other.text
    assert other.json()["success"] is False


# ---------------------------------------------------------------------------
# The integrity route, against a REAL corrupted row.
#
# A verifier that has only ever been shown a canned answer has never verified
# anything, and a screen whose whole value is "you can trust this trail" cannot rest
# on a fixture. So this test breaks the chain the way a tamper breaks it - a row's
# metadata edited with the hashes left alone - and asks the route what it found.
# ---------------------------------------------------------------------------


async def test_the_integrity_route_finds_a_row_whose_hash_no_longer_matches(
    client: httpx.AsyncClient,
    seeded_user: dict,
    written_rows: dict[str, str],
    owner_session: AsyncSession,
) -> None:
    """The verifier catches a hand-edit: one row's metadata changed, its hashes left alone.

    THIS TEST BREAKS A REAL ROW AND PUTS IT BACK. The corruption is real rather than a
    fixture - a verifier that has only ever been shown a canned answer has verified nothing
    - but it is undone in a `finally`, because this database is shared with the rest of the
    suite. It used to be left broken, and the docstring said so; the damage then failed every
    whole-ledger claim in every file that ran after it (measured: seven of seven in
    test_auth_audit.py, which read exactly like an auth defect). A docstring that declares a
    defect is not a fix, it is a note in the wrong place.

    The precondition is about the row this test breaks, not about the database: "the chain is
    clean" is a claim no test in a shared suite can make, and asserting it here made this test
    fail on a database another chunk had already damaged.
    """
    await _login(client, seeded_user)

    # THE ROW, AND WHAT IT SAID BEFORE. Its metadata is kept so the damage can be reversed:
    # the stored hash was computed over that metadata, so putting the metadata back puts the
    # chain back - the restore is the same hand-edit in reverse, not a second corruption.
    factory = get_session_factory()
    async with factory() as s, s.begin():
        row = (
            await s.execute(
                text(
                    "select id, chain_seq, metadata from audit_logs "
                    "where actor_username = :a and action = 'invoice.discount_applied'"
                ),
                {"a": written_rows["actor"]},
            )
        ).first()
    assert row is not None
    row_id, row_seq, original = row[0], int(row[1]), row[2]

    before = await client.get(INTEGRITY_URL)
    assert before.status_code == 200, before.text
    already = [p for p in before.json()["data"]["chain"] if int(p["chain_seq"]) == row_seq]
    assert already == [], (
        f"the verifier already names chain position {row_seq} before this test has touched it "
        f"({already}). That finding is not this test's, and the assertions below would pass or "
        "fail for a reason that has nothing to do with the route: recreate the database."
    )

    # THE FORGE COMES FROM THE OWNER'S CONNECTION. Disabling a trigger and editing a ledger
    # row are exactly what the serving role must not be able to do, so a test that proves the
    # route notices the edit has to make it as the owner. `owner_session` is that connection
    # and falls back to the test URL when the suite already runs as the owner.
    try:
        # Edit one row's metadata and leave chain_seq / prev_hash / row_hash alone: the shape
        # of a hand-edit in the database, which is what the chain exists to catch.
        await owner_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
        await owner_session.commit()
        await owner_session.execute(
            text(
                'update audit_logs set metadata = metadata || \'{"total": "1.00"}\'::jsonb '
                "where id = :i"
            ),
            {"i": row_id},
        )
        await owner_session.commit()
        await owner_session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER USER"))
        await owner_session.commit()

        after = await client.get(INTEGRITY_URL)
        assert after.status_code == 200, after.text
        data = after.json()["data"]
        assert data["intact"] is False
        assert data["chain"], "the verifier reported a clean chain after a row was edited"
        assert any(int(p["chain_seq"]) == row_seq for p in data["chain"]), data["chain"]
        # The row that is reported is the row that was edited, and the hash it no longer
        # matches is the one it carries - the fact an inspector asks for.
        reported = next(p for p in data["chain"] if int(p["chain_seq"]) == row_seq)
        assert reported["id"] == str(row_id)
        assert isinstance(reported["problem"], str) and reported["problem"]
    finally:
        # THE LEDGER IS LEFT AS IT WAS FOUND, on every path out of here.
        await owner_session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER USER"))
        await owner_session.commit()
        await owner_session.execute(
            text("update audit_logs set metadata = cast(:m as jsonb) where id = :i"),
            {"m": json.dumps(original), "i": row_id},
        )
        await owner_session.commit()
        await owner_session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER USER"))
        await owner_session.commit()


async def test_one_entry_opens_by_its_chain_position(
    client: httpx.AsyncClient, seeded_user: dict, written_rows: dict[str, str]
) -> None:
    """The chain card names a broken entry by its position, so the list has to be able to
    open that one entry: a verdict that names a record and cannot hand it over is the
    screen knowing something and keeping it.

    `seq` narrows the window to a single position, and the summary travels with it so the
    tiles describe the rows on screen rather than the whole window.
    """
    await _login(client, seeded_user)
    window = {
        "date_from": written_rows["date_from"],
        "date_to": written_rows["date_to"],
        "actor": written_rows["actor"],
    }
    page = await client.get(LOG_URL, params=window)
    assert page.status_code == 200, page.text
    wanted = page.json()["data"]["rows"][1]["chain_seq"]

    one = await client.get(LOG_URL, params={**window, "seq": wanted})
    assert one.status_code == 200, one.text
    data = one.json()["data"]
    assert [row["chain_seq"] for row in data["rows"]] == [wanted]
    assert data["total"] == 1
    assert data["summary"]["entries"] == 1
    assert data["summary"]["head_seq"] == wanted

    # A position the window does not hold answers with an empty page, not with the whole
    # trail: a filter that silently falls back to everything is how a reader concludes
    # the broken entry is fine.
    missing = await client.get(LOG_URL, params={**window, "seq": 999_999_999})
    assert missing.status_code == 200, missing.text
    assert missing.json()["data"]["rows"] == []
    assert missing.json()["data"]["summary"]["head_seq"] is None

    # The bound belongs to the route, not to the screen that calls it.
    refused = await client.get(LOG_URL, params={**window, "seq": 0})
    assert refused.status_code == 422, refused.text


async def test_the_count_the_screen_prints_is_the_count_the_route_returns(
    client: httpx.AsyncClient, seeded_user: dict, written_rows: dict[str, str]
) -> None:
    """One number, or two that each say what they are.

    The screen prints a tile, a table footer and a page of rows, and on a real stack they
    disagreed: a branch filter was on by default, four of seven entries carry no branch, and
    the only number on screen was the three that survived. So the route has to make both
    numbers available and they have to mean different, stated things:

    * `total` is how many rows the route will hand back, page after page;
    * `summary.entries` is that same number;
    * `summary.window_entries` is what the list is a sample OF - it never falls below the
      filtered count, and a filter does not change it.
    """
    await _login(client, seeded_user)
    window = {
        "date_from": written_rows["date_from"],
        "date_to": written_rows["date_to"],
        "actor": written_rows["actor"],
    }

    # Page it one row at a time: the count the screen prints must be the rows it can reach.
    collected: list[dict] = []
    cursor: int | None = None
    for _ in range(10):
        params: dict[str, object] = {**window, "limit": 1}
        if cursor is not None:
            params["cursor"] = cursor
        page = await client.get(LOG_URL, params=params)
        assert page.status_code == 200, page.text
        body = page.json()["data"]
        collected.extend(body["rows"])
        cursor = body["next_cursor"]
        if cursor is None:
            break

    whole = await client.get(LOG_URL, params=window)
    assert whole.status_code == 200, whole.text
    data = whole.json()["data"]
    assert data["total"] == len(data["rows"]) == len(collected) == 3
    assert data["summary"]["entries"] == data["total"]
    # This window is narrowed by an actor, so the denominator is the whole period and is
    # strictly larger - which is exactly the pair the screen prints as "3 of N in the period".
    assert data["summary"]["window_entries"] >= data["total"]
    assert data["summary"]["window_entries"] > data["total"]

    # With no narrowing filter the two numbers are the same one, and the screen prints one.
    plain_params = {"date_from": written_rows["date_from"], "date_to": written_rows["date_to"]}
    plain = await client.get(LOG_URL, params=plain_params)
    assert plain.status_code == 200, plain.text
    plain_data = plain.json()["data"]

    # THE PAGE BOUND COMES FROM THE NUMBER THE ROUTE JUST REPORTED, not from a fixed cap.
    # It used to be `for _ in range(200)`, which is 10,000 rows at 50 a page: a ceiling
    # about the database's size, not about the route. A long-lived database outgrew it
    # (12,372 rows) and this test went red on a working product. A test that fails when
    # the database has more rows than the test anticipated fails the same way in
    # production, so the bound is derived from `total` and the assertion stays the same.
    pages = -(-int(plain_data["total"]) // 50) + 1
    plain_rows: list[dict] = []
    plain_cursor: int | None = None
    for _ in range(pages):
        params = {**plain_params, "limit": 50}
        if plain_cursor is not None:
            params["cursor"] = plain_cursor
        page = await client.get(LOG_URL, params=params)
        assert page.status_code == 200, page.text
        body = page.json()["data"]
        plain_rows.extend(body["rows"])
        plain_cursor = body["next_cursor"]
        if plain_cursor is None:
            break
    assert plain_data["summary"]["window_entries"] == plain_data["total"]
    # A ROUTE HANDS BACK A PAGE, NOT THE WINDOW. `total` is how many rows there are; `rows` is how
    # many fit in one page. This used to compare the two, which held only while the whole window
    # was shorter than the page limit - true on a freshly migrated database and false after this
    # file had run twice in the same one (measured: 78 rows, 50 returned). The count is compared
    # with what the paging loop reached instead, which is the same claim about the route and not
    # a claim about the database's size.
    assert plain_data["total"] == len(plain_rows)

    # A filter narrows the count and leaves the denominator alone.
    seq = data["rows"][0]["chain_seq"]
    narrowed = await client.get(LOG_URL, params={**window, "seq": seq})
    assert narrowed.status_code == 200, narrowed.text
    one = narrowed.json()["data"]
    assert one["total"] == 1
    assert one["summary"]["entries"] == 1
    # The filter narrows what is counted, never what it is counted against: the denominator
    # is the same number the unfiltered call reported.
    assert one["summary"]["window_entries"] == data["summary"]["window_entries"]


# --------------------------------------------------------------------------------------
# THE EXPORT IS AN EVENT. The file is built on the screen; the fact that a copy of the
# record left the building is written here, by the chain service. These three tests are
# what stands behind that: it lands, it says what was taken and by whom, it is readable in
# the trail, and the route refuses rather than exporting quietly when it cannot write.
# --------------------------------------------------------------------------------------
EXPORT_URL = "/api/v1/audit/log/export"


def _export_body(today: dt.date, **over: object) -> dict[str, object]:
    body: dict[str, object] = {
        "date_from": today.isoformat(),
        "date_to": today.isoformat(),
        "actor": "mostafa",
        "family": "security",
        "q": "INV-2026",
        "sort": "-amount",
        "rows": 12,
        "format": "csv",
    }
    body.update(over)
    return body


async def test_an_export_is_written_to_the_ledger_by_the_chain_service(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    csrf = await _login(client, seeded_user)
    today = pharmacy_today()
    r = await client.post(EXPORT_URL, json=_export_body(today), headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["recorded"] is True
    # THE POSITION IS NOT IN THE RESPONSE, and that is the chain's own design: chain_seq,
    # prev_hash and row_hash are assigned when the transaction commits, so inside the request
    # the row reads back with all three NULL. The contract says so by returning the entry's id
    # and a null position rather than a number the writer could only have invented.
    assert data["chain_seq"] is None
    entry_id = uuid.UUID(data["entry_id"])

    factory = get_session_factory()
    async with factory() as s:
        row = (
            await s.execute(
                text(
                    "select id, chain_seq, action, actor_username, entity_type, metadata "
                    "from audit_logs where id = :i"
                ),
                {"i": entry_id},
            )
        ).first()
    assert row is not None, "an id came back and no entry holds it"
    assert isinstance(row.chain_seq, int) and row.chain_seq > 0
    assert row.action == "audit.exported"
    assert row.entity_type == "audit_log"
    assert row.actor_username == seeded_user["username"]
    assert row.metadata["date_from"] == today.isoformat()
    assert row.metadata["date_to"] == today.isoformat()
    assert row.metadata["actor"] == "mostafa"
    assert row.metadata["family"] == "security"
    assert row.metadata["q"] == "INV-2026"
    assert row.metadata["sort"] == "-amount"
    assert row.metadata["rows"] == 12
    data["chain_seq"] = row.chain_seq

    # THE LOCATOR, READ AFTER THE COMMIT. The position does not exist inside the writing request,
    # so the screen asks for it here - and the answer must be the position the database holds, not
    # a second opinion. This assertion was in this lane's earlier line of work and was lost when the
    # branch was rebuilt from the tip; it is back.
    located = await client.get(f"/api/v1/audit/entry/{entry_id}")
    assert located.status_code == 200, located.text
    assert located.json()["data"]["chain_seq"] == row.chain_seq

    trail = await client.get(
        LOG_URL,
        params={
            "date_from": today.isoformat(),
            "date_to": today.isoformat(),
            "seq": data["chain_seq"],
        },
    )
    assert trail.status_code == 200, trail.text
    rows = trail.json()["data"]["rows"]
    assert [r0["chain_seq"] for r0 in rows] == [data["chain_seq"]]
    assert rows[0]["action"] == "audit.exported"


async def test_an_export_without_the_csrf_token_is_refused(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    """The route writes to the ledger, so it is a mutation and it is CSRF-guarded."""
    await _login(client, seeded_user)
    today = pharmacy_today()
    before = (
        await client.get(
            LOG_URL, params={"date_from": today.isoformat(), "date_to": today.isoformat()}
        )
    ).json()["data"]["total"]
    r = await client.post(EXPORT_URL, json=_export_body(today))
    assert r.status_code == 403, r.text
    after = (
        await client.get(
            LOG_URL, params={"date_from": today.isoformat(), "date_to": today.isoformat()}
        )
    ).json()["data"]["total"]
    assert after == before, "a refused export still wrote an entry"


async def test_when_the_chain_service_refuses_no_export_is_recorded(
    client: httpx.AsyncClient, seeded_user: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FAIL CLOSED, PROVED RATHER THAN DESCRIBED.

    The screen only builds its file after this route answers 2xx, so the route's refusal is
    what stops a copy of the ledger leaving with no trace. If the writer raises, the answer
    must not be a success with a missing position.
    """
    csrf = await _login(client, seeded_user)
    today = pharmacy_today()
    # A marker only this test uses: counting "export entries in this window" would count the
    # ones the tests above wrote and pass for the wrong reason.
    marker = f"refused-{uuid.uuid4().hex[:8]}"

    from pharmaos_api.services import audit_service as audit_service_module

    async def _refuse(*_args: object, **_kwargs: object) -> int | None:
        raise RuntimeError("the chain refused this write")

    monkeypatch.setattr(audit_service_module, "record_export", _refuse)
    # The test client raises the application's own exception rather than rendering a 500, so
    # the refusal is asserted as what it is: the request does not come back as a success.
    with pytest.raises(RuntimeError, match="the chain refused"):
        await client.post(
            EXPORT_URL,
            json=_export_body(today, q=marker),
            headers={"X-CSRF-Token": csrf},
        )

    # And nothing was written: no export entry exists for this window.
    factory = get_session_factory()
    async with factory() as s:
        wrote = (
            await s.execute(
                text(
                    "select count(*) from audit_logs where action = 'audit.exported' "
                    "and metadata->>'q' = :q"
                ),
                {"q": marker},
            )
        ).scalar_one()
    assert int(wrote) == 0, "a refused write still left an export entry behind"
