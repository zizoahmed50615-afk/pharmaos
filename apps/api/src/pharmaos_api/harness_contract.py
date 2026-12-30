"""The bridge between the API's declared response shapes and the render harness.

Why this module exists, in one paragraph of history: the POS search row could not
draw a price because `/api/v1/pos/search` never sent one, and nothing failed for a
week because the route returned a plain dict - there was no contract to be wrong
against - and the harness fixture for that route carried `price`,
`scientific_name`, `on_hand` and `branch_id`, four fields the API has never sent.
The fixture was richer than the API, so the row rendered fine against invented
data and the missing price was invisible to every gate.

A hand-kept copy of the contract on the web side would be the same mistake with a
new owner. So the shape is read from the one place that cannot disagree with the
server: the OpenAPI document FastAPI generates from the response models the routes
declare. `apps/api/scripts/export-harness-contract.py` writes that shape to
`apps/web/harness/api-contract.json`, `tests/test_harness_contract.py` fails when
the file and the models drift apart, and `apps/web/src/lib/fixture-contract.test.ts`
fails when a harness fixture and the file disagree in either direction.

The other cost, and it is the one nobody thinks of: declaring a model makes it a filter. A
route that returned a plain dict passed on every key the service built, and a route with a
response model passes only the keys the model names - so a field added to a service dict
later stops reaching clients silently instead of showing up. Nothing fails, no screen goes
blank, and the field is simply gone. When you add a key to a service's return value, the
model that carries it has to grow in the same commit, and the contract artifact has to be
re-exported; the fields spelled out one by one in a model (`reports.py`'s movement types and
expiry buckets are the two places this is most likely to bite) exist so that the shape has
somewhere to be wrong against.

One rule this gate exists to keep, learned from `/api/v1/health/ready`: when a field is
permissioned, permission decides the VALUE, never the presence of the key. That route used
to answer a smaller body to a LAN caller than to a loopback one, and a client that branches
on a key's presence gets the path nobody tested wrong. Absence forces a client to branch; a
null is a value it can render. So the schema numbers there are null for a caller that may
not see them, and every key is always present.

Adding a route to ROUTES is how a route becomes guarded. The response model must be
declared on the route first, or the exported shape is an untyped object and the
exporter refuses it rather than writing a contract that says nothing.
"""

from __future__ import annotations

import ast
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args, get_origin

from fastapi.routing import APIRoute
from pydantic import BaseModel

#: Routes the render harness stubs, whose fixtures are held to the declared shape.
#:
#: Four entries: the route whose fixture invented a price the API never sent, the setup-status
#: route the shell reads its device notices from, the e-receipt readiness route the till's setup
#: notice reads, and the POS stock route the cart reads. Adding a route is the work of declaring
#: its response model - a schema plus a fixture held to it - so the list is the count of the gap:
#: 1 of 37 stubbed routes when this landed, 4 of 37 now. The other 33 are routes whose response
#: model has not been declared yet; each is a schema and a fixture, not a design decision, so the
#: number can be driven to zero.
#:
#: /api/v1/pos/stock joined last, and its reason is the whole argument for this list: the payload
#: changed from `{medication_id: "<decimal>"}` to a record per line carrying the state of the
#: figure, and the harness fixture went on serving the old map of strings with nothing red
#: anywhere. A route a screen reads with no contract is a route whose shape can change in silence.
#: It is the first `map-of-records` entry: one fixture, a field list per state, because the record
#: itself says which state it is and a single union of every field would call a correct
#: `never_counted` record wrong for having no quantity.
ROUTES: tuple[str, ...] = (
    "/api/v1/pos/search",
    "/api/v1/pos/ereceipt-readiness",
    "/api/v1/pos/stock",
    "/api/v1/system/setup-status",
)

#: Where the exported contract lives, relative to the repository root. Both the
#: exporter and the pytest that guards it resolve it from this one constant.
CONTRACT_RELATIVE_PATH = Path("apps/web/harness/api-contract.json")

