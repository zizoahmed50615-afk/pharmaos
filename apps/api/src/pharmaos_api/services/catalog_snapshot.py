#!/usr/bin/env python3
"""Fingerprint everything about a database that is not a row, and compare two of them.

The restore gate imports this module (tests/test_restore_catalog_fidelity.py) and the
CLI wraps it (apps/api/scripts/db-catalog-snapshot.py), so a comparison run by hand
and a comparison run by the suite are the same comparison.

A restore that exits 0 proves only that the dump parsed. This asks what the database
actually *is* afterwards, object by object: function bodies and their security,
volatility and parallel flags; trigger definitions and whether they are enabled;
index definitions including partial predicates and expressions; constraints and
their deferrability and validation state; sequences and their current values; table,
column and function ACLs; default privileges; extensions and the schema each lives
in; row-level security and its policies; partition bounds; comments; and the
database's own collation and encoding.

Why OIDs never appear: they are per-cluster. Every key here is a name path
(schema.object or schema.table.column), so a snapshot from one cluster can be
compared with a snapshot from another.
"""

# ruff: noqa: E501  - the catalogue SQL is written as SQL; wrapping it at 100 columns
# would make the queries harder to check than the line length is worth.

from __future__ import annotations

import argparse
import asyncio
import json
import re
from typing import Any

import asyncpg

from pharmaos_api.cli_output import say
from pharmaos_api.config import session_server_settings

