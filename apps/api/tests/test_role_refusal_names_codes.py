"""A refusal that names what would have worked (users_admin_service._role_by_code).

THE FAILURE THIS PINS. Creating an account with `role_code: "manager"` answered
`E-VAL-001 "Unknown role."` and stopped. "Manager" is the word the product itself uses in Arabic for
«مدير الفرع», so it is the guess a person actually makes - and the refusal left them with nothing to
correct it with. The codes are a short, closed set the caller is already allowed to read on /roles,
so naming them in the refusal costs no secrecy.

Three things are asserted, because a refusal can be improved in a way that breaks something else:
it names the value that failed, it names every code that exists, and the refusal did not become a
wall - the codes it names still work.
"""

import httpx
import pytest

USERS_URL = "/api/v1/users"
ROLES_URL = "/api/v1/roles"


async def _login(client: httpx.AsyncClient, user: dict) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": user["username"], "password": user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


async def _live_role_codes(client: httpx.AsyncClient) -> list[str]:
    response = await client.get(ROLES_URL)
    assert response.status_code == 200, response.text
    return sorted(role["code"] for role in response.json()["data"])


async def _create(client: httpx.AsyncClient, csrf: str, username: str, role_code: str) -> object:
    return await client.post(
        USERS_URL,
        headers={"X-CSRF-Token": csrf},
        json={
            "username": username,
            "full_name": "مستخدم اختبار",
            "password": "T3st!passw0rd",
            "role_code": role_code,
        },
    )


async def test_an_unknown_role_names_every_role_that_exists(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    csrf = await _login(client, seeded_user)
    codes = await _live_role_codes(client)
    assert codes, "the device must have roles for this test to mean anything"

    response = await _create(client, csrf, "refusal_probe_1", "manager")

    assert response.status_code == 422, response.text
    message = response.json()["error"]["message"]
    # The value that failed, quoted, so the reader can see what the server received.
    assert "'manager'" in message, message
    # Every code that exists, so the next attempt can succeed.
    for code in codes:
        assert code in message, f"{code} missing from the refusal: {message}"


async def test_the_refusal_is_identical_twice(
    client: httpx.AsyncClient, seeded_user: dict
) -> None:
    """Two identical refusals must read identically: an unsorted list makes support transcripts differ."""
    csrf = await _login(client, seeded_user)
    first = await _create(client, csrf, "refusal_probe_2", "manager")
    second = await _create(client, csrf, "refusal_probe_3", "manager")
    assert first.json()["error"]["message"] == second.json()["error"]["message"]


@pytest.mark.parametrize("role_code", ["cashier", "viewer"])
async def test_a_named_code_still_works(
    client: httpx.AsyncClient, seeded_user: dict, role_code: str
) -> None:
    """The improved refusal must not have become a wall: the codes it names are accepted."""
    csrf = await _login(client, seeded_user)
    response = await _create(client, csrf, f"refusal_ok_{role_code}", role_code)
    assert response.status_code in (200, 201), response.text
    assert response.json()["data"]["role"] == role_code