#: Operations that answer with bytes instead of the ApiResponse envelope.
#:
#: A file, a CSV export, a spreadsheet or a zip has no row to declare: there is no
#: `data` field to type and the body is not JSON. Those cannot be models, so they are
#: named here ONE BY ONE with the reason, and kept off the baseline - a debt list that
#: can never reach zero stops telling anyone whether the work is done.
#:
#: Being a file response does NOT inherit this exemption. The gate compares this map
#: against the routes themselves in both directions: an operation missing from both
#: this map and the baseline fails, and an operation whose `response_class` answers a
#: non-JSON media type must be named here. So a new route that streams a file has to be
#: added deliberately, and a route that quietly stops answering JSON is caught.
#:
#: Each of these passes `response_class=` on its decorator (`pharmaos_api/responses.py`),
#: which is what makes the published schema say text/csv, xlsx or zip instead of the
#: application/json FastAPI assumed. The stocktake export published application/json
#: for a text/csv body until that was fixed, which is how this list came to exist.
FILE_RESPONSE_OPERATIONS: dict[str, str] = {
    "GET /api/v1/catalog/export": "The catalogue as an XLSX workbook (XlsxResponse).",
    "GET /api/v1/catalog/import-template": "The blank XLSX import template (XlsxResponse).",
    "GET /api/v1/reports/analytics/{report}/export": (
        "A CSV or XLSX download (CsvResponse or an XLSX Response), chosen by ?format=."
    ),
    "GET /api/v1/reports/customers/analytics/export": "A CSV download (CsvResponse).",
    "GET /api/v1/compliance/dispense-reconciliation.csv": (
        "One pharmacy day's dispense reconciliation (CsvResponse). It is OUR record, not an EDA "
        "submission format, and the file says so in its first line."
    ),
    "GET /api/v1/inventory/opening/export": (
        "The branch's opening balances as a CSV, one row per side, each with the state a reader"
        " has to see (CsvResponse). 5.14's export: the switch figures leave the product in a file"
        " an accountant can take away rather than be retyped off a screen."
    ),
    "GET /api/v1/reports/inventory/stock-level/export": "A CSV download (CsvResponse).",
    "GET /api/v1/reports/profit-loss/export": "A CSV download (CsvResponse).",
    "GET /api/v1/reports/sales/export": "A CSV download (CsvResponse).",
    "GET /api/v1/reports/suppliers/performance/export": "A CSV download (CsvResponse).",
    "GET /api/v1/reports/tax-inspection-bundle": "A zip bundle of files (ZipResponse).",
    "GET /api/v1/shortages/export.csv": "A CSV download (CsvResponse).",
    "GET /api/v1/subjects/{subject_id}/access-export": (
        "A downloadable JSON or CSV document, not the envelope: it is the thing the "
        "pharmacist hands to the person who asked for their data, so it has to be readable "
        "as it comes (a Response with its own media type and filename)."
    ),
    "GET /api/v1/stocktake/sessions/{session_id}/export.csv": (
        "A CSV download (CsvResponse). Its schema said application/json until the "
        "response class was named, because FastAPI took the `-> object` annotation."
    ),
}

#: The operations that do NOT declare a response model yet, as "METHOD /path".
#:
#: A ratchet, not an allowlist: `tests/test_response_models.py` fails when an untyped
#: operation is missing from this file (a route added without a model) and when an
#: entry is stale (a route that now declares one, or one that no longer exists).
#: Converting a route means deleting its line, so the number can only go down.
BASELINE_RELATIVE_PATH = Path("apps/api/tests/response_model_baseline.json")


def repo_root() -> Path:
    """The repository root, from this file's location (apps/api/src/pharmaos_api)."""
    return Path(__file__).resolve().parents[4]


def contract_path() -> Path:
    return repo_root() / CONTRACT_RELATIVE_PATH


def documents_a_file_body(operation: Operation) -> bool:
    """True when the route's own response class answers a non-JSON media type.

    Structural, not a guess about the source: FastAPI documents the success body from
    `response_class`, so a class carrying `text/csv` (or a spreadsheet, or a zip) is a
    file body by construction. `JSONResponse` - FastAPI's default - is not, which is why
    a route that returns `JSONResponse(...)` by hand is still an ordinary JSON route and
    still owes a model.
    """
    media = getattr(operation.response_class, "media_type", None)
    return isinstance(media, str) and "json" not in media


#: Suffixes that mark a call as building a Response object rather than a plain payload.
_RESPONSE_CALL_SUFFIXES = ("Response",)