# Each category maps to SQL returning two columns: a stable name-path key and a JSON
# payload of everything that is a property of that object rather than of its rows.
CATEGORIES: dict[str, str] = {
    "database": """
        SELECT 'database' AS key,
               jsonb_build_object(
                   'encoding', pg_encoding_to_char(encoding),
                   'collate', datcollate,
                   'ctype', datctype,
                   'locale_provider', datlocprovider::text,
                   'icu_locale', datlocale,
                   'acl', datacl::text,
                   'settings', (SELECT coalesce(jsonb_agg(jsonb_build_array(
                                     coalesce(r.rolname, '<all>'), s.setconfig) ORDER BY 1),
                                     '[]'::jsonb)
                                  FROM pg_db_role_setting s
                                  LEFT JOIN pg_roles r ON r.oid = s.setrole
                                 WHERE s.setdatabase IN (0, (SELECT oid FROM pg_database
                                                              WHERE datname = current_database())))
               ) AS payload
          FROM pg_database WHERE datname = current_database()
    """,
    "schemas": """
        SELECT n.nspname AS key,
               jsonb_build_object('owner', pg_get_userbyid(n.nspowner),
                                  'acl', n.nspacl::text) AS payload
          FROM pg_namespace n
         WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         ORDER BY 1
    """,
    "relations": """
        SELECT n.nspname || '.' || c.relname AS key,
               jsonb_build_object(
                   'kind', c.relkind::text,
                   'owner', pg_get_userbyid(c.relowner),
                   'acl', c.relacl::text,
                   'rls_enabled', c.relrowsecurity,
                   'rls_forced', c.relforcerowsecurity,
                   'options', c.reloptions::text,
                   'persistence', c.relpersistence::text,
                   'is_partition', c.relispartition,
                   'partition_bound', CASE WHEN c.relispartition
                        THEN pg_get_expr(c.relpartbound, c.oid) END,
                   'partition_key', CASE WHEN c.relkind = 'p'
                        THEN pg_get_partkeydef(c.oid) END,
                   'view_definition', CASE WHEN c.relkind IN ('v', 'm')
                        THEN pg_get_viewdef(c.oid, true) END,
                   'replica_identity', c.relreplident::text
               ) AS payload
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
           AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         ORDER BY 1
    """,
    "columns": """
        SELECT n.nspname || '.' || c.relname || '.' || a.attname AS key,
               jsonb_build_object(
                   'type', format_type(a.atttypid, a.atttypmod),
                   'not_null', a.attnotnull,
                   'default', pg_get_expr(d.adbin, d.adrelid),
                   'identity', a.attidentity::text,
                   'generated', a.attgenerated::text,
                   'collation', CASE WHEN a.attcollation <> 0
                        THEN (SELECT quote_ident(cn.nspname) || '.' || quote_ident(co.collname)
                                FROM pg_collation co JOIN pg_namespace cn ON cn.oid =
                                co.collnamespace
                               WHERE co.oid = a.attcollation) END,
                   'acl', a.attacl::text,
                   'storage', a.attstorage::text,
                   'compression', a.attcompression::text
               ) AS payload
          FROM pg_attribute a
          JOIN pg_class c ON c.oid = a.attrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
          LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
         WHERE a.attnum > 0 AND NOT a.attisdropped
           AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
           AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         ORDER BY 1
    """,
    "constraints": """
        SELECT n.nspname || '.' || coalesce(c.relname, '') || '.' || con.conname AS key,
               jsonb_build_object(
                   'type', con.contype::text,
                   'definition', pg_get_constraintdef(con.oid, true),
                   'deferrable', con.condeferrable,
                   'deferred', con.condeferred,
                   'validated', con.convalidated,
                   'no_inherit', con.connoinherit,
                   'is_local', con.conislocal
               ) AS payload
          FROM pg_constraint con
          JOIN pg_namespace n ON n.oid = con.connamespace
          LEFT JOIN pg_class c ON c.oid = con.conrelid
         WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         ORDER BY 1
    """,
    "indexes": """
        SELECT n.nspname || '.' || c.relname AS key,
               jsonb_build_object(
                   'definition', pg_get_indexdef(i.indexrelid),
                   'options', io.reloptions::text,
                   'valid', i.indisvalid,
                   'ready', i.indisready,
                   'clustered', i.indisclustered,
                   'replica_identity', i.indisreplident,
                   'tablespace', coalesce(ts.spcname, '')
               ) AS payload
          FROM pg_index i
          JOIN pg_class c ON c.oid = i.indexrelid
          JOIN pg_class t ON t.oid = i.indrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
          JOIN pg_class io ON io.oid = i.indexrelid
          LEFT JOIN pg_tablespace ts ON ts.oid = c.reltablespace
         WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         ORDER BY 1
    """,
    "triggers": """
        SELECT n.nspname || '.' || c.relname || '.' || t.tgname AS key,
               jsonb_build_object(
                   'definition', pg_get_triggerdef(t.oid, true),
                   'enabled', t.tgenabled::text,
                   'internal', t.tgisinternal,
                   'constraint_oid_is_set', t.tgconstraint <> 0
               ) AS payload
          FROM pg_trigger t
          JOIN pg_class c ON c.oid = t.tgrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
           AND NOT t.tgisinternal
         ORDER BY 1
    """,
    "fk_triggers": """
        SELECT n.nspname || '.' || c.relname AS key,
               jsonb_build_object('internal_trigger_count', count(*)) AS payload
          FROM pg_trigger t
          JOIN pg_class c ON c.oid = t.tgrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE t.tgisinternal
           AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         GROUP BY 1
         ORDER BY 1
    """,
    "functions": """
        SELECT n.nspname || '.' || p.proname || '(' || pg_get_function_identity_arguments(p.oid) ||
        ')' AS key,
               jsonb_build_object(
                   'kind', p.prokind::text,
                   'language', l.lanname,
                   'returns', pg_get_function_result(p.oid),
                   'security_definer', p.prosecdef,
                   'leakproof', p.proleakproof,
                   'volatility', p.provolatile::text,
                   'parallel', p.proparallel::text,
                   'strict', p.proisstrict,
                   'cost', p.procost,
                   'rows', p.prorows,
                   'config', p.proconfig::text,
                   'acl', p.proacl::text,
                   'owner', pg_get_userbyid(p.proowner),
                   'definition', CASE WHEN p.prokind = 'f' THEN pg_get_functiondef(p.oid) END
               ) AS payload
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid = p.pronamespace
          JOIN pg_language l ON l.oid = p.prolang
         WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         ORDER BY 1
    """,
    "sequences": """
        SELECT n.nspname || '.' || c.relname AS key,
               jsonb_build_object(
                   'type', format_type(s.seqtypid, NULL),
                   'start', s.seqstart,
                   'increment', s.seqincrement,
                   'min', s.seqmin,
                   'max', s.seqmax,
                   'cache', s.seqcache,
                   'cycle', s.seqcycle,
                   'owner_table', CASE WHEN d.refobjid <> 0
                        THEN (SELECT quote_ident(dn.nspname) || '.' || quote_ident(dc.relname) ||
                        '.' || a.attname
                                FROM pg_class dc JOIN pg_namespace dn ON dn.oid = dc.relnamespace
                                JOIN pg_attribute a ON a.attrelid = dc.oid AND a.attnum =
                                d.refobjsubid
                               WHERE dc.oid = d.refobjid) END,
                   'last_value', (SELECT last_value FROM pg_sequences ps
                                   WHERE ps.schemaname = n.nspname AND ps.sequencename = c.relname),
                   'is_called', (SELECT ps.last_value IS NOT NULL FROM pg_sequences ps
                                  WHERE ps.schemaname = n.nspname AND ps.sequencename = c.relname)
               ) AS payload
          FROM pg_sequence s
          JOIN pg_class c ON c.oid = s.seqrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
          LEFT JOIN pg_depend d ON d.objid = s.seqrelid AND d.deptype IN ('a', 'i')
         WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
         ORDER BY 1
    """,
    "default_acl": """
        SELECT coalesce(r.rolname, '<all>') || '.' || coalesce(n.nspname, '<all>') || '.' ||
        d.defaclobjtype::text AS key,
               jsonb_build_object('acl', d.defaclacl::text) AS payload
          FROM pg_default_acl d
          LEFT JOIN pg_roles r ON r.oid = d.defaclrole
          LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
         ORDER BY 1
    """,
    "extensions": """
        SELECT e.extname AS key,
               jsonb_build_object('version', e.extversion,
                                  'schema', n.nspname,
                                  'relocatable', e.extrelocatable) AS payload
          FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
         ORDER BY 1
    """,
    "policies": """
        SELECT n.nspname || '.' || c.relname || '.' || p.polname AS key,
               jsonb_build_object(
                   'permissive', p.polpermissive,
                   'command', p.polcmd::text,
                   'roles', (SELECT coalesce(jsonb_agg(coalesce(r.rolname, 'public') ORDER BY 1),
                   '[]'::jsonb)
                               FROM unnest(p.polroles) AS pr(role_oid)
                               LEFT JOIN pg_roles r ON r.oid = pr.role_oid),
                   'using', pg_get_expr(p.polqual, p.polrelid),
                   'with_check', pg_get_expr(p.polwithcheck, p.polrelid)
               ) AS payload
          FROM pg_policy p
          JOIN pg_class c ON c.oid = p.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         ORDER BY 1
    """,
    "types": """
        SELECT n.nspname || '.' || t.typname AS key,
               jsonb_build_object(
                   'kind', t.typtype::text,
                   'base_type', CASE WHEN t.typtype = 'd' THEN format_type(t.typbasetype,
                   t.typtypmod) END,
                   'not_null', CASE WHEN t.typtype = 'd' THEN t.typnotnull END,
                   'default', CASE WHEN t.typtype = 'd' THEN t.typdefault END,
                   'enum_labels', (SELECT coalesce(jsonb_agg(e.enumlabel ORDER BY e.enumsortorder),
                   '[]'::jsonb)
                                     FROM pg_enum e WHERE e.enumtypid = t.oid),
                   'owner', pg_get_userbyid(t.typowner),
                   'acl', t.typacl::text
               ) AS payload
          FROM pg_type t
          JOIN pg_namespace n ON n.oid = t.typnamespace
          LEFT JOIN pg_class c ON c.oid = t.typrelid
         WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
           AND (t.typtype IN ('e', 'd') OR (t.typtype = 'c' AND c.relkind = 'c'))
         ORDER BY 1
    """,
    "statistics": """
        SELECT n.nspname || '.' || s.stxname AS key,
               jsonb_build_object('definition', pg_get_statisticsobjdef(s.oid)) AS payload
          FROM pg_statistic_ext s JOIN pg_namespace n ON n.oid = s.stxnamespace
         WHERE n.nspname NOT LIKE 'pg\\_%'
         ORDER BY 1
    """,
    "comments": """
        SELECT 'relation:' || n.nspname || '.' || c.relname AS key,
               jsonb_build_object('comment', d.description) AS payload
          FROM pg_description d
          JOIN pg_class c ON c.oid = d.objoid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE d.classoid = 'pg_class'::regclass AND d.objsubid = 0
        UNION ALL
        SELECT 'column:' || n.nspname || '.' || c.relname || '.' || a.attname,
               jsonb_build_object('comment', d.description)
          FROM pg_description d
          JOIN pg_class c ON c.oid = d.objoid
          JOIN pg_namespace n ON n.oid = c.relnamespace
          JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = d.objsubid
         WHERE d.classoid = 'pg_class'::regclass AND d.objsubid > 0
        UNION ALL
        SELECT 'function:' || n.nspname || '.' || p.proname || '('
               || pg_get_function_identity_arguments(p.oid) || ')',
               jsonb_build_object('comment', d.description)
          FROM pg_description d
          JOIN pg_proc p ON p.oid = d.objoid
          JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE d.classoid = 'pg_proc'::regclass
        UNION ALL
        SELECT 'constraint:' || n.nspname || '.' || con.conname,
               jsonb_build_object('comment', d.description)
          FROM pg_description d
          JOIN pg_constraint con ON con.oid = d.objoid
          JOIN pg_namespace n ON n.oid = con.connamespace
         WHERE d.classoid = 'pg_constraint'::regclass
        UNION ALL
        SELECT 'type:' || n.nspname || '.' || t.typname,
               jsonb_build_object('comment', d.description)
          FROM pg_description d
          JOIN pg_type t ON t.oid = d.objoid
          JOIN pg_namespace n ON n.oid = t.typnamespace
         WHERE d.classoid = 'pg_type'::regclass
        UNION ALL
        SELECT 'trigger:' || n.nspname || '.' || c.relname || '.' || t.tgname,
               jsonb_build_object('comment', d.description)
          FROM pg_description d
          JOIN pg_trigger t ON t.oid = d.objoid
          JOIN pg_class c ON c.oid = t.tgrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE d.classoid = 'pg_trigger'::regclass
        UNION ALL
        SELECT 'policy:' || n.nspname || '.' || c.relname || '.' || p.polname,
               jsonb_build_object('comment', d.description)
          FROM pg_description d
          JOIN pg_policy p ON p.oid = d.objoid
          JOIN pg_class c ON c.oid = p.polrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE d.classoid = 'pg_policy'::regclass
        UNION ALL
        SELECT 'schema:' || n.nspname, jsonb_build_object('comment', d.description)
          FROM pg_description d
          JOIN pg_namespace n ON n.oid = d.objoid
         WHERE d.classoid = 'pg_namespace'::regclass
         ORDER BY 1
    """,
}


