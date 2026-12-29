"""The person's own preferences: theme, text size, language.

WHY THIS ROUTER EXISTS SEPARATELY FROM /settings. The settings screen holds the pharmacy's data -
branch, tax registration, the licence - and is gated at settings.view. These three values are not
the pharmacy's: they are the person's, every role has them, and a cashier who cannot open /settings
must still be able to make the screen readable. So the boundary is a route, not a filter: this
endpoint has no system field in it, and there is nothing here for a later edit to leak.

AUTHENTICATED, NOT PERMISSION-GATED, and deliberately so: there is no code to grant. Every signed-in
user may read and write their own row and nobody else's - the user id comes from the session, never
from the body, so a request cannot name another person.

The vocabulary is validated here and constrained again in the database (20261219000400). A theme of
'purple' is not a preference, it is a value no screen can draw.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.deps import get_current_user
from pharmaos_api.errors import success_envelope
from pharmaos_api.models import User, UserPreferences
from pharmaos_api.security.csrf import enforce_csrf

router = APIRouter(prefix="/api/v1", tags=["preferences"])

Theme = Literal["light", "dark", "system"]
# The ten sets, in the order the screen shows them. The database carries the same list as a CHECK
# constraint (20261226001200); a test reads both back and fails if they ever disagree.
Accent = Literal[
    "blue",
    "teal",
    "emerald",
    "olive",
    "amber",
    "orange",
    "rose",
    "violet",
    "indigo",
    "slate",
]
FontSize = Literal["normal", "large", "larger"]
Locale = Literal["ar", "en"]

DEFAULTS = {"theme": "system", "font_size": "normal", "locale": "ar", "accent": "blue"}


class PreferencesIn(BaseModel):
    theme: Theme
    font_size: FontSize
    locale: Locale
    # OPTIONAL, AND ABSENT MEANS "KEEP THE ONE I HAVE". A required field would make every client
    # that predates the accent send a request the API refuses, and would reset a chosen accent to
    # the default on any writer that only meant to change the text size.
    accent: Accent | None = None


def _payload(row: UserPreferences | None) -> dict[str, object]:
    """Absent means the defaults, and the answer says which it is.

    A person who has never opened the screen has no row. Returning the defaults with `stored:
    false` lets the client tell "you chose system" from "nobody has chosen yet" - which is what
    decides whether the device's local value may seed the row on first load.
    """
    # LITERAL, NOT A SPREAD. `{**DEFAULTS, ...}` made the return path unreadable to the
    # response-model audit, so PreferencesData was never compared with what the route sends.
    if row is None:
        return {
            "theme": DEFAULTS["theme"],
            "font_size": DEFAULTS["font_size"],
            "locale": DEFAULTS["locale"],
            "accent": DEFAULTS["accent"],
            "stored": False,
        }
    return {
        "theme": row.theme,
        "font_size": row.font_size,
        "locale": row.locale,
        "accent": row.accent or DEFAULTS["accent"],
        "stored": True,
    }


class PreferencesData(BaseModel):
    """The three choices, and whether they are stored or the defaults.

    `stored: false` is a fact, not an absence: a person who has never opened the screen has no
    row, and the client needs to tell "you chose system" from "nobody has chosen yet" - which
    is what decides whether the device's local value may seed the row on first load.
    """

    theme: str
    font_size: str
    locale: str
    accent: str
    stored: bool


class PreferencesOut(BaseModel):
    success: Literal[True]
    data: PreferencesData


@router.get("/me/preferences", response_model=PreferencesOut)
async def get_preferences(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    row = (
        (
            await session.execute(
                select(UserPreferences).where(UserPreferences.user_id == current_user.id)
            )
        )
        .scalars()
        .first()
    )
    return success_envelope(_payload(row))


@router.put("/me/preferences", response_model=PreferencesOut)
async def put_preferences(
    body: PreferencesIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session, scope="function"),
) -> dict[str, object]:
    enforce_csrf(request)
    row = (
        (
            await session.execute(
                select(UserPreferences).where(UserPreferences.user_id == current_user.id)
            )
        )
        .scalars()
        .first()
    )
    if row is None:
        row = UserPreferences(
            user_id=current_user.id,
            theme=body.theme,
            font_size=body.font_size,
            locale=body.locale,
            accent=body.accent or DEFAULTS["accent"],
            created_by=current_user.id,
            updated_by=current_user.id,
        )
        session.add(row)
    else:
        row.theme = body.theme
        row.font_size = body.font_size
        row.locale = body.locale
        if body.accent is not None:
            row.accent = body.accent
        row.updated_by = current_user.id
    # The request owns the transaction and commits it once when the route returns
    # (db.CommitOutsideBoundaryError). flush() makes the row visible and surfaces a constraint
    # violation here, where the error can still name the field.
    await session.flush()
    return success_envelope(_payload(row))
