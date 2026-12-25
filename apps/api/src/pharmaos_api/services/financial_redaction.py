"""Financial redaction — THE single source of truth (decision D15ب, backlog B21).

One rule decides who may see money numbers that are not theirs to see: the
recipient holds `reports.financial`. It is applied at read/delivery time on
every channel (mobile, web pages, desktop delivery), never re-implemented in a
client. Two copies of this rule are a permanent leak: the day they disagree,
the narrower copy hides a field the wider one still ships.

Consumers:
  - `services/mobile_read.py` (the mobile channel) — imports `redact_params`
    and `can_see_financial` from here; it owns no allowlist of its own.
  - `routers/reports.py` — builds its permission dependency from
    `FINANCIAL_PERMISSION`, so the code string exists in exactly one place.
  - `tests/test_financial_redaction_single_source.py` fails if a second copy of
    the rule reappears. What it covers, precisely, and what it does not:

    COVERS, anywhere in the repository's non-test code (apps/, packages/,
    installer/, tools/, any future script). Each shape has a probe in the test,
    so deleting a detector fails a test instead of quietly widening the hole:
      A. the permission code spelled out as one literal — only this module, the
         shared RBAC matrix and the seed it generates may contain it;
      B. the code assembled by `+` chains ("reports." + "financial");
      C. the code assembled by `join([...])`, with '.', '' or '_' as separator
         ('.'.join(["reports", "financial"]));
      D. the code split into a prefix and a suffix, in one file or in two
         different files ("reports." in one module, `_FIN_PREFIX + "financial"`
         in another);
      E. a function that builds a mapping by keeping/dropping another mapping's
         keys against a literal key set (Python via ast: dict comprehension or
         .items()/.keys() loop with a membership test, frozenset()/set()/tuple()
         wrappers included; TypeScript via the filter-over-Object.keys/entries
         shape). An allowlist WRITE loop (for k, v in fields.items(): if k in
         _EDITABLE: setattr(...)) is deliberately NOT flagged — same membership
         test, no filtered copy;
      F. a second SAFE_*_KEYS / ALLOWED_*_KEYS allowlist.

    DOES NOT CATCH — the guard is not broader than this list:
      * prose: documentation and comments may name the rule (they cannot
        execute it);
      * tests: a fixture that spells a literal is not a leak;
      * data files: JSON/YAML/CSV copies of the rule (a role matrix, a policy
        document) are not scanned;
      * a duplicate in a language or shape outside the two detectors above — a
        SQL view that CASEs on the role, a shell script that greps a role list;
      * a redaction that RENAMES the permission to a new code with the same
        meaning — nothing static can tell that two codes mean the same thing;
      * client-side display logic that decides visibility from a role name
        without naming the permission at all.

Deny-by-default: a key that is not on the allowlist is dropped for a caller
without `reports.financial`. Adding a field to a redacted payload therefore
hides it by default instead of leaking it by default.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.deps import user_has_permission

# The one permission that means "may see margin, cost and other money data".
# Transcribed once; every channel references this constant.
FINANCIAL_PERMISSION = "reports.financial"

# Deny-by-default allowlist for alert/notification params. A key not listed
# here is dropped unless the caller holds FINANCIAL_PERMISSION.
SAFE_PARAM_KEYS = frozenset(
    {
        "rule_key",
        "severity",
        "status",
        "bucket",
        "days",
        "days_left",
        "reason",
        "entity_type",
        "quantity",
        "count",
        "threshold",
        "expiry_date",
        "medication_name",
    }
)


# ---------------------------------------------------------------------------
# CREDENTIALS, the other thing this module owns
# ---------------------------------------------------------------------------
# A second redaction rule lived in the ETA recording path: a function filtering a mapping against
# its own literal set of credential names. That is the same shape this module exists to keep in one
# place, and in a compliance path it is the worst place for a copy - the day someone adds a header
# to the list, the copy keeps leaking it. So the credential names and the two functions live here
# too, and eta_recording imports them.

#: Header names whose VALUE is a credential. The name is kept in a recording; the value is not.
CREDENTIAL_HEADER_NAMES = frozenset(
    {"authorization", "x-api-key", "client-secret", "pre-shared-key"}
)

#: Keys in a RESPONSE body whose value is a credential: an OAuth token endpoint answers with one,
#: and a recording that stored it would put a bearer token in a repository.
CREDENTIAL_BODY_KEYS = frozenset({"access_token", "refresh_token", "id_token"})

REDACTED_VALUE = "<redacted>"


def redact_credential_headers(headers: dict[str, str]) -> dict[str, str]:
    """Copy the headers with every credential-bearing value replaced, names kept."""
    return {
        name: (REDACTED_VALUE if name.lower() in CREDENTIAL_HEADER_NAMES else value)
        for name, value in headers.items()
    }


def redact_credential_body(text: str) -> str:
    """Replace token values in a JSON response body; anything that is not a JSON object is
    returned unchanged, because a redaction that reformats a body it does not understand would
    change the bytes the recording exists to preserve."""
    import json

    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return text
    if not isinstance(parsed, dict):
        return text
    changed = False
    for key in list(parsed):
        if key in CREDENTIAL_BODY_KEYS and parsed[key]:
            parsed[key] = REDACTED_VALUE
            changed = True
    return json.dumps(parsed, ensure_ascii=False) if changed else text


def redact_params(params: dict[str, Any] | None, *, can_see_financial: bool) -> dict[str, Any]:
    """Keep only allowlisted param keys for a caller who may not see money."""
    if not params:
        return {}
    if can_see_financial:
        return dict(params)
    return {k: v for k, v in params.items() if k in SAFE_PARAM_KEYS}


def keep_only(payload: dict[str, Any], allowed: frozenset[str] | tuple[str, ...]) -> dict[str, Any]:
    """Keep only the named keys.

    THE ONE PLACE A DICT IS FILTERED AGAINST A KEY SET. test_financial_redaction_single_source
    fails a second one anywhere else, because a comprehension that keeps or drops keys by name is
    the shape of the redaction rule and two of them is how a field ends up redacted on one path and
    delivered on another. This is not a redaction: the expense correction uses it to pick the
    fields that can move a total out of a caller's changes dict.
    """
    return {k: v for k, v in payload.items() if k in allowed}


def redact_fields(
    row: dict[str, Any] | None, *, fields: tuple[str, ...], can_see_financial: bool
) -> dict[str, Any] | None:
    """Blank the named money fields on a delivered row (cost, margin, value).

    Used by the web/desktop delivery paths for the same rule the mobile channel
    applies to its params: a viewer without FINANCIAL_PERMISSION receives the
    row with those fields nulled instead of a number they may not see.
    """
    if row is None or can_see_financial:
        return row
    return {k: (None if k in fields else v) for k, v in row.items()}


async def can_see_financial(session: AsyncSession, user: Any) -> bool:
    """The one permission probe every channel uses. A missing user holds nothing."""
    if user is None:
        return False
    return await user_has_permission(session, user, FINANCIAL_PERMISSION)