async def snapshot(dsn: str) -> dict[str, dict[str, Any]]:
    conn = await asyncpg.connect(dsn, server_settings=session_server_settings())
    try:
        result: dict[str, dict[str, Any]] = {}
        for category, sql in CATEGORIES.items():
            rows = await conn.fetch(sql)
            result[category] = {r["key"]: json.loads(r["payload"]) for r in rows}
        return result
    finally:
        await conn.close()


_CAST_NOISE = re.compile(r"::(?:text|character varying)(?:\[\])?")
_WHITESPACE = re.compile(r"\s+")
# A parenthesised single literal or column name carries no precedence: `('draft')` and `'draft'`
# are the same expression, and a dump/restore is free to add the parentheses. Collapsing them is
# safe in a way that stripping parentheses in general is not - `a AND (b OR c)` and `a AND b OR c`
# differ by precedence, and a normaliser that made those equal would hide a real change.
_REDUNDANT_PARENS = re.compile(r"\(\s*('[^']*'|[a-z_][a-z0-9_.]*)\s*\)", re.IGNORECASE)
#: `((x))` and `(x)` are the same grouping; a dump is free to add a layer.
_DOUBLE_PARENS = re.compile(r"\(\(([^()]*)\)\)")


def normalise(definition: str) -> str:
    """Strip the cast annotations and whitespace a re-parse is free to add.

    pg_dump writes a constraint or a partial index back from its stored expression,
    and the re-parse annotates the same expression with explicit ::text casts
    ('x'::character varying::text where the source said 'x'::character varying
    inside an ARRAY[...]::text[]). The tree is the same tree. Comparing the
    normalised text separates that from a real change of behaviour.
    """
    # Order matters twice here. The casts come off before the parentheses are collapsed, because
    # `((ARRAY[...])::text[])` hides a parenthesis pair inside a cast and the collapse would stop
    # at the first `)`. And the whitespace goes LAST, because once it is gone an expression like
    # `(b OR c)` reads as a single identifier to any pattern that matches one token - collapsing
    # that would make `a AND (b OR c)` equal to `a AND b OR c`, which is a real change hidden.
    text = _CAST_NOISE.sub("", definition or "")
    text = _REDUNDANT_PARENS.sub(r"\1", text)
    while True:
        collapsed = _DOUBLE_PARENS.sub(r"(\1)", text)
        if collapsed == text:
            break
        text = collapsed
    return _WHITESPACE.sub("", text)


