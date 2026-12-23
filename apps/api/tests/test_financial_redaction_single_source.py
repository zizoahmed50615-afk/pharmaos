"""B21 / decision D15ب — the financial-redaction rule has exactly ONE home.

The rule ("who may see margin and cost") is the permission `reports.financial`.
Two copies drift, and the day they disagree the narrower copy hides a field the
wider one still ships. This test fails when a second copy reappears.

WHAT THE GUARD CATCHES — each shape has a probe in `test_probe_*` below, so
deleting the detection fails a test rather than quietly widening the hole:

  A. the permission code spelled out as one literal, anywhere in the
     repository's non-test code (only financial_redaction.py, the shared RBAC
     matrix and the seed it generates may contain it);
  B. the code assembled by `+` chains ("reports." + "financial");
  C. the code assembled by `join([...])` ('.'.join(["reports", "financial"])),
     with '.', '' or '_' as the separator;
  D. the code split into a prefix and a suffix, in one file or in two
     different files ("reports." in one module, `_FIN_PREFIX + "financial"` in
     another);
  E. a function that builds a mapping by keeping or dropping another mapping's
     keys against a literal key set (Python via ast; TypeScript via the
     filter-over-Object.keys/entries shape);
  F. a second SAFE_*_KEYS / ALLOWED_*_KEYS allowlist.

WHAT IT DOES NOT CATCH — do not read the guard as broader than this:

  * prose: documentation and comments may name the rule (they cannot execute);
  * tests: a fixture that spells a literal is not a leak;
  * data files: JSON/YAML/CSV copies of the rule (a role matrix, a policy
    document) are not scanned;
  * a duplicate written in a language or shape outside the two detectors above
    (a SQL view that CASEs on the role, a shell script that greps a role list);
  * a redaction that RENAMES the permission to a new code with the same meaning
    — nothing static can tell that two codes mean the same thing;
  * client display logic that decides visibility from a role name without
    naming the permission at all;
  * a translation key that contains the code ('perm.reports.financial'): a
    label a person reads, not a comparison, a filter or a condition. The
    detector removes exactly that shape and nothing wider.

The scan walks the whole repository (installer/, tools/ and any future script
included), because a duplicate rule is just as leaky when it lives outside the
two app directories. The same caught/not-caught list is in
services/financial_redaction.py so the module and its guard cannot drift.
"""

from __future__ import annotations

import ast
import io
import pathlib
import re
import tokenize

import pytest

from pharmaos_api.services import financial_redaction, mobile_read

REPO = pathlib.Path(__file__).resolve().parents[3]

# Where the code string is allowed to be spelled out.
PERMISSION_DEFINITION_SITES = {
    "apps/api/src/pharmaos_api/services/financial_redaction.py",
    "packages/shared/src/permissions.ts",  # the RBAC matrix (code-defined source)
    "packages/db/seeds/rbac_seed.sql",  # generated FROM permissions.ts
}

CODE_SUFFIXES = {".py", ".ts", ".tsx", ".mjs", ".js", ".cjs", ".sql", ".ps1", ".sh", ".bat"}
SKIP_DIRS = {
    "node_modules",
    "__pycache__",
    ".next",
    ".venv",
    "venv",
    "dist",
    "build",
    ".git",
    ".turbo",
    ".husky",
    "site-packages",
    "tests",  # tests legitimately spell literals; a rule copy there is not a leak
}
JOIN_SEPARATORS = (".", "", "_", "-", " ")
MIN_FRAGMENT = 3


# ---------------------------------------------------------------------------
# detectors — pure functions over (relative path, text) so the probes below can
# feed them synthetic sources without writing into the repository
# ---------------------------------------------------------------------------
def _string_literals(text: str) -> list[str]:
    return [m.group(2) for m in re.finditer(r"""(['"])((?:\\.|(?!\1)[^\\])*)\1""", text)]


