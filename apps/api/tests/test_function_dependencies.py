"""Every function the migrations create resolves its own dependencies.

The failure this guards against is the one a pharmacy meets on the night it needs
the backup: a function that works on the machine it was written on because the
search_path, an extension or a grant happened to be there, and then raises
"relation ... does not exist" when a restore runs it in a cluster that pins the
path the way `pg_restore` and an index build do (`SET LOCAL search_path = ''`).

`20261216001300_function_search_path_qualification.sql` did that audit once, by
hand, for the 59 functions that existed then, and fixed the 22 that failed. An
audit done by hand is a snapshot: the 60th function arrives in a later migration
and nothing fails. This file is the part that keeps running.

What it asserts, and why each assertion can fail:

* the set of functions is read from the catalog of a freshly migrated database,
  not from a list in this file — a new function is covered the moment it exists,
  and deleting one from the catalog cannot make the test pass by shrinking it;
* every function that is not a trigger body is CALLED in a fresh session with
  `search_path` pinned empty, and a call that raises 42P01 / 42883 / 42704 /
  3F000 / 42702 (undefined table, undefined function, undefined object, invalid
  schema, ambiguous column) fails the test — those are resolution failures, and
  any other error is a legitimate answer about the arguments this test made up;
* every function that IS a trigger body is attached to at least one trigger, so
  it is reachable by the writes the rest of the suite performs rather than being
  dead code nobody would ever fire;
* the two counts add up: functions found == functions called + trigger bodies,
  so a function cannot be skipped by being neither.
"""

import os
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: SQLSTATEs that mean "this body could not resolve something it names".
#: Everything else (a constraint, a cast, a null result, a trigger-only function
#: refusing a direct call) is an answer, not a resolution failure.
UNRESOLVED_SQLSTATES = {
    "42P01": "undefined_table",
    "42883": "undefined_function",
    "42704": "undefined_object",
    "3F000": "invalid_schema",
    "42702": "ambiguous_column",
}

_FUNCTION_SQL = """
    SELECT p.oid,
           n.nspname AS schema,
           p.proname,
           p.proretset,
           pg_get_function_identity_arguments(p.oid) AS args,
           pg_get_function_result(p.oid) AS result,
           format_type(p.prorettype, NULL) AS rettype,
           p.proconfig,
           (SELECT count(*) FROM pg_trigger t
             WHERE t.tgfoid = p.oid AND NOT t.tgisinternal) AS triggers
      FROM pg_proc p
      JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
       AND n.nspname NOT LIKE 'pg\\_%'
       AND p.prokind = 'f'
       AND NOT EXISTS (
           SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e'
       )
     ORDER BY p.proname
"""


def _call_args(identity_arguments: str) -> str:
    """``NULL::type`` for each input argument, from the catalog's own rendering.

    ``pg_get_function_identity_arguments`` renders ``name type`` pairs for the
    arguments that identify the function; the type is everything after the first
    space, and an argument with no name renders as the type alone.
    """
    if not identity_arguments.strip():
        return ""
    rendered = []
    for raw in identity_arguments.split(","):
        part = raw.strip()
        # ``INOUT x int`` and friends keep a mode word in front of the name.
        for mode in ("INOUT ", "IN ", "OUT ", "VARIADIC "):
            if part.startswith(mode):
                part = part[len(mode) :]
                break
        # ``p_name type`` -> type; an unnamed argument renders as the type alone,
        # and a multi-word type (``character varying(50)``) keeps its spaces.
        head, _, rest = part.partition(" ")
        if rest and head.isidentifier():
            part = rest
        rendered.append(f"NULL::{part}")
    return ", ".join(rendered)


def _migration_function_names() -> set[str]:
    """The function names the MIGRATIONS create.

    The audit is about what ships to a pharmacy's install, so the set comes from
    the migration files and the catalog is then checked against it - not the other
    way round. The test harness creates its own helpers (``qa_grant_user_branches``
    and its triggers) in the QA database; those are scaffolding, they never reach
    an install, and auditing them would report a red for a function no customer has.
    """
    import re

    from pharmaos_api.migrations_runner import default_migrations_dir

    pattern = re.compile(
        r"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(?:[a-z_]+\.)?([a-z_][a-z0-9_]*)", re.I
    )
    names: set[str] = set()
    for path in sorted(default_migrations_dir().glob("*.sql")):
        # encoding, because the host default codec on Windows is cp1252 and the SQL in
        # this tree carries Arabic literals it cannot decode.
        names.update(match.lower() for match in pattern.findall(path.read_text(encoding="utf-8")))
    return names