def compare(before: dict, after: dict) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    differences: dict[str, list[str]] = {}
    cosmetic: dict[str, list[str]] = {}
    for category in sorted(set(before) | set(after)):
        left = before.get(category, {})
        right = after.get(category, {})
        lines: list[str] = []
        soft: list[str] = []
        for key in sorted(set(left) | set(right)):
            if key not in right:
                lines.append(f"only in the source: {key}")
            elif key not in left:
                lines.append(f"only in the restore: {key}")
            elif left[key] != right[key]:
                changed = [f for f in left[key] if left[key].get(f) != right[key].get(f)]
                for field in changed:
                    source_value = left[key].get(field)
                    restored_value = right[key].get(field)
                    if (
                        isinstance(source_value, str)
                        and isinstance(restored_value, str)
                        and normalise(source_value) == normalise(restored_value)
                    ):
                        soft.append(f"{key} :: {field} (cast annotation only)")
                        continue
                    lines.append(
                        f"{key} :: {field}: source={json.dumps(source_value)[:400]} "
                        f"restored={json.dumps(restored_value)[:400]}"
                    )
        if lines:
            differences[category] = lines
        if soft:
            cosmetic[category] = soft
    return differences, cosmetic


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("dsn", nargs="?", help="database to fingerprint")
    ap.add_argument("out", nargs="?", help="write the fingerprint here")
    ap.add_argument("--compare", nargs=2, metavar=("SOURCE", "RESTORED"))
    ap.add_argument("--verbose", action="store_true", help="print every differing field")
    ap.add_argument("--limit", type=int, default=40, help="differences printed per category")
    args = ap.parse_args(argv)

    if args.compare:
        with open(args.compare[0], encoding="utf-8") as handle:
            source = json.load(handle)
        with open(args.compare[1], encoding="utf-8") as handle:
            restored = json.load(handle)
        differences, cosmetic = compare(source, restored)
        counts = {c: len(source.get(c, {})) for c in source}
        say("objects compared: " + ", ".join(f"{c}={n}" for c, n in counts.items()))
        if cosmetic:
            total_soft = sum(len(v) for v in cosmetic.values())
            say(
                f"cast-annotation differences (same expression, a re-parse added ::text): {total_soft}"
            )
            if args.verbose:
                for category, lines in cosmetic.items():
                    for line in lines:
                        say(f"  [{category}] {line}")
        if not differences:
            say("RESULT: identical - no behaviour difference in any category")
            return 0
        total = sum(len(v) for v in differences.values())
        say(f"RESULT: {total} difference(s) across {len(differences)} category(ies)")
        for category, lines in differences.items():
            say(f"\n[{category}] {len(lines)} difference(s)")
            shown = lines if args.verbose else lines[: args.limit]
            for line in shown:
                say(f"  {line}")
            if len(shown) < len(lines):
                say(f"  ... {len(lines) - len(shown)} more (use --verbose)")
        return 1

    if not args.dsn or not args.out:
        ap.error("give a dsn and an output path, or --compare SOURCE RESTORED")
    taken = asyncio.run(snapshot(args.dsn))
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(taken, handle, indent=0, sort_keys=True)
    say("objects captured: " + ", ".join(f"{c}={len(v)}" for c, v in taken.items()))
    return 0