def _without_prose(rel: str, text: str) -> str:
    """The file with its comments and docstrings removed, for shape A only.

    THIS FILE'S OWN CONTRACT SAYS PROSE IS NOT CAUGHT - "documentation and comments may
    name the rule (they cannot execute)" - and the check used to scan raw text, so a
    comment in routers/reports.py that explained a redaction ("a caller without
    reports.financial sees no margin") was reported as a second copy of the rule. A rule
    stated in a comment is documentation; a rule in a comparison, a filter or a condition
    is a copy. Only the second is a defect, and only the second is left after this.

    Python is tokenized, so a '#' inside a string literal is not mistaken for a comment,
    and docstrings are dropped by their line range. TypeScript has // and /* */ removed.
    """
    if not rel.endswith(".py"):
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        return re.sub(r"//[^\n]*", "", text)
    try:
        tree = ast.parse(text)
        doc_ranges: list[tuple[int, int]] = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                body = getattr(node, "body", [])
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    doc_ranges.append((body[0].lineno, body[0].end_lineno or body[0].lineno))
        pieces: list[str] = []
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE):
                continue
            if token.type == tokenize.STRING and any(
                start <= token.start[0] <= end for start, end in doc_ranges
            ):
                continue
            pieces.append(token.string)
        return "\n".join(pieces)
    except (SyntaxError, tokenize.TokenError):  # pragma: no cover - a file we cannot parse
        return text


def _literal_offenders(files: list[tuple[str, str]]) -> list[str]:
    """A: the permission code as one literal in executable code, outside its definition sites.

    A code that is part of a translation key (`'perm.{code}'`) is a LABEL: it
    exists so a person can read the permission, and no branch can be taken on it. A code in
    a comparison, a filter or a condition is a RULE, and a rule belongs in the one module.
    The label occurrences are removed before the check rather than the file being exempted,
    so the rule stays general: a dictionary that starts deciding something with the code
    still fails.
    """
    code = financial_redaction.FINANCIAL_PERMISSION
    label = f"perm.{code}"
    return [
        rel
        for rel, text in files
        if rel not in PERMISSION_DEFINITION_SITES
        and code in _without_prose(rel, text).replace(label, "")
    ]


def _assembly_offenders(files: list[tuple[str, str]]) -> list[str]:
    """B, C, D: the permission code rebuilt at runtime."""
    code = financial_redaction.FINANCIAL_PERMISSION
    offenders: list[str] = []
    prefixes: list[tuple[str, str]] = []
    suffixes: list[tuple[str, str]] = []

    for rel, text in files:
        if rel in PERMISSION_DEFINITION_SITES:
            continue
        # B: "reports." + "financial" (any spacing, any number of pieces)
        for chain in re.finditer(r"""(['"][^'"\n]*['"]\s*\+\s*)+['"][^'"\n]*['"]""", text):
            if code in "".join(_string_literals(chain.group(0))):
                offenders.append(f"{rel}: + chain {' + '.join(_string_literals(chain.group(0)))}")
        # C: '.'.join(["reports", "financial"]) / SEP.join([...])
        for m in re.finditer(r"\.join\(\s*\[([^\]]*)\]\s*\)", text):
            parts = _string_literals(m.group(1))
            if len(parts) >= 2 and any(sep.join(parts) == code for sep in JOIN_SEPARATORS):
                offenders.append(f"{rel}: join([{', '.join(parts)}])")
        # D: a literal that is a proper prefix or suffix of the code
        for literal in set(_string_literals(text)):
            if MIN_FRAGMENT <= len(literal) < len(code):
                if code.startswith(literal):
                    prefixes.append((rel, literal))
                if code.endswith(literal):
                    suffixes.append((rel, literal))

    for pre_rel, pre in prefixes:
        for suf_rel, suf in suffixes:
            if pre + suf == code:
                offenders.append(f"split fragments: {pre!r} ({pre_rel}) + {suf!r} ({suf_rel})")
    return offenders


#: THE SUBJECT OF THE RULE. Shape E used to fire on the MECHANISM alone - a function that keeps or
#: drops another mapping's keys against a literal set - and that made it fire on
#: apps/web/scripts/check-i18n.mjs, which filters translation dictionary keys. A guard that reports
#: the i18n gate as a second copy of the money rule is wrong about the subject, and the fix is not
#: a file allowance (an allowance list grows and is never audited) or a language scope (a second
#: redaction filter written in the web layer is exactly what the rule exists to catch).
#:
#: So a literal key set only counts as the rule's shape when it names money or personal data. The
#: words come from the code rather than from a guess: the money fields the inventory router blanks
#: (inventory.py: _COST_FIELDS - purchase_price, cost, margin, value, total_value, sellable_value,
#: locked_value, expired_value) and the identifiers financial_redaction's own docstring names.
MONEY_OR_PERSONAL_WORDS = (
    "cost",
    "price",
    "margin",
    "value",
    "amount",
    "total",
    "subtotal",
    "profit",
    "discount",
    "tax",
    "salary",
    "wage",
    "balance",
    "debit",
    "credit",
    "iban",
    "account",
    "phone",
    "mobile",
    "email",
    "national",
    "passport",
    "card",
)