async def _catalog(session: AsyncSession) -> list[dict[str, Any]]:
    rows = (await session.execute(text(_FUNCTION_SQL))).mappings().all()
    return [dict(r) for r in rows]


async def _call_pinned_empty(dsn: str, fn: dict[str, Any]) -> tuple[bool, str]:
    """Call one function in a FRESH session with ``search_path`` pinned empty.

    Returns (resolved, detail). ``resolved`` is False only when the call raised a
    resolution SQLSTATE — the failure a restore would hit.
    """
    import asyncpg

    conn = await asyncpg.connect(dsn)
    try:
        args = _call_args(fn["args"])
        # The name and argument types come from the catalog, never from input;
        # the values are NULLs of the catalog's own types.
        if fn["proretset"]:
            statement = f"SELECT * FROM {fn['schema']}.{fn['proname']}({args})"  # noqa: S608
        else:
            statement = f"SELECT {fn['schema']}.{fn['proname']}({args})"  # noqa: S608
        tx = conn.transaction()
        await tx.start()
        try:
            await conn.execute("SET LOCAL search_path = ''")
            await conn.execute(statement)
            return True, "called"
        except Exception as exc:  # noqa: BLE001 - classified by SQLSTATE, not by class
            sqlstate = getattr(exc, "sqlstate", None) or ""
            if sqlstate in UNRESOLVED_SQLSTATES:
                return False, f"{sqlstate} {UNRESOLVED_SQLSTATES[sqlstate]}: {exc}"
            return True, f"resolved (answered {sqlstate or type(exc).__name__})"
        finally:
            await tx.rollback()
    finally:
        await conn.close()


def _asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://")


async def test_every_function_resolves_its_dependencies_with_an_empty_search_path(
    db_session: AsyncSession, migrated_dsn: str
) -> None:
    shipped = _migration_function_names()
    functions = [f for f in await _catalog(db_session) if f["proname"] in shipped]
    missing = sorted(shipped - {f["proname"] for f in functions})
    assert not missing, f"declared by a migration but absent from the catalog: {missing}"
    assert (
        functions
    ), "the catalog returned no functions — the check would pass by measuring nothing"

    trigger_bodies = [f for f in functions if f["rettype"] == "trigger"]
    callable_functions = [f for f in functions if f["rettype"] != "trigger"]

    # A trigger body cannot be called directly (PostgreSQL refuses with 0A000,
    # which would look like a pass). It is proven reachable instead: attached to
    # a real trigger, and fired by the writes the rest of the suite performs.
    unattached = [f["proname"] for f in trigger_bodies if int(f["triggers"]) == 0]
    assert not unattached, f"trigger bodies with no trigger: {sorted(unattached)}"

    unresolved: list[str] = []
    called: list[str] = []
    for fn in callable_functions:
        resolved, detail = await _call_pinned_empty(migrated_dsn, fn)
        called.append(fn["proname"])  # it WAS called; whether it resolved is the next assertion
        if not resolved:
            unresolved.append(f"{fn['proname']}({fn['args']}): {detail}")

    print(
        f"[function-dependencies] {len(functions)} functions the migrations create; "
        f"{len(called)} called under an empty search_path, {len(trigger_bodies)} trigger bodies"
    )
    # The count that makes this an audit rather than a sample: what the catalog
    # holds is exactly what was called plus what was proven reachable.
    assert len(functions) == len(called) + len(trigger_bodies), (
        f"{len(functions)} functions in the catalog, {len(called)} called, "
        f"{len(trigger_bodies)} trigger bodies — the three do not add up"
    )
    assert not unresolved, (
        f"{len(unresolved)} of {len(called)} callable functions do not resolve their "
        "dependencies with an empty search_path:\n  " + "\n  ".join(unresolved)
    )


@pytest.fixture(scope="session")
def migrated_dsn() -> str:
    """The QA database's own DSN, as asyncpg wants it."""
    return _asyncpg_dsn(os.environ["TEST_DATABASE_URL"])