_PREDICATE_TOKEN = re.compile(
    r"\s*(?:"
    r"(?P<literal>'(?:[^']|'')*')"
    r"|(?P<number>\d+(?:\.\d+)?)"
    r"|(?P<word>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<operator>::|<>|!=|<=|>=|[=<>(),\[\]\-])"
    r")"
)

# The words a predicate may use besides column names. Anything else - a function
# call, a subquery, a cast to a schema-qualified type - is refused rather than
# guessed at, because the probe raises on a shape it cannot reason about.
_PREDICATE_WORDS = frozenset(
    {
        "ALL",
        "AND",
        "ANY",
        "ARRAY",
        "BETWEEN",
        "FALSE",
        "IN",
        "IS",
        "LIKE",
        "NOT",
        "NULL",
        "OR",
        "SIMILAR",
        "TO",
        "TRUE",
    }
)
_PREDICATE_FORBIDDEN = (";", "--", "/*", "*/", "$")


def _checked_predicate(pred: str, columns: set[str], index_key: str) -> str:
    """Return the predicate only if it is shaped like a boolean expression over columns.

    The predicate comes from `pg_get_expr`, so it is text the database stored, not text
    this program wrote. A database restored from a backup someone else produced is
    therefore untrusted input, and this function is what keeps that input from being
    pasted into a query as SQL. The accepted shape is: column names, string and numeric
    literals, the comparison and boolean operators, casts (`::type`), parentheses, and
    ARRAY/ANY/IN forms. No semicolon, comment marker, dollar quote, function call or
    subquery is accepted. A predicate outside that shape raises: refusing to probe is
    louder than probing something the allowlist never examined.
    """
    for bad in _PREDICATE_FORBIDDEN:
        if bad in pred:
            raise AssertionError(
                f"{index_key}: the predicate contains {bad!r}, which no index predicate "
                "on this schema uses - refusing to run it"
            )
    tokens: list[tuple[str, str]] = []
    position = 0
    while position < len(pred):
        match = _PREDICATE_TOKEN.match(pred, position)
        if match is None:
            if pred[position:].strip() == "":
                break
            raise AssertionError(
                f"{index_key}: the predicate has text the allowlist cannot read at "
                f"offset {position} - refusing to run it"
            )
        kind = match.lastgroup or ""
        tokens.append((kind, match.group(kind)))
        position = match.end()
    after_cast = False
    for kind, value in tokens:
        if kind == "word":
            if after_cast:
                continue  # a type name after `::`, possibly several words long
            word = value.upper()
            if word in _PREDICATE_WORDS:
                continue
            if value.lower() not in columns:
                raise AssertionError(
                    f"{index_key}: the predicate names {value!r}, which is neither a column "
                    "of the table nor an allowed word - refusing to run it"
                )
            continue
        after_cast = kind == "operator" and value == "::"
    if tokens and tokens[-1] == ("operator", "::"):
        raise AssertionError(f"{index_key}: the predicate ends in a cast with no type")
    return pred


