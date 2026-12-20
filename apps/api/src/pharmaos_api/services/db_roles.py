"""One role-provisioning step, used at first install and before a restore.

A PostgreSQL dump carries privileges, not roles. `pg_restore` replays
`GRANT ... TO app_user` and `ALTER ... OWNER TO pharmaos` verbatim, so restoring
into a cluster that does not already have those roles fails — which is exactly
the state of a freshly `initdb`'d cluster after a disaster.

That is why the roles a dump needs are read FROM the dump (its own ACL
statements) and created in the new cluster before `pg_restore` runs. A dump from
an older or newer build brings its own role list and this step covers it; no role
name is hardcoded anywhere except the application's own role, whose password is
the one thing that must never come from the dump.

Deliberate non-choice: `pg_restore --no-acl`. It would make the restore "work"
by dropping every GRANT and REVOKE in the dump, including the ones that stop the
application role from rewriting the audit ledger. A restore that hands back wider
privileges than the backup had is worse than a restore that fails loudly.
"""

from __future__ import annotations

import re

import asyncpg

# Identifier shape PostgreSQL accepts unquoted. Anything else is quoted on the
# way out, and anything that is not a plain identifier is rejected outright —
# the statements below interpolate identifiers, never user data.
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]{0,62}$")

# Words that appear in a TO/FROM clause but are not roles to create.
_NOT_A_ROLE = frozenset({"public", "current_user", "session_user", "current_role", "group", "user"})

_GRANT_OR_REVOKE = re.compile(r"^\s*(GRANT|REVOKE)\b", re.IGNORECASE)
_OWNER_TO = re.compile(r"\bOWNER\s+TO\s+(.+)$", re.IGNORECASE)
_TO_OR_FROM = re.compile(r"\b(?:TO|FROM)\s+(.+)$", re.IGNORECASE)


def quote_identifier(name: str) -> str:
    """Quote a role name for DDL, refusing anything that is not a plain name."""
    if not _IDENTIFIER.match(name):
        raise ValueError(f"not a valid role name: {name!r}")
    return f'"{name}"'


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def required_roles(dump_sql: str) -> set[str]:
    """Every role a dump's ACL statements mention.

    Reads `GRANT ... TO x`, `REVOKE ... FROM x` and `... OWNER TO x`. `SET ... TO`
    and similar statements are ignored: only GRANT/REVOKE statements and OWNER TO
    clauses name roles.
    """
    roles: set[str] = set()
    # pg_dump writes a "-- Name: ...; Type: ...; Owner: ..." banner before every
    # statement, and those banners contain semicolons. Strip comment lines BEFORE
    # splitting, or a chunk starts with the tail of a banner instead of the
    # keyword and the statement is missed.
    body = "\n".join(line for line in dump_sql.splitlines() if not line.lstrip().startswith("--"))
    for raw in body.split(";"):
        statement = " ".join(raw.split())
        if not statement:
            continue
        if _GRANT_OR_REVOKE.match(statement):
            match = _TO_OR_FROM.search(statement)
        else:
            match = _OWNER_TO.search(statement)
        if match is None:
            continue
        clause = re.split(r"\bWITH\s+GRANT\s+OPTION\b", match.group(1), flags=re.IGNORECASE)[0]
        for part in clause.split(","):
            name = part.strip().strip('"').strip()
            if not name or name.lower() in _NOT_A_ROLE:
                continue
            if not _IDENTIFIER.match(name):
                continue
            roles.add(name)
    return roles


async def ensure_roles(
    conn: asyncpg.Connection,
    roles: set[str] | frozenset[str],
    *,
    app_role: str = "app_user",
    app_password: str = "",
    chain_writer_role: str = "chain_writer",
    chain_writer_password: str = "",
) -> list[str]:
    """Create the missing roles, and make the application role a real login.

    Returns the names it created, so the caller can log what changed. Idempotent:
    an existing role is left alone, and the application role's attributes are
    re-asserted every time (that is the cheapest way to keep them honest).

    The password comes from the caller's configuration — never from the dump —
    and is only set when one is supplied. Without it the role exists, owns
    nothing and cannot log in, which is the correct state for a cluster that has
    not been told the device secret yet.
    """
    existing = {row["rolname"] for row in await conn.fetch("SELECT rolname FROM pg_roles")}
    wanted = set(roles) | {app_role}
    created: list[str] = []
    for role in sorted(wanted):
        if role in existing:
            continue
        await conn.execute(f"CREATE ROLE {quote_identifier(role)} NOLOGIN")  # noqa: S608
        created.append(role)

    # The application role is the only one this step shapes: least privilege, and
    # a password only when the device has one.
    attributes = (
        f"ALTER ROLE {quote_identifier(app_role)} "  # noqa: S608
        "LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
    )
    await conn.execute(attributes)
    if app_password:
        await conn.execute(
            f"ALTER ROLE {quote_identifier(app_role)} PASSWORD {_literal(app_password)}"  # noqa: S608
        )

    # The clock-chain writer: a login that can INSERT on one table (the GRANT is in
    # migration 20261212002100). It gets no other attribute and no other grant, so
    # holding its password buys nothing except the append.
    if chain_writer_role in existing or chain_writer_role in created:
        await conn.execute(
            f"ALTER ROLE {quote_identifier(chain_writer_role)} "  # noqa: S608
            "LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
        )
        if chain_writer_password:
            await conn.execute(
                f"ALTER ROLE {quote_identifier(chain_writer_role)} "  # noqa: S608
                f"PASSWORD {_literal(chain_writer_password)}"
            )
    return created