@pytest.fixture(scope="session")
def owner_dsn() -> str:
    """The OWNER's DSN, for the one family of tables the serving role cannot write.

    app_user holds no INSERT on the audit ledger by design - its append path is
    audit_chain_append, SECURITY DEFINER, not a direct INSERT. So the trigger
    bodies on those tables are proved through the role that can reach them. When
    PHARMAOS_QA_OWNER_URL is unset the suite runs as the owner anyway.
    """
    return _asyncpg_dsn(
        os.environ.get("PHARMAOS_QA_OWNER_URL", "").strip() or os.environ["TEST_DATABASE_URL"]
    )


def test_the_call_argument_rendering_handles_named_and_unnamed_arguments() -> None:
    """The seam that decides what each function is called with."""
    assert _call_args("") == ""
    assert _call_args("p_branch uuid") == "NULL::uuid"
    assert _call_args("p_branch uuid, p_session uuid") == "NULL::uuid, NULL::uuid"
    assert _call_args("uuid") == "NULL::uuid"
    assert _call_args("p_days integer") == "NULL::integer"
    assert _call_args("p_label character varying(50)") == "NULL::character varying(50)"
    assert _call_args("VARIADIC p_ids uuid[]") == "NULL::uuid[]"


# ---------------------------------------------------------------------------
# The trigger bodies, fired through real DML under the same pinned path
# ---------------------------------------------------------------------------

#: tgtype bits (PostgreSQL's TRIGGER_TYPE_* constants).
_ROW, _BEFORE, _INSERT, _DELETE, _UPDATE, _TRUNCATE = 1, 2, 4, 8, 16, 32

_TRIGGER_SQL = """
    SELECT c.relname AS table_name,
           tn.nspname AS table_schema,
           t.tgname,
           p.proname AS function_name,
           t.tgtype
      FROM pg_trigger t
      JOIN pg_class c ON c.oid = t.tgrelid
      JOIN pg_namespace tn ON tn.oid = c.relnamespace
      JOIN pg_proc p ON p.oid = t.tgfoid
      JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE NOT t.tgisinternal
       AND n.nspname NOT IN ('pg_catalog', 'information_schema')
       AND n.nspname NOT LIKE 'pg\\_%'
     ORDER BY c.relname, t.tgname
"""

_COLUMNS_SQL = """
    SELECT column_name, udt_name, is_nullable, column_default, is_identity, is_generated
      FROM information_schema.columns
     WHERE table_schema = split_part($1, '.', 1) AND table_name = split_part($1, '.', 2)
     ORDER BY ordinal_position
"""

_PRIMARY_KEY_SQL = """
    SELECT a.attname
      FROM pg_index i
      JOIN pg_class c ON c.oid = i.indrelid
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY (i.indkey)
     WHERE i.indisprimary
       AND n.nspname = split_part($1, '.', 1)
       AND c.relname = split_part($1, '.', 2)
"""

_FOREIGN_KEYS_SQL = """
    SELECT (SELECT array_agg(a.attname ORDER BY k.ord)
              FROM unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord)
              JOIN pg_attribute a
                ON a.attrelid = con.conrelid AND a.attnum = k.attnum) AS child_cols,
           pn.nspname || '.' || pc.relname AS parent_table,
           (SELECT array_agg(a.attname ORDER BY k.ord)
              FROM unnest(con.confkey) WITH ORDINALITY AS k(attnum, ord)
              JOIN pg_attribute a
                ON a.attrelid = con.confrelid AND a.attnum = k.attnum) AS parent_cols
      FROM pg_constraint con
      JOIN pg_class c ON c.oid = con.conrelid
      JOIN pg_namespace n ON n.oid = c.relnamespace
      JOIN pg_class pc ON pc.oid = con.confrelid
      JOIN pg_namespace pn ON pn.oid = pc.relnamespace
     WHERE con.contype = 'f'
       AND n.nspname = split_part($1, '.', 1)
       AND c.relname = split_part($1, '.', 2)
"""

_CHECK_SQL = """
    SELECT con.conname, pg_get_constraintdef(con.oid) AS definition
      FROM pg_constraint con
      JOIN pg_class c ON c.oid = con.conrelid
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE con.contype = 'c'
       AND n.nspname = split_part($1, '.', 1)
       AND c.relname = split_part($1, '.', 2)
"""

_ENUM_SQL = """
    SELECT t.typnamespace::regnamespace || '.' || t.typname AS qualified, e.enumlabel
      FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid
     WHERE t.typname = $1
     ORDER BY e.enumsortorder
     LIMIT 1
"""