async def probe_index_predicates(
    source_dsn: str, restored_dsn: str, index_keys: list[str]
) -> list[dict[str, object]]:
    """Do two texts of the same index predicate return the same answer per row?

    A predicate that deparses differently after a round trip is only harmless if it
    *behaves* the same. For each index this evaluates both predicate texts over a
    generated set of rows: every string literal that appears in the predicate, one
    value that matches nothing, and NULL for each column the predicate names.

    Raises rather than skipping when it cannot run - a text-only allowance whose
    probe silently stopped running is worse than no allowance at all, because it
    reads as a pass.
    """
    import itertools

    results: list[dict[str, object]] = []
    source = await asyncpg.connect(source_dsn, server_settings=session_server_settings())
    restored = await asyncpg.connect(restored_dsn, server_settings=session_server_settings())
    try:
        for index_key in index_keys:
            rows = []
            for conn in (source, restored):
                try:
                    row = await conn.fetchrow(
                        """
                        SELECT n.nspname || '.' || t.relname AS tbl,
                               pg_get_expr(i.indpred, i.indrelid) AS pred
                          FROM pg_index i
                          JOIN pg_class c ON c.oid = i.indexrelid
                          JOIN pg_class t ON t.oid = i.indrelid
                          JOIN pg_namespace n ON n.oid = t.relnamespace
                         WHERE c.oid = $1::regclass
                        """,
                        index_key,
                    )
                except Exception as exc:  # noqa: BLE001 - any failure to probe is a failure
                    raise AssertionError(
                        f"{index_key}: the predicate probe could not run ({exc}) - the "
                        "text-only allowance is unsound without it"
                    ) from exc
                if row is None:
                    raise AssertionError(f"{index_key} does not exist on both sides")
                if not row["pred"]:
                    raise AssertionError(f"{index_key} has no predicate to probe")
                rows.append(row)
            table, source_pred, restored_pred = rows[0]["tbl"], rows[0]["pred"], rows[1]["pred"]

            columns = [
                (r["attname"], r["type"])
                for r in await source.fetch(
                    """
                    SELECT a.attname, format_type(a.atttypid, a.atttypmod) AS type
                      FROM pg_attribute a
                     WHERE a.attrelid = $1::regclass AND a.attnum > 0 AND NOT a.attisdropped
                     ORDER BY a.attnum
                    """,
                    table,
                )
            ]
            known_columns = {name for name, _type in columns}
            source_pred = _checked_predicate(source_pred, known_columns, index_key)
            restored_pred = _checked_predicate(restored_pred, known_columns, index_key)
            named = set(re.findall(r"[a-z_][a-z0-9_]*", source_pred))
            literals = re.findall(r"'([^']*)'", source_pred)
            candidates: dict[str, list[str]] = {}
            types = dict(columns)
            for name, type_name in columns:
                if name not in named:
                    continue
                if type_name.startswith("character") or type_name == "text":
                    candidates[name] = sorted(
                        {f"'{v}'" for v in literals} | {"'zzz-not-a-value'"}
                    ) + ["NULL"]
                elif type_name == "boolean":
                    candidates[name] = ["true", "false", "NULL"]
                elif type_name.startswith("uuid"):
                    candidates[name] = ["gen_random_uuid()", "NULL"]
                else:
                    candidates[name] = ["NULL"]
            names = list(candidates)
            if not names:
                raise AssertionError(f"{index_key}: could not work out which columns to vary")

            combos = list(itertools.product(*(candidates[n] for n in names)))[:2000]
            probe_rows = " UNION ALL ".join(
                "SELECT "
                + ", ".join(f"{v}::{types[n]} AS {n}" for n, v in zip(names, combo, strict=True))
                for combo in combos
            )
            measured = await restored.fetchrow(
                f"""
                WITH probe AS ({probe_rows})
                SELECT count(*) AS rows,
                       count(*) FILTER (WHERE ({source_pred})) AS source_matches,
                       count(*) FILTER (WHERE ({restored_pred})) AS restored_matches,
                       count(*) FILTER (WHERE (({source_pred}) IS DISTINCT FROM ({restored_pred})))
                           AS disagree
                  FROM probe
                """  # noqa: S608 - the two predicates are the catalogue's own text, compared to each other
            )
            if measured["rows"] == 0:
                raise AssertionError(f"{index_key}: the probe generated no rows")
            results.append(
                {
                    "index": index_key,
                    "rows": measured["rows"],
                    "source_matches": measured["source_matches"],
                    "restored_matches": measured["restored_matches"],
                    "disagree": measured["disagree"],
                }
            )
    finally:
        await source.close()
        await restored.close()
    return results