#: The other half of the subject: a key set whose NAME says it is an allowlist or a redaction -
#: SAFE_PARAM_KEYS, _SAFE_FIELDS, FIN_KEYS - is the rule even when the keys themselves are not
#: money words, because a deny-by-default allowlist names what may pass, not what is hidden. The
#: real redact_params is exactly that shape: its allowlist holds rule_key, severity, status.
_REDACTION_NAME = re.compile(
    r"(redact|safe|allow|money|financial|cost|margin|price|hide|mask)", re.IGNORECASE
)


def _looks_financial(keys: list[str] | tuple[str, ...] | set[str]) -> bool:
    """Whether a literal key set names something the financial rule is about.

    A filter over translation keys, status names or column headings is not a second copy of the
    redaction rule however much it looks like one mechanically.
    """
    return any(word in str(key).lower() for key in keys for word in MONEY_OR_PERSONAL_WORDS)


def _python_filtering_functions(text: str) -> list[str]:
    """E (Python): functions that build a mapping by keeping/dropping another
    mapping's keys against a literal set of key names.

    A bare `x in ALLOWED_STATUSES` validation is not that shape, and neither is
    an allowlist WRITE loop (`for k, v in fields.items(): if k in _EDITABLE:
    setattr(model, k, v)`) — the filter has to produce a filtered copy.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - a broken file is another test's problem
        return []

    def _literal_collection(value: ast.AST) -> list[str]:
        """`{...}`, `[...]`, `(...)` and the frozenset()/set()/tuple() wrappers."""
        if isinstance(value, ast.Call) and value.args:
            return _literal_collection(value.args[0])
        if isinstance(value, (ast.Set, ast.List, ast.Tuple)):
            return [
                e.value
                for e in value.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            ]
        return []

    def literal_key_sets(node: ast.AST) -> set[str]:
        names: set[str] = set()
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Assign):
                continue
            values = _literal_collection(sub.value)
            if len(values) < 3:
                continue
            targets = [t.id for t in sub.targets if isinstance(t, ast.Name)]
            if _looks_financial(values) or any(_REDACTION_NAME.search(t) for t in targets):
                names.update(targets)
        return names

    module_sets = literal_key_sets(tree)
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        key_sets = module_sets | literal_key_sets(node)
        if not key_sets:
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.DictComp):
                iterates = any(
                    isinstance(g.iter, ast.Call)
                    and isinstance(g.iter.func, ast.Attribute)
                    and g.iter.func.attr in {"items", "keys"}
                    for g in sub.generators
                )
            elif isinstance(sub, ast.For):
                if any(
                    isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name)
                    and n.func.id == "setattr"
                    for n in ast.walk(sub)
                ):
                    continue
                iterates = (
                    isinstance(sub.iter, ast.Call)
                    and isinstance(sub.iter.func, ast.Attribute)
                    and sub.iter.func.attr in {"items", "keys"}
                )
            else:
                continue
            membership = any(
                isinstance(n, ast.Compare)
                and any(isinstance(op, (ast.In, ast.NotIn)) for op in n.ops)
                and any(isinstance(c, ast.Name) and c.id in key_sets for c in n.comparators)
                for n in ast.walk(sub)
            )
            if iterates and membership:
                hits.append(node.name)
                break
    return hits


def _ts_literal_key_sets(text: str) -> set[str]:
    """The NAMES bound to a literal key set in this file: an array of >= 3 string
    literals, or a Set built from one."""
    names: set[str] = set()
    for m in re.finditer(r"(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*\[([^\]\n]*)\]", text):
        literals = _string_literals(m.group(2))
        if len(literals) >= 3 and (
            _looks_financial(literals) or _REDACTION_NAME.search(m.group(1))
        ):
            names.add(m.group(1))
    for m in re.finditer(
        r"(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*new\s+Set\(\s*\[([^\]\n]*)\]", text
    ):
        literals = _string_literals(m.group(2))
        if len(literals) >= 2 and (
            _looks_financial(literals) or _REDACTION_NAME.search(m.group(1))
        ):
            names.add(m.group(1))
    return names


def _ts_filtering_functions(text: str) -> list[str]:
    """E (TypeScript): a membership filter over a mapping's KEYS against a
    LITERAL key set.

    The set has to be the literal one. A filter whose membership test runs
    against a set that came from the server - "which of these fields does the
    coverage view report as missing" - is display logic over data, not a second
    copy of the rule, and treating it as one makes the guard fire on any file
    that happens to contain a list of strings. Iterating entries to sum or
    validate values is not this shape either; dropping or blanking fields whose
    key is in a written-down set is.
    """
    names = _ts_literal_key_sets(text)
    if not names:
        return []
    literal = "|".join(sorted(re.escape(n) for n in names))
    key_filters = [
        rf"\.filter\(\s*\(\s*\[\s*\w+\s*\]\s*\)\s*=>\s*!?\s*(?:{literal})\s*"
        r"(\.includes|\.has)\(",
        rf"Object\.keys\([^)]*\)\s*\.filter\(\s*\(?\w*\)?\s*=>\s*!?\s*(?:{literal})\s*"
        r"(\.includes|\.has)\(",
        rf"for\s*\(\s*const\s+\w+\s+of\s+(?:{literal})\s*\)",
        r"Object\.fromEntries\([\s\S]{0,200}\.filter\(\s*\(\s*\[\s*\w+\s*\]\s*\)\s*=>",
    ]
    if any(re.search(p, text) for p in key_filters):
        return ["<key filter over mapping keys>"]
    return []


def _allowlist_offenders(files: list[tuple[str, str]]) -> list[str]:
    """F: a second deny-by-default key allowlist."""
    return [
        rel
        for rel, text in files
        if re.search(r"^_?SAFE_[A-Z_]*KEYS\s*=|^_?ALLOWED_[A-Z_]*KEYS\s*=", text, re.M)
    ]


def _shape_offenders(files: list[tuple[str, str]]) -> list[str]:
    """E: redaction-shaped functions, by suffix."""
    offenders: list[str] = []
    for rel, text in files:
        if rel in PERMISSION_DEFINITION_SITES:
            continue
        suffix = pathlib.Path(rel).suffix
        if suffix == ".py":
            found = _python_filtering_functions(text)
        elif suffix in {".ts", ".tsx", ".mjs", ".js", ".cjs"}:
            found = _ts_filtering_functions(text)
        else:
            found = []
        offenders.extend(f"{rel}: {name}" for name in found)
    return offenders


# ---------------------------------------------------------------------------
# the repository scan
# ---------------------------------------------------------------------------
#: A test file cannot break the redaction rule: the rule is about what the API
#: sends to a client, and a test that spells a literal or filters a mapping is
#: the thing that CHECKS the rule. The docstring above has said so since it was
#: written ("tests: a fixture that spells a literal is not a leak"), but the walk
#: did not implement it, so the scan fired on
#: apps/web/src/lib/i18n-error-codes.test.ts - a web test that filters a mapping
#: of translation keys - and reported it as a second redaction rule. A guard that
#: fires on the tests that check it is a guard that will be switched off.
#:
#: The fix is this carve-out, not narrowing the scan to apps/api: the walk is
#: deliberately repository-wide because a duplicate rule is just as leaky in
#: installer/ or tools/, and that reason still holds.
_TEST_PATH = re.compile(r"(^|/)(tests?|__tests__)/|\.(test|spec)\.[cm]?[jt]sx?$")


def _is_test_file(rel: str) -> bool:
    return bool(_TEST_PATH.search(rel))


#: A MIGRATION IS HISTORY, NOT A SECOND SOURCE OF TRUTH.
#:
#: An applied migration must never change, so it cannot read a constant that might later be renamed,
#: and a permission name spelled inside one is a fact about the moment it ran rather than a copy of
#: the rule. Excluding them from shape A is therefore not an exemption: it is replaced by a check of
#: the direction that can actually drift - `test_every_permission_named_in_a_migration_still_exists`
#: below fails when a migration names a permission the catalogue no longer has, which is a real
#: finding, while a migration naming a permission that exists is history working correctly.
MIGRATION_HISTORY_DIR = "supabase/migrations"


def _is_migration_history(rel: str) -> bool:
    return rel.startswith(MIGRATION_HISTORY_DIR + "/")


def _code_files() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for path in REPO.rglob("*"):
        if path.suffix not in CODE_SUFFIXES or not path.is_file():
            continue
        rel = path.relative_to(REPO)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if _is_migration_history(rel.as_posix()):
            continue
        if _is_test_file(rel.as_posix()):
            continue
        out.append((rel.as_posix(), path.read_text(encoding="utf-8", errors="ignore")))
    return out


def test_probe_a_label_key_is_a_label_and_a_comparison_is_a_rule() -> None:
    """The label carve-out is exactly as wide as it claims: a dictionary key
    passes, the same code inside a condition still fails."""
    assert _literal_offenders([("web/i18n.ts", "'perm.reports.financial': 'x'")]) == []
    assert _literal_offenders([("web/x.ts", "if (perms.has('reports.financial')) {}")]) == [
        "web/x.ts"
    ]


def test_probe_a_literal_key_set_filter_is_a_rule_and_a_payload_filter_is_not() -> None:
    """The TypeScript detector is only as wide as the shape it names: a filter
    against a set written down in the file is a second rule, a filter against a
    set that came from the server is display logic."""
    literal = """