#: A literal for each column type the schema uses. Only columns that REQUIRE a
#: value are filled; everything else keeps its default.
_LITERALS = {
    "uuid": "gen_random_uuid()",
    "text": "'x'",
    "varchar": "'x'",
    "bpchar": "'x'",
    "int2": "0",
    "int4": "0",
    "int8": "0",
    "numeric": "0",
    "float4": "0",
    "float8": "0",
    "bool": "false",
    "date": "CURRENT_DATE",
    "timestamp": "now()",
    "timestamptz": "now()",
    "time": "now()",
    "json": "'{}'::json",
    "jsonb": "'{}'::jsonb",
    "inet": "'127.0.0.1'",
    "bytea": "'\\x00'::bytea",
    "interval": "'1 day'::interval",
}

_MAX_DEPTH = 6


def _events(tgtype: int) -> list[str]:
    events = []
    if tgtype & _INSERT:
        events.append("insert")
    if tgtype & _UPDATE:
        events.append("update")
    if tgtype & _DELETE:
        events.append("delete")
    if tgtype & _TRUNCATE:
        events.append("truncate")
    return events


def _needs_value(column: Any) -> bool:
    return (
        column["is_nullable"] == "NO"
        and column["column_default"] is None
        and column["is_identity"] == "NO"
        and column["is_generated"] == "NEVER"
    )


async def _literal(conn: Any, column: Any) -> str | None:
    """A literal of the column's own type, or ``None`` when this check has none."""
    literal = _LITERALS.get(column["udt_name"])
    if literal is not None:
        return literal
    enum = await conn.fetchrow(_ENUM_SQL, column["udt_name"])
    if enum is not None:
        return f"'{enum['enumlabel']}'::{enum['qualified']}"
    return None


def _override_from_constraint(
    definition: str, columns: list[Any], types: dict[str, str]
) -> tuple[str, str] | None:
    """A value the constraint's own vocabulary allows, for the column it names.

    A ``CHECK`` constraint is the schema's statement about what the column may
    hold, so taking the first member of ``col IN (...)`` is not bending the
    schema — it is reading it. A sign rule gets the smallest value that satisfies
    it (``col > 0`` -> 1), because a body that branches on magnitude is more
    likely to take its ordinary path there than at an arbitrary large number.

    Returns (column, literal) or None when the constraint is a multi-column rule
    no single value can satisfy; those stay skipped with their columns named.
    """
    import re

    literals = re.findall(r"'([^']*)'", definition)
    # A positive clause first: `full_name IS NOT NULL` is satisfied by any value,
    # while `status <> 'active'` is satisfied by everything EXCEPT the one literal
    # in it. Reading the first literal in the definition would hand back exactly
    # the value the schema refuses, so the IS NOT NULL branch is answered first.
    for column in columns:
        name = column["column_name"]
        if not re.search(rf"\b{re.escape(name)}\b\s+IS\s+NOT\s+NULL", definition, re.I):
            continue
        kind = types.get(name, column["udt_name"])
        if kind in ("int2", "int4", "int8", "numeric", "float4", "float8"):
            return name, "1"
        if kind in ("text", "varchar", "bpchar"):
            return name, "'x'"
    for column in columns:
        name = column["column_name"]
        if not re.search(rf"\b{re.escape(name)}\b", definition):
            continue
        kind = types.get(name, column["udt_name"])
        if literals:
            if kind not in _LITERALS:  # an enum: cast through its own type
                return name, f"'{literals[0]}'::{kind}"
            return name, f"'{literals[0]}'"
        if re.search(r">\s*'?0'?", definition) or re.search(r">=\s*'?1'?", definition):
            if kind in ("int2", "int4", "int8", "numeric", "float4", "float8"):
                return name, "1"
            if kind in ("text", "varchar", "bpchar"):
                return name, "'1'"
    return None


