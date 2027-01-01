"""The accent is one of ten sets, and the ten are the same ten everywhere.

He decided on 25 Dec: ten named colour sets, no wheel and no free picker. That decision is only kept
if the vocabulary is written once and read everywhere - so this file reads the API's declared list,
the database's CHECK constraint and the stylesheet's blocks, and requires all three to name the same
ten.
A list that lives in three places drifts in two of them, and the one that drifts silently is the one
nobody looks at.

It also pins the two behaviours the column needs:
  - a client that predates the accent (PUT without it) does not lose the accent it already chose;
  - a value nobody measured is refused, and refused as a field error rather than a 500.
"""

from __future__ import annotations

import pathlib
import re
import typing

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.routers.preferences import Accent

PREFERENCES_URL = "/api/v1/me/preferences"
# READ ONCE AT IMPORT, not inside the async test: the stylesheet is a file on disk and reading it is
# not something to do from a coroutine, where a blocking read is a blocking read.
_STYLESHEET = (
    pathlib.Path(__file__).resolve().parents[3] / "apps/web/src/app/globals.css"
).read_text(encoding="utf-8")


def _declared() -> list[str]:
    """The API's list, read from the type the request body is validated against."""
    return list(typing.get_args(Accent))


async def _login(client: AsyncClient, seeded_user: dict) -> str:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": seeded_user["username"], "password": seeded_user["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["csrf_token"]


async def test_the_three_lists_name_the_same_ten_sets(db_session: AsyncSession) -> None:
    """The API's type, the database's constraint and the stylesheet's blocks."""
    declared = _declared()
    assert len(declared) == 10, declared

    constraint = (
        await db_session.execute(
            text(
                "select pg_get_constraintdef(oid) from pg_constraint "
                "where conname = 'user_preferences_accent_check'"
            )
        )
    ).scalar_one()
    in_db = re.findall(r"'([a-z]+)'::text", constraint) or re.findall(r"'([a-z]+)'", constraint)
    assert sorted(in_db) == sorted(declared), (
        "the database accepts a different vocabulary from the API; the constraint reads "
        f"{sorted(in_db)} and the API declares {sorted(declared)}"
    )

    in_css = sorted(re.findall(r"^\[data-accent='([a-z]+)'\] \{", _STYLESHEET, re.M))
    assert in_css == sorted(declared), (
        "a set exists in one place and not the other; the stylesheet has "
        f"{in_css} and the API declares {sorted(declared)}"
    )


async def test_the_accent_is_saved_and_read_back(client: AsyncClient, seeded_user: dict) -> None:
    csrf = await _login(client, seeded_user)
    body = {"theme": "dark", "font_size": "large", "locale": "ar", "accent": "violet"}
    saved = await client.put(PREFERENCES_URL, json=body, headers={"X-CSRF-Token": csrf})
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["accent"] == "violet"
    assert saved.json()["data"]["stored"] is True

    again = await client.get(PREFERENCES_URL)
    assert again.json()["data"]["accent"] == "violet", (
        "the accent did not survive the request that wrote it: " + again.text
    )


async def test_a_client_that_does_not_send_the_accent_keeps_the_one_it_chose(
    client: AsyncClient, seeded_user: dict
) -> None:
    """A required field would reset a person's accent whenever a screen changed the text size."""
    csrf = await _login(client, seeded_user)
    headers = {"X-CSRF-Token": csrf}
    await client.put(
        PREFERENCES_URL,
        json={"theme": "system", "font_size": "normal", "locale": "ar", "accent": "rose"},
        headers=headers,
    )
    second = await client.put(
        PREFERENCES_URL,
        json={"theme": "light", "font_size": "larger", "locale": "en"},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    assert data["font_size"] == "larger"
    assert data["accent"] == "rose", (
        "a PUT that said nothing about the accent reset it to the default; the field is optional "
        "on purpose and absent means keep"
    )


async def test_an_accent_nobody_measured_is_refused(client: AsyncClient, seeded_user: dict) -> None:
    csrf = await _login(client, seeded_user)
    refused = await client.put(
        PREFERENCES_URL,
        json={"theme": "dark", "font_size": "normal", "locale": "ar", "accent": "chartreuse"},
        headers={"X-CSRF-Token": csrf},
    )
    assert refused.status_code in (400, 422), refused.text
    assert refused.json()["success"] is False


async def test_the_database_refuses_it_too_and_keeps_the_default(
    db_session: AsyncSession, seeded_user: dict
) -> None:
    """The constraint is what a writer that never goes through the router meets."""
    await db_session.execute(
        text(
            "insert into user_preferences (user_id, theme, font_size, locale) "
            "values (:u, 'system', 'normal', 'ar') "
            "on conflict (user_id) do update set accent = 'blue'"
        ),
        {"u": seeded_user["id"]},
    )
    await db_session.flush()
    with pytest.raises(Exception) as refused:
        await db_session.execute(
            text("update user_preferences set accent = 'chartreuse' where user_id = :u"),
            {"u": seeded_user["id"]},
        )
        await db_session.flush()
    assert "user_preferences_accent_check" in str(
        refused.value
    ), "a value outside the ten was written to the column: " + str(refused.value)