#: Helpers that build a Response internally, so a handler calling one returns a Response too.
_RESPONSE_HELPERS: set[str] = set()


def handlers_that_build_a_response(package: Path | None = None) -> set[str]:
    """Names of route handlers whose body returns a Response object.

    WHY THIS EXISTS: FastAPI does not run response-model serialization on a handler that
    returns a `Response` instance. The value is returned as-is, so a `response_model` on such
    a route documents a shape in the OpenAPI export that nothing enforces - a declaration that
    looks like enforcement and is not. That is the same class of defect as a gate that samples
    one package and reports zero: the check is there and the thing it claims to check is not.

    Read with `ast` rather than by importing, because the answer is a property of the source:
    a handler that calls `JSONResponse(...)`, or a helper that builds one, returns a Response
    no matter what its annotation says. The walk also follows one level of local helper: a
    module-level function whose body returns a Response counts as a builder, so
    `return _no_store(payload)` is caught as well as `return JSONResponse(...)`.
    """
    root = package or (repo_root() / "apps" / "api" / "src" / "pharmaos_api")
    builders: set[str] = set()
    helper_builders: set[str] = set()
    route_handlers: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            returns_response = any(
                isinstance(inner, ast.Return)
                and isinstance(inner.value, ast.Call)
                and _call_builds_a_response(inner.value.func)
                for inner in ast.walk(node)
            )
            if returns_response:
                helper_builders.add(node.name)
                builders.add(node.name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr in {"get", "post", "put", "patch", "delete", "head"}
                ):
                    route_handlers.add(node.name)
    # A handler that returns a helper's result returns a Response too.
    for path in sorted(root.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Return)
                    and isinstance(inner.value, ast.Call)
                    and isinstance(inner.value.func, ast.Name)
                    and inner.value.func.id in helper_builders
                ):
                    builders.add(node.name)
    return builders & route_handlers


def _call_builds_a_response(func: ast.expr) -> bool:
    name = (
        func.id
        if isinstance(func, ast.Name)
        else func.attr if isinstance(func, ast.Attribute) else ""
    )
    return bool(name) and name.endswith(_RESPONSE_CALL_SUFFIXES)


def baseline_path() -> Path:
    return repo_root() / BASELINE_RELATIVE_PATH


@dataclass(frozen=True)
class Operation:
    """One HTTP operation a route serves, and the shape it declares for it."""

    method: str
    path: str
    name: str
    response_model: Any
    endpoint: Any = None
    response_class: Any = None

    @property
    def key(self) -> str:
        return f"{self.method.upper()} {self.path}"

    @property
    def declares_a_shape(self) -> bool:
        """True when the route names a Pydantic model (or a list of one).

        `response_model=dict[str, object]` reads like a declaration and describes
        nothing: every field is untyped, so a fixture held to it can still invent
        whatever it likes. Neither does a return annotation of `object` on a CSV
        download. Both count as undeclared here for the same reason a missing model
        does, which is why the health and export routes sit on the baseline.
        """
        model = self.response_model
        if model is None:
            return False
        if isinstance(model, type) and issubclass(model, BaseModel):
            return True
        if get_origin(model) is list:
            args = get_args(model)
            return bool(args) and isinstance(args[0], type) and issubclass(args[0], BaseModel)
        return False


def iter_operations(app: Any) -> list[Operation]:
    """Every HTTP operation the app serves, including the routers it included.

    FastAPI keeps an included router as a wrapper whose routes live on
    `original_router`, so a plain walk of `app.routes` sees five routes on an app that
    serves 283. The walk below is the one that sees them all, and it is the reason this
    module owns the enumeration rather than each caller writing its own.
    """
    operations: dict[str, Operation] = {}

    def walk(routes: Any) -> None:
        for route in routes:
            if isinstance(route, APIRoute):
                for method in sorted(route.methods or ()):
                    if method in ("HEAD", "OPTIONS"):
                        continue
                    operation = Operation(
                        method=method,
                        path=route.path,
                        name=route.name,
                        response_model=route.response_model,
                        endpoint=route.endpoint,
                        response_class=route.response_class,
                    )
                    operations.setdefault(operation.key, operation)
                continue
            inner = getattr(route, "routes", None)
            if inner:
                walk(inner)
            original = getattr(route, "original_router", None)
            if original is not None:
                walk(original.routes)

    walk(app.routes)
    return [operations[key] for key in sorted(operations)]