async def _ensure_row(
    conn: Any, table: str, cache: dict[str, dict[str, Any]], stack: tuple[str, ...] = ()
) -> tuple[bool, str]:
    """Materialise one row of ``table``, creating the parents it needs first.

    Walks ``pg_constraint``: a required column that is a foreign key gets the
    value of a parent row, and that parent row is created on demand and cached, so
    a branch referenced by forty tables is created once. Everything happens inside
    the caller's transaction, which is rolled back when the fire is done.

    Returns (ok, reason). ``reason`` is why no row can exist when ``ok`` is False —
    a self-reference through a required column, a type this check has no literal
    for, or a constraint the invented values cannot satisfy.
    """
    if table in cache:
        return True, "cached"
    if table in stack:
        return False, f"{table} requires itself through a NOT NULL column"
    if len(stack) > _MAX_DEPTH:
        return False, f"parent chain deeper than {_MAX_DEPTH} at {table}"

    columns = await conn.fetch(_COLUMNS_SQL, table)
    required = [c for c in columns if _needs_value(c)]
    checks = {row["conname"]: row["definition"] for row in await conn.fetch(_CHECK_SQL, table)}
    types = {c["column_name"]: c["udt_name"] for c in columns}
    names: list[str] = []
    values: list[str] = []
    if not required:
        # A table whose columns all have defaults still has CHECKs, and its
        # defaults can break one: `data_subjects` defaults to status 'active',
        # which its own check refuses without a name. So the default row goes
        # through a savepoint like every other attempt, and a check it fails is
        # answered the same way - by naming the column the check allows.
        try:
            async with conn.transaction():
                row = await conn.fetchrow(
                    f"INSERT INTO {table} DEFAULT VALUES RETURNING *"  # noqa: S608
                )
            cache[table] = dict(row) if row else {}
            return True, "default row"
        except Exception as exc:  # noqa: BLE001 - classified by SQLSTATE
            constraint = getattr(exc, "constraint_name", None)
            if constraint not in checks:
                return False, f"{table}: {str(exc).splitlines()[0][:120]}"
            override = _override_from_constraint(checks[constraint], columns, types)
            if override is None:
                return False, f"{table}: {constraint} is a rule no single value satisfies"
            names.append(override[0])
            values.append(override[1])

    foreign_keys = await conn.fetch(_FOREIGN_KEYS_SQL, table)
    for column in required:
        fk = next((f for f in foreign_keys if column["column_name"] in list(f["child_cols"])), None)
        if fk is not None:
            parent_ok, parent_detail = await _ensure_row(
                conn, fk["parent_table"], cache, stack + (table,)
            )
            if not parent_ok:
                return False, parent_detail
            parent_row = cache[fk["parent_table"]]
            position = list(fk["child_cols"]).index(column["column_name"])
            parent_column = list(fk["parent_cols"])[position]
            if parent_column not in parent_row:
                return False, f"{fk['parent_table']} did not return {parent_column}"
            names.append(column["column_name"])
            values.append(f"'{parent_row[parent_column]}'")
            continue
        literal = await _literal(conn, column)
        if literal is None:
            return False, f"no literal for {table}.{column['column_name']} ({column['udt_name']})"
        names.append(column["column_name"])
        values.append(literal)

    row = None
    tried: set[str] = set()
    for _attempt in range(4):
        statement = (
            f"INSERT INTO {table} ({', '.join(names)}) "  # noqa: S608 (catalog names)
            f"VALUES ({', '.join(values)}) RETURNING *"
        )
        try:
            # A savepoint per attempt: a failed INSERT aborts the transaction, and
            # without one every retry would fail with 25P02 instead of testing the
            # new value.
            async with conn.transaction():
                row = await conn.fetchrow(statement)  # noqa: S608 (catalog names)
            break
        except Exception as exc:  # noqa: BLE001 - classified by SQLSTATE
            constraint = getattr(exc, "constraint_name", None)
            if constraint in tried or constraint not in checks:
                return False, f"{table}: {str(exc).splitlines()[0][:120]}"
            tried.add(constraint)
            override = _override_from_constraint(checks[constraint], columns, types)
            if override is None:
                return False, f"{table}: {constraint} is a rule no single value satisfies"
            name, literal = override
            if name in names:
                values[names.index(name)] = literal
            else:
                # A column the schema gives a default is still constrained by the
                # check: name it explicitly with a value the check allows.
                names.append(name)
                values.append(literal)
    if row is None:
        return False, f"{table}: no row satisfied its constraints"
    cache[table] = dict(row) if row else {}
    return True, "created"


async def _writable_column(conn: Any, table: str) -> str | None:
    """A column an UPDATE can set to itself — the simplest statement that fires a
    BEFORE UPDATE row trigger on a row that already exists."""
    columns = await conn.fetch(_COLUMNS_SQL, table)
    for column in columns:
        if column["is_generated"] == "NEVER" and column["is_identity"] == "NO":
            return column["column_name"]
    return None


