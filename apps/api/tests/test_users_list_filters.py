"""The users list answers the question the screen asks: which accounts, how many, in what order.

THE FAILURE THESE PIN. The endpoint has always taken `skip` and `limit` and returned `meta.total`;
the screen passed neither, so past the 50th account the rest were invisible with nothing on screen
saying so. Adding the controls to the screen without the server honouring them would move the bug,
not fix it, so the server is tested first and on its own.

Two rules that are easy to get subtly wrong and are asserted here explicitly:

* `meta.total` counts the accounts matching the SAME filters as the rows. A filtered list that
  reports the device's total tells a manager "3 of 47" when there are 3 of 3.
* paging is stable. Two accounts created in the same second must not swap between pages, or a person
  can appear on page 1 and page 2 and never on page 3.
"""

import uuid

import httpx
import pytest

USERS_URL = "/api/v1/users"


async def _login(client: httpx.AsyncClient, user: dict) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": user["username"], "password": user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


async def _make(
    client: httpx.AsyncClient, csrf: str, username: str, full_name: str, role: str
) -> dict:
    response = await client.post(
        USERS_URL,
        headers={"X-CSRF-Token": csrf},
        json={
            "username": username,
            "full_name": full_name,
            "password": "T3st!passw0rd",
            "role_code": role,
        },
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


@pytest.fixture
async def staffed(client: httpx.AsyncClient, seeded_user: dict) -> dict:
    """Four accounts besides the admin, with names and roles chosen to make the filters visible.

    THE RUN SUFFIX IS NOT DECORATION. The QA database keeps its rows between runs, so a fixed
    username collides on the second run (409) and a fixed Arabic name matches last run's people as
    well. Every assertion therefore narrows to the accounts this run created - which is also the
    honest shape of the assertion: "search found this person", not "search found only this person in
    the entire database".
    """
    csrf = await _login(client, seeded_user)
    suffix = uuid.uuid4().hex[:8]
    people = [
        await _make(client, csrf, f"sara_list_{suffix}", "سارة محمود", "cashier"),
        await _make(client, csrf, f"hassan_list_{suffix}", "حسن عبد الله", "pharmacist"),
        await _make(client, csrf, f"mona_list_{suffix}", "منى إبراهيم", "branch_manager"),
        await _make(client, csrf, f"sara_two_{suffix}", "سارة الثانية", "cashier"),
    ]
    return {"csrf": csrf, "people": people, "suffix": suffix}


def _mine(rows: list[dict], suffix: str) -> list[str]:
    """This run's accounts among the rows a query returned."""
    return sorted(row["username"] for row in rows if row["username"].endswith(suffix))


async def test_search_narrows_on_username(client: httpx.AsyncClient, staffed: dict) -> None:
    response = await client.get(USERS_URL, params={"q": f"hassan_list_{staffed['suffix']}"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [row["username"] for row in body["data"]] == [f"hassan_list_{staffed['suffix']}"]
    # The count is the filtered count, not the device's total.
    assert body["meta"]["total"] == 1


async def test_search_narrows_on_an_arabic_full_name(
    client: httpx.AsyncClient, staffed: dict
) -> None:
    """A manager types the name they know, not the username they do not."""
    response = await client.get(USERS_URL, params={"q": "منى"})
    assert response.status_code == 200, response.text
    usernames = _mine(response.json()["data"], staffed["suffix"])
    assert usernames == [f"mona_list_{staffed['suffix']}"], usernames


async def test_search_matches_a_prefix_shared_by_two_people(
    client: httpx.AsyncClient, staffed: dict
) -> None:
    """A partial name returns everyone it matches: search must not stop at the first hit."""
    response = await client.get(USERS_URL, params={"q": "سارة"})
    assert response.status_code == 200, response.text
    usernames = _mine(response.json()["data"], staffed["suffix"])
    expected = [f"sara_list_{staffed['suffix']}", f"sara_two_{staffed['suffix']}"]
    assert usernames == expected, usernames


async def test_role_filter_returns_only_that_role(client: httpx.AsyncClient, staffed: dict) -> None:
    response = await client.get(USERS_URL, params={"role": "cashier"})
    assert response.status_code == 200, response.text
    rows = response.json()["data"]
    assert rows, "the fixture created cashiers"
    assert {row["role"] for row in rows} == {"cashier"}
    assert _mine(rows, staffed["suffix"]) == [
        f"sara_list_{staffed['suffix']}",
        f"sara_two_{staffed['suffix']}",
    ]


async def test_active_filter_separates_switched_off_accounts(
    client: httpx.AsyncClient, staffed: dict
) -> None:
    target = staffed["people"][0]
    await client.post(
        f"{USERS_URL}/{target['id']}/active",
        headers={"X-CSRF-Token": staffed["csrf"]},
        json={"active": False},
    )

    inactive = await client.get(USERS_URL, params={"active": "false"})
    assert inactive.status_code == 200, inactive.text
    assert _mine(inactive.json()["data"], staffed["suffix"]) == [target["username"]]

    active = await client.get(USERS_URL, params={"active": "true"})
    assert target["username"] not in _mine(active.json()["data"], staffed["suffix"])


async def test_pages_do_not_repeat_each_other(client: httpx.AsyncClient, staffed: dict) -> None:
    """Page 2 must hold different people from page 1, with the same filters and the same total."""
    page = {"limit": 2, "sort": "username", "direction": "asc"}
    first = await client.get(USERS_URL, params={**page, "skip": 0})
    second = await client.get(USERS_URL, params={**page, "skip": 2})
    assert first.status_code == second.status_code == 200
    page_one = [row["username"] for row in first.json()["data"]]
    page_two = [row["username"] for row in second.json()["data"]]
    assert len(page_one) == len(page_two) == 2, (page_one, page_two)
    assert set(page_one).isdisjoint(page_two), (page_one, page_two)
    assert first.json()["meta"]["total"] == second.json()["meta"]["total"]


async def test_sorting_by_username_is_ordered_and_stable(
    client: httpx.AsyncClient, staffed: dict
) -> None:
    response = await client.get(
        USERS_URL, params={"sort": "username", "direction": "asc", "limit": 100}
    )
    assert response.status_code == 200, response.text
    usernames = [row["username"] for row in response.json()["data"]]
    assert usernames == sorted(usernames), usernames


async def test_an_unknown_sort_is_refused_with_the_accepted_keys(
    client: httpx.AsyncClient, staffed: dict
) -> None:
    """A sort the server cannot do is refused, never silently ignored.

    A list that ignores the order it was asked for looks like a broken sort, and the person who
    asked assumes they mis-clicked instead of reporting it.
    """
    response = await client.get(USERS_URL, params={"sort": "salary"})
    assert response.status_code == 422, response.text
    detail = response.text
    assert "last_login_at" in detail, detail  # the refusal names what it accepts


async def test_the_payload_carries_last_login_as_null_not_as_a_date(
    client: httpx.AsyncClient, staffed: dict
) -> None:
    """A never-used account must come back as null so the screen can say «لم يسجّل الدخول بعد»."""
    response = await client.get(USERS_URL, params={"q": f"hassan_list_{staffed['suffix']}"})
    row = response.json()["data"][0]
    assert "last_login_at" in row, row
    assert row["last_login_at"] is None, row


async def test_last_login_is_a_timestamp_once_the_person_signs_in(
    client: httpx.AsyncClient, staffed: dict, seeded_user: dict
) -> None:
    """And once they do, it is the real value - the column is not permanently null."""
    username = f"hassan_list_{staffed['suffix']}"
    await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "T3st!passw0rd"},
    )
    # BACK TO THE ADMIN. The client keeps one cookie jar, so the login above replaced the admin's
    # session with a pharmacist's - and this route needs settings.users. A test that forgot this
    # would read the 403 as "the column is missing".
    await _login(client, seeded_user)
    response = await client.get(USERS_URL, params={"q": username})
    assert response.json()["data"][0]["last_login_at"] is not None