def _deref(document: dict[str, Any], node: Any) -> Any:
    """Follow local `$ref`s. Guards against a self-referential schema looping."""
    hops = 0
    while isinstance(node, dict) and "$ref" in node:
        ref = str(node["$ref"])
        prefix = "#/components/schemas/"
        if not ref.startswith(prefix):
            raise ValueError(f"cannot resolve non-local $ref {ref!r}")
        node = document["components"]["schemas"][ref[len(prefix) :]]
        hops += 1
        if hops > 20:
            raise ValueError(f"$ref chain from {ref!r} does not terminate")
    return node


def _properties(document: dict[str, Any], node: Any, path: str) -> list[str]:
    """The property names of a schema node, refusing one that declares none."""
    resolved = _deref(document, node)
    properties = resolved.get("properties")
    if not isinstance(properties, dict) or not properties:
        raise ValueError(
            f"{path}: the 200 schema declares no properties, so there is no contract "
            "to hold a fixture to. Declare a response_model on the route."
        )
    return sorted(properties)


def _variants(document: dict[str, Any], node: Any) -> dict[str, list[str]] | None:
    """Per-state field lists for a map whose values are a discriminated union of records.

    A map of records IS a shape a fixture can be held to, variant by variant: every record
    says which case it is, so the fields it may carry are known before the fixture is read.
    A map of bare scalars is not - there is no record, only a number - so it comes back None
    and stays a kind with no property list rather than being given an invented one.

    The variant key is the discriminator's own value, taken from the schema, so a new state
    added to the union shows up in the contract as a variant a fixture must then cover.
    """
    values = _deref(document, node)
    # A SCHEMA NODE CAN BE A BOOLEAN. `additionalProperties: true` and `items: false` are legal
    # JSON Schema, and a boolean has no `.get` - the exporter died on this tree at
    # `AttributeError: 'bool' object has no attribute 'get'`, which means the artifact could not be
    # regenerated at all and every "the contract matches" since then was about a file nobody could
    # rebuild. A boolean node is not a union of records, so it comes back None like any other
    # shape that is not one.
    if not isinstance(values, dict):
        return None
    union = values.get("oneOf") or values.get("anyOf")
    discriminator = (values.get("discriminator") or {}).get("propertyName")
    if not union or not discriminator:
        return None
    variants: dict[str, list[str]] = {}
    for member in union:
        resolved = _deref(document, member)
        field = (resolved.get("properties") or {}).get(discriminator)
        if not isinstance(field, dict):
            return None
        keys = field.get("const")
        if keys is None:
            keys = next(iter(field.get("enum") or []), None)
        if keys is None:
            return None
        variants[str(keys)] = _properties(document, resolved, f"{discriminator}={keys}")
    return variants or None


def _classify(
    document: dict[str, Any], body: Any, key: str
) -> tuple[str, list[str] | None, dict[str, list[str]] | None]:
    """`(kind, properties, variants)` for a shape a fixture can be held to.

    One of `properties` or `variants` is set when the payload is something a fixture can be
    checked against: a row (`object`), rows (`list`), or a map whose values are records of
    more than one kind (`map-of-records`, where `variants` says which fields each kind may
    carry). Anything else - a map of ids to quantities, a list of strings, a null - has no
    row to hold a fixture to, so it comes back as a kind with no fields at all instead of
    being given an invented set.
    """
    envelope = _deref(document, body).get("properties") or {}
    if "data" not in envelope:
        # A model that is not the ApiResponse envelope (a plain text or CSV answer
        # declared with its own model). Nothing to unwrap, so it is recorded by kind.
        return "not-an-envelope", None, None
    data = _deref(document, envelope["data"])
    if data.get("type") == "array":
        item = _deref(document, data.get("items"))
        if item.get("properties"):
            return "list", _properties(document, item, key), None
        return f"list-of-{item.get('type') or 'object'}", None, None
    if data.get("anyOf") or data.get("oneOf"):
        # A route that answers with one of two documents (a branch Z report and a
        # counter's Z are not the same document). Declared as a union on purpose, and
        # recorded by kind because a fixture can only be held to one row at a time.
        return "union", None, None
    if data.get("properties"):
        return "object", _properties(document, data, key), None
    if data.get("additionalProperties") is not None:
        variants = _variants(document, data["additionalProperties"])
        if variants is not None:
            return "map-of-records", None, variants
        return "map", None, None
    if data.get("type") is None:
        raise ValueError(
            f"{key}: the `data` field of the declared model has no schema, so the model "
            "describes nothing. Declare a model with fields, not `data: dict`."
        )
    return str(data.get("type")), None, None