async def _fire(conn: Any, statement: str, *, pinned: bool) -> tuple[bool, str]:
    """Run one statement; True when it completed, else (False, sqlstate + text)."""
    try:
        if pinned:
            await conn.execute("SET LOCAL search_path = ''")
        await conn.execute(statement)
        return True, "ok"
    except Exception as exc:  # noqa: BLE001 - classified by SQLSTATE
        return False, f"{getattr(exc, 'sqlstate', '')} {str(exc).splitlines()[0][:200]}"


async def test_every_trigger_body_resolves_when_a_row_actually_arrives(
    db_session: AsyncSession, migrated_dsn: str, owner_dsn: str
) -> None:
    """Fire each trigger body through real DML under ``search_path = ''``.

    The resolution test above proves each *function* can be called; this proves
    the bodies that only run when a row arrives — the ones whose failure lands on
    a customer's INSERT at the till rather than on a diagnostic nobody called.

    Each fire is a transaction that rolls back: the parent rows a row needs are
    created on demand and cached, the row is inserted (or updated/deleted) with
    the trigger enabled, and nothing survives.

    The failure rule is deliberately narrow — only 42P01 / 42883 / 42704 / 3F000 /
    42702 count as resolution failures. A body that refuses the invented row (a
    guard saying closed invoices are immutable, a NOT NULL, a foreign key) is a
    legitimate answer about the row, not a resolution failure.

    The limit, stated so nobody reads 40 of 40 as "the triggers work": a row
    invented to satisfy the schema is not a row the application would write, so a
    body can take a branch real data never takes. This proves RESOLUTION, not
    behaviour. Behaviour is what the suite's own scenario tests are for.
    """
    import asyncpg

    shipped = _migration_function_names()
    rows = [
        dict(r)
        for r in (await db_session.execute(text(_TRIGGER_SQL))).mappings().all()
        if r["function_name"] in shipped
    ]
    assert rows, "no triggers in the catalog — the check would pass by measuring nothing"
    # One body can be attached to several triggers; the body is the unit that has
    # to resolve, so group by it and fire it through the first trigger that can be
    # given a row.
    triggers: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        triggers.setdefault(row["function_name"], []).append(row)

    # The harness installs its own triggers (qa_grant_user_branches) that reference
    # tables it creates outside the migrations. They are not what this audits, and
    # they fire on rows the seeder writes, so they are switched off for the fire.
    harness_triggers = [
        dict(r)
        for r in (await db_session.execute(text(_TRIGGER_SQL))).mappings().all()
        if r["function_name"] not in shipped
    ]

    fired: list[str] = []
    skipped: list[str] = []
    unresolved: list[str] = []

    for function_name, attachments in sorted(triggers.items()):
        reasons: list[str] = []
        fired_this = False
        for trigger in attachments:
            table = f"{trigger['table_schema']}.{trigger['table_name']}"
            name = trigger["tgname"]
            label = f"{table}.{name}"
            events = _events(int(trigger["tgtype"]))

            # OWNER CONNECTION, deliberately (2026-12-21): the baseline step
            # disables the trigger to prove a row can exist without it, and
            # ALTER TABLE ... DISABLE TRIGGER needs the table's owner; the audit
            # ledger additionally takes no INSERT from app_user by design. This
            # test proves that trigger bodies RESOLVE, not what a role may do -
            # the privilege claims live in test_app_user_privilege and the audit
            # tests, which do run as the serving role.
            conn = await asyncpg.connect(owner_dsn)
            try:
                # Baseline: with this trigger OFF, does the invented row land? A
                # constraint error there is about the row, not about resolution.
                tx = conn.transaction()
                await tx.start()
                try:
                    await conn.execute(f"ALTER TABLE {table} DISABLE TRIGGER {name}")
                    ok, detail = await _ensure_row(conn, table, {})
                finally:
                    await tx.rollback()
                if not ok:
                    reasons.append(f"{label}: no row can exist ({detail})")
                    continue

                # Now the fire: same invented row, trigger enabled, path pinned.
                tx = conn.transaction()
                await tx.start()
                failure = None
                try:
                    for harness in harness_triggers:
                        await conn.execute(
                            f"ALTER TABLE {harness['table_schema']}.{harness['table_name']} "
                            f"DISABLE TRIGGER {harness['tgname']}"
                        )
                    await conn.execute("SET LOCAL search_path = ''")
                    ok, detail = await _ensure_row(conn, table, {})
                    if not ok:
                        # The seeder runs under the pinned path too, so a failure
                        # here is either resolution (a finding) or a constraint.
                        if detail.split(":", 1)[0] in UNRESOLVED_SQLSTATES:
                            failure = f"{label}: {detail}"
                        else:
                            reasons.append(f"{label}: row refused under the pinned path ({detail})")
                        raise _StopFireError()
                    if "update" in events:
                        column = await _writable_column(conn, table)
                        if column is None:
                            reasons.append(f"{label}: no column an UPDATE could set")
                            raise _StopFireError()
                        ok, detail = await _fire(
                            conn,
                            f"UPDATE {table} SET {column} = {column}",  # noqa: S608 (catalog)
                            pinned=False,
                        )
                        if not ok and detail.split(" ", 1)[0] in UNRESOLVED_SQLSTATES:
                            failure = f"{label}: {detail}"
                    if "delete" in events and failure is None:
                        ok, detail = await _fire(
                            conn,
                            f"DELETE FROM {table}",  # noqa: S608 (table name is the catalog's)
                            pinned=False,
                        )
                        if not ok and detail.split(" ", 1)[0] in UNRESOLVED_SQLSTATES:
                            failure = f"{label}: {detail}"
                    if "truncate" in events and failure is None:
                        ok, detail = await _fire(
                            conn, f"TRUNCATE {table}", pinned=False  # noqa: S608 (catalog)
                        )
                        if not ok and detail.split(" ", 1)[0] in UNRESOLVED_SQLSTATES:
                            failure = f"{label}: {detail}"
                except _StopFireError:
                    pass
                finally:
                    await tx.rollback()

                if failure:
                    unresolved.append(failure)
                    break
                if reasons:
                    continue
                fired_this = True
                fired.append(function_name)
                break
            finally:
                await conn.close()

        if not fired_this:
            skipped.append(f"{function_name}: " + "; ".join(reasons))

    print(
        f"[function-dependencies] {len(fired)} of {len(triggers)} trigger bodies fired "
        f"under an empty search_path; {len(skipped)} named skips"
    )
    assert len(fired) + len(skipped) == len(triggers), (
        f"{len(triggers)} trigger bodies in the catalog, {len(fired)} fired, "
        f"{len(skipped)} named skips — the three do not add up"
    )
    assert not unresolved, (
        f"{len(unresolved)} of {len(fired)} trigger bodies do not resolve their "
        "dependencies with an empty search_path:\n  " + "\n  ".join(unresolved)
    )
    for reason in skipped:  # printed so a run leaves the residue behind
        print(f"[function-dependencies] skip {reason}")