const SAFE_FIELDS = ['a', 'b', 'c'];
const kept = Object.entries(row).filter(([k]) => SAFE_FIELDS.includes(k));
"""
    payload = """
const STATES = ['verified', 'own', 'partial', 'conflict', 'placeholder'];
const shown = Object.entries(row).filter(([k]) => !missing.has(codeOf(k)));
"""
    assert _ts_filtering_functions(literal) == ["<key filter over mapping keys>"]
    assert _ts_filtering_functions(payload) == []


def test_a_comment_naming_the_rule_is_not_a_second_copy() -> None:
    """Prose may name the rule; only executable code can be a second copy of it.

    This is the probe for the exemption the module's own docstring promises, so the day
    someone widens the check back to raw text, this fails instead of a comment in
    routers/reports.py failing for saying what the redaction does.
    """
    code = financial_redaction.FINANCIAL_PERMISSION
    prose = (
        f'"""A caller without {code} sees no margin."""\n'
        f"# {code} gates the cost columns\n"
        "x = 1\n"
    )
    assert _literal_offenders([("apps/api/src/example.py", prose)]) == []
    executable = f'if holds("{code}"):\n    pass\n'
    assert _literal_offenders([("apps/api/src/example.py", executable)]) == [
        "apps/api/src/example.py"
    ]


def test_permission_code_is_declared_in_one_place() -> None:
    offenders = _literal_offenders(_code_files())
    assert offenders == [], (
        "the financial-visibility rule is spelled out somewhere other than its "
        "single definition site; import FINANCIAL_PERMISSION from "
        "services/financial_redaction.py (API) or canSeeFinancial / "
        f"FINANCIAL_PERMISSION from @pharmaos/shared (client): {offenders}"
    )


def test_permission_code_is_not_assembled_at_runtime() -> None:
    offenders = _assembly_offenders(_code_files())
    assert offenders == [], f"the permission code is rebuilt at runtime: {offenders}"


def test_no_second_redaction_shaped_function() -> None:
    offenders = _shape_offenders(_code_files())
    assert offenders == [], (
        "a function that filters fields/params against a literal key set reappeared — "
        "that is the shape of the redaction rule, so it belongs in "
        f"services/financial_redaction.py only: {offenders}"
    )


# ---------------------------------------------------------------------------
# E's SUBJECT: a shape only counts when it names money or personal data
# ---------------------------------------------------------------------------
def test_probe_e_money_keys_in_python_are_caught() -> None:
    """The rule still fires on the shape it exists for."""
    text = (
        "MONEY = {'cost', 'margin', 'purchase_price'}\n"
        "def strip_money(row):\n"
        "    return {k: v for k, v in row.items() if k in MONEY}\n"
    )
    assert _python_filtering_functions(text) == ["strip_money"]


def test_probe_e_money_keys_in_typescript_are_caught() -> None:
    text = (
        "const MONEY_KEYS = ['cost', 'margin', 'sellable_value'];\n"
        "export function strip(row: Record<string, unknown>) {\n"
        "  return Object.keys(row).filter((k) => !MONEY_KEYS.includes(k));\n"
        "}\n"
    )
    assert _ts_filtering_functions(text) == ["<key filter over mapping keys>"]


def test_probe_e_translation_keys_are_not_the_rule() -> None:
    """The i18n gate filters dictionary keys, which is not money. It reported as a duplicate."""
    text = (
        "const REQUIRED = ['common.save', 'common.cancel', 'pos.pay'];\n"
        "const missing = Object.keys(dict).filter((k) => !REQUIRED.includes(k));\n"
    )
    assert _ts_filtering_functions(text) == []
    i18n = pathlib.Path(REPO / "apps/web/scripts/check-i18n.mjs")
    if i18n.is_file():
        assert (
            _ts_filtering_functions(i18n.read_text(encoding="utf-8")) == []
        ), "the i18n gate was reported as a second copy of the financial redaction rule"


def test_probe_e_a_neutral_key_set_is_neither() -> None:
    """The boundary, written down: a filter over keys that are neither money nor i18n is not the
    rule either. It is not a leak of margin data, and calling it one is how a guard loses trust."""
    text = (
        "COLUMNS = ['name', 'batch', 'expiry_date']\n"
        "def visible(row):\n"
        "    return {k: v for k, v in row.items() if k in COLUMNS}\n"
    )
    assert _python_filtering_functions(text) == []


def test_allowlist_is_defined_once() -> None:
    assert _allowlist_offenders(_code_files()) == [
        "apps/api/src/pharmaos_api/services/financial_redaction.py"
    ], "the redaction allowlist must exist in exactly one module"


def test_mobile_channel_uses_the_shared_function() -> None:
    assert mobile_read.redact_params is financial_redaction.redact_params
    assert not hasattr(
        mobile_read, "SAFE_PARAM_KEYS"
    ), "mobile_read kept a private copy of the allowlist"


# ---------------------------------------------------------------------------
# probes — one per caught shape. Deleting a detector turns one of these red.
# ---------------------------------------------------------------------------
def test_probe_a_plain_literal_is_caught() -> None:
    files = [
        (
            "apps/api/src/pharmaos_api/services/money_redaction.py",
            'PERM = "reports.financial"\n',
        )
    ]
    assert _literal_offenders(files) == ["apps/api/src/pharmaos_api/services/money_redaction.py"]


def test_probe_b_plus_chain_is_caught() -> None:
    files = [("apps/api/src/x.py", 'FIN = "reports." + "financial"\n')]
    assert _assembly_offenders(files), "a + chain spelling the code must be caught"


def test_probe_c_join_assembly_is_caught() -> None:
    files = [("apps/api/src/y.py", '_FIN_PERM = ".".join(["reports", "financial"])\n')]
    assert _assembly_offenders(files), "a join([...]) spelling the code must be caught"


def test_probe_d_split_fragments_in_one_file_are_caught() -> None:
    files = [("apps/api/src/z.py", '_FIN_PREFIX = "reports."\nFIN = _FIN_PREFIX + "financial"\n')]
    assert _assembly_offenders(files), "a prefix/suffix pair in one file must be caught"


def test_probe_d_split_fragments_across_files_are_caught() -> None:
    files = [
        ("apps/api/src/prefix.py", '_FIN_PREFIX = "reports."\n'),
        ("apps/api/src/suffix.py", 'FIN = _FIN_PREFIX + "financial"\n'),
    ]
    assert _assembly_offenders(files), "a prefix/suffix pair split across files must be caught"


def test_probe_e_python_redaction_shape_is_caught() -> None:
    source = (
        "from typing import Any\n"
        "_SAFE_PARAM_KEYS = frozenset({'rule_key', 'severity', 'status'})\n"
        "def _redact_params(params: dict[str, Any] | None, *, can_see: bool) -> dict[str, Any]:\n"
        "    if not params or can_see:\n"
        "        return params or {}\n"
        "    return {k: v for k, v in params.items() if k in _SAFE_PARAM_KEYS}\n"
    )
    assert _python_filtering_functions(source) == ["_redact_params"]


def test_probe_e_typescript_redaction_shape_is_caught() -> None:
    source = (
        "const FIN_KEYS = ['cost', 'margin', 'purchase_price'];\n"
        "export const visible = (row: Record<string, unknown>) =>\n"
        "  Object.fromEntries(Object.entries(row).filter(([k]) => FIN_KEYS.includes(k)));\n"
    )
    assert _ts_filtering_functions(source), "the TS key-filter shape must be caught"


def test_probe_e_validation_and_write_loops_are_not_flagged() -> None:
    validation = (
        "_STATUSES = ('active', 'expired', 'quarantined')\n"
        "def check(status: str) -> bool:\n"
        "    return status in _STATUSES\n"
    )
    write_loop = (
        "_EDITABLE = ('name', 'phone', 'notes')\n"
        "def apply(model, fields):\n"
        "    for key, value in fields.items():\n"
        "        if key in _EDITABLE:\n"
        "            setattr(model, key, value)\n"
    )
    assert _python_filtering_functions(validation) == []
    assert _python_filtering_functions(write_loop) == []


# ---------------------------------------------------------------------------
# behaviour of the one function
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("can_see", "expected"),
    [
        (False, {"rule_key": "low_stock", "days_left": 3}),
        (True, {"rule_key": "low_stock", "days_left": 3, "cost": "12.50", "margin": "3.10"}),
    ],
)
def test_deny_by_default_survives_the_move(can_see: bool, expected: dict[str, object]) -> None:
    params = {"rule_key": "low_stock", "days_left": 3, "cost": "12.50", "margin": "3.10"}
    assert financial_redaction.redact_params(params, can_see_financial=can_see) == expected


def test_redact_fields_blanks_money_columns_only() -> None:
    row = {"medication": "Panadol", "purchase_price": "10.00", "margin_percent": "12.5"}
    assert financial_redaction.redact_fields(
        row, fields=("purchase_price", "margin_percent"), can_see_financial=False
    ) == {"medication": "Panadol", "purchase_price": None, "margin_percent": None}
    assert (
        financial_redaction.redact_fields(row, fields=("purchase_price",), can_see_financial=True)
        == row
    )


def _catalogue() -> set[str]:
    """Every permission code the RBAC matrix defines, from its code-defined source."""
    text = (REPO / "packages/shared/src/permissions.ts").read_text(encoding="utf-8")
    return set(re.findall(r"'([a-z_]+\.[a-z_.]+)'\s*:\s*\[", text))


#: References a migration makes to a permission that no longer exists, each with the reason it is
#: history rather than a defect. A migration cannot be edited, so the only honest options are to
#: list it here with a reason or to add a permission nothing uses - and adding a permission to
#: satisfy a dead UPDATE is how a catalogue fills with names that mean nothing.
KNOWN_VESTIGIAL_MIGRATION_PERMISSIONS: dict[str, str] = {
    "settings.license": (
        "20261222100000 marks it high-risk in an UPDATE that matches no row: the catalogue has "
        "settings.view/edit/users/roles/backup and no settings.license, and no code asks for one. "
        "The reference is vestigial, the statement is harmless, and the migration is history."
    ),
}


def test_every_permission_named_in_a_migration_still_exists() -> None:
    """The direction that CAN drift, now that migrations are out of shape A's scope.

    A migration is history: it names the permission as it was called the day it ran, and it must
    never be rewritten. What can still be wrong is that the name it uses has since been renamed or
    removed from the catalogue - a migration that grants a permission nothing defines, or a backfill
    that filters on a code the running product no longer answers. That is a real finding, and it is
    the check that replaces the one the exclusion above stopped making.
    """
    catalogue = _catalogue()
    assert catalogue, "the permission catalogue read empty - the check would pass on nothing"
    namespaces = {code.split(".")[0] for code in catalogue}
    stale: list[str] = []
    for path in sorted((REPO / MIGRATION_HISTORY_DIR).glob("*.sql")):
        rel = path.relative_to(REPO).as_posix()
        # SQL PROSE IS NOT A REFERENCE: `-- e.g. 'inventory.view' — UI translates` names a
        # permission in a comment, which cannot execute. Comments are stripped before the scan, the
        # same rule shape A applies to code.
        text = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        for match in re.finditer(r"'([a-z_]+\.[a-z_.]+)'", text):
            candidate = match.group(1)
            if candidate.split(".")[0] not in namespaces:
                continue
            # A permission REFERENCE, not merely a dotted name that happens to share a namespace:
            # `settings.license` is a setting key and `settings.changed` an audit action, and both
            # live in namespaces permissions also use. The context window is what separates them.
            window = text[max(0, match.start() - 200) : match.end() + 200].lower()
            if "permission" not in window:
                continue
            if (
                candidate not in catalogue
                and candidate not in KNOWN_VESTIGIAL_MIGRATION_PERMISSIONS
            ):
                stale.append(f"{rel}: {candidate}")
    assert not stale, (
        "a migration names a permission the catalogue does not define (renamed or removed "
        "since the migration ran - the migration cannot change, so the catalogue entry is what "
        "explaining): " + ", ".join(sorted(set(stale))[:10])
    )