def fields_of(entry: dict[str, Any]) -> dict[str, list[str]]:
    """The field lists a contract entry declares, keyed by the state they apply to.

    A row, or a list of rows, has one list under "": every record carries those fields. A
    map of records has one list per state, because the record itself says which state it
    is - and a state that declares no fields is a state nothing is held to.
    """
    if entry["kind"] == "map-of-records":
        return {state: list(fields) for state, fields in entry["variants"].items()}
    return {"": list(entry["properties"])}


def build_contract(app: Any) -> dict[str, Any]:
    """The contract artifact, built from the app's own OpenAPI document.

    The envelope is unwrapped deliberately: what a fixture has to match is the
    shape of one row (`data` for a list route), not the `success`/`meta` wrapper
    every route shares.

    Every operation that declares a response model is described. The ones whose
    `data` is not a row shape are recorded in `not_held_to_a_fixture` with the kind
    they are, so the artifact covers the whole declared surface without pretending a
    map of medication ids is a row with properties.
    """
    document = app.openapi()
    routes: dict[str, Any] = {}
    other: dict[str, str] = {}
    for operation in iter_operations(app):
        if not operation.declares_a_shape:
            continue
        entry = document["paths"][operation.path][operation.method.lower()]
        responses = entry.get("responses") or {}
        code = next((c for c in ("200", "201", "202") if c in responses), None)
        if code is None:
            other[operation.key] = "no-2xx-body"
            continue
        body = responses[code]["content"]["application/json"]["schema"]
        kind, properties, variants = _classify(document, body, operation.key)
        if properties is None and variants is None:
            other[operation.key] = kind
            continue
        if operation.path in routes:
            # Two operations on one path cannot share a fixture key; the harness
            # fixture map is keyed by path, so the second one is recorded as a kind.
            other[operation.key] = "duplicate-path"
            continue
        if variants is not None:
            # A map of records: one fixture per path, but a field list per state, so the
            # guard can check a record against the case it says it is.
            routes[operation.path] = {"kind": kind, "variants": variants}
            continue
        routes[operation.path] = {"kind": kind, "properties": properties}
    counted = {"object": 0, "list": 0, "map-of-records": 0}
    for entry in routes.values():
        counted[entry["kind"]] = counted.get(entry["kind"], 0) + 1
    return {
        "generated_by": "apps/api/scripts/export-harness-contract.py",
        # WHAT THIS FILE COMPARES, AND WHAT IT DOES NOT. A payload is recorded by the keys it
        # carries, and a payload that is itself a list by the keys of one item. A list nested
        # inside an object payload is recorded as a KEY and not as a shape, and nullability is
        # not recorded at all - so a field added to a nested item, or a field becoming nullable,
        # does not change these bytes. Written here rather than implied, because the compliance
        # lane added `context` to VerdictOut and made `detail` nullable, ran the exporter, and
        # got this file unchanged: a green that describes a payload it does not describe.
        "coverage": {
            "compared": (
                "the top-level keys of each payload; for a payload that is itself a list, "
                "the keys of one item"
            ),
            "not_compared": (
                "the keys of an item nested inside an object payload (a list property such as "
                "`verdicts`), and nullability anywhere"
            ),
            "counted": counted,
        },
        "note": (
            "Generated from the API's OpenAPI document. Do not edit: run the exporter. "
            "apps/web/src/lib/fixture-contract.test.ts holds the harness fixtures to it."
        ),
        "routes": routes,
        "not_held_to_a_fixture": other,
    }


def render(contract: dict[str, Any]) -> str:
    """The artifact's exact bytes, so the exporter and the guard agree on formatting."""
    return json.dumps(contract, indent=2, ensure_ascii=False) + "\n"