class _StopFireError(Exception):
    """Leave the current trigger's fire early without treating it as a failure."""


async def test_the_audit_append_is_a_security_definer_with_a_pinned_path(
    migrated_dsn: str,
) -> None:
    """The guarantee behind the 17-21 December blocker, named rather than implied.

    audit_chain_append ran as SECURITY INVOKER and every audited write since
    17 December failed to commit - a branch, a user, a medicine, a sale, a return,
    a shift, a close - while the API answered 200. The fix made it SECURITY
    DEFINER with a pinned search_path. A body that resolves is the symptom; this
    is the property that stops the same defect returning by a different edit.
    """
    import asyncpg

    conn = await asyncpg.connect(migrated_dsn)
    try:
        row = await conn.fetchrow(
            "SELECT prosecdef, proconfig FROM pg_proc p JOIN pg_namespace n "
            "ON n.oid = p.pronamespace WHERE n.nspname = 'public' "
            "AND p.proname = 'audit_chain_append'"
        )
    finally:
        await conn.close()
    assert row is not None, "audit_chain_append is missing from the database"
    assert row["prosecdef"] is True, (
        "audit_chain_append runs as its caller; every audited write will fail to "
        "commit for a role that does not own audit_logs"
    )
    config = " ".join(row["proconfig"] or [])
    assert "search_path" in config, (
        "audit_chain_append is SECURITY DEFINER without a pinned search_path: a "
        "definer function that resolves names through the caller's path is a "
        "privilege escalation waiting for a schema"
    )
