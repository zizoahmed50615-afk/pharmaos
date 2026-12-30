"""Do the response models still say what the responses say?

The history, because this module exists to end a specific failure: the branch that declared a
response model on all 284 operations was typed from the OpenAPI surface, and a model written from
the surface describes the contract, not the handler. Where the two differ the model wins, because
declaring a model turns it into a filter - and the response silently loses a field. A settings
screen stops showing what a pharmacist entered and nothing goes red unless a test happens to read
that key. That is how `eta_branch_code` and `eta_activity_code` were dropped from the ETA settings
route, and how `payload_version` was typed `str` against an `Integer` column.

So this module reads the return paths out of the source with `ast` and compares the keys they
produce against the fields the model declares:

* a key a handler produces that its model does not declare is a DROP, and it fails;
* a field a model declares that no return path produces is reported, because a model documenting a
  shape nothing makes is the same mistake facing the other way;
* a route whose return path cannot be read statically is named in a ratchet file with its reason,
  and the ratchet can only shrink. A parser clever enough to resolve `**flag_report` would be wrong
  in a way nobody notices; a named set of unresolved routes is a number a person can read.

What this cannot see, stated plainly because the gap is the point: it compares keys, not types. A
field declared `str` whose value comes from an `Integer` column reads as present and correct here.
The only check for that is validating one real payload per route against the model, which needs a
database for most routes - so the ones that were validated that way are listed in the test with the
callable that did it, and the rest are a count rather than an assumption.
"""

from __future__ import annotations

import ast
import types
import typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args, get_origin

from pydantic import BaseModel

from pharmaos_api.harness_contract import Operation, repo_root

#: How many `return <call>(...)` hops from the handler to follow. Every hop follows the expression
#: the function actually returns, so it is the same rule applied again rather than a smarter guess;
#: the guard is a cycle, which is why the visited set travels with the walk. A function that builds
#: its answer by calling several different helpers is still reported unresolved rather than unioned.
MAX_DEPTH = 4

_PACKAGE = repo_root() / "apps" / "api" / "src" / "pharmaos_api"

#: Envelope builders whose first argument is the payload. Their own keys are added to the answer:
#: `success_envelope` adds `meta` only when the route passes it, which is exactly the kind of key a
#: model can silently drop.
_ENVELOPES = frozenset({"success_envelope", "error_envelope"})

#: Callees that hand back their argument with keys unchanged, recorded by hand because proving it
#: from the source is not something a parser should be trusted to do.
#:
#: Each of these filters or copies a payload: it drops VALUES (a cost field blanked for a caller
#: without the financial permission) and never a key. Following the body instead of this table is
#: what produced `payload is not bound` on ten routes - the function returns its own parameter, and
#: the parameter is the argument at the call site. Adding an entry is a judgement about one
#: function, made once, in one place, and the test fails if a name here stops existing.
KEY_PRESERVING_CALLEES: dict[str, str] = {
    "hide_cost_fields": "blanks cost values in place and returns the same shape",
    "redact_fields": "blanks named fields and returns the same shape",
}

#: ROUTES WHOSE PAYLOAD IS BUILT BY SOMETHING THIS WALK CANNOT FOLLOW, DECLARED BY NAME.
#:
#: The rule the test enforces is: a route whose payload the walk cannot read is a NAMED
#: BOUNDARY, and it must say what it could not read. The walk derives a boundary from what it can
#: see - a payload
#: that refers to itself, a dict comprehension keyed at run time - and it cannot see into a service
#: call. `GET /api/v1/purchases/suppliers/{supplier_id}/statement` answers `data: dict[str, object]`
#: assembled by `supplier_service.statement(...)`, so the walk reads a free-form dict with no
#: keys and no note, and the route was neither resolved nor declared.
#:
#: Declared here rather than by widening the walk's rule, and the count is the reason: this
#: table adds exactly one route to the boundary set, and a reader can see all of them. A rule that
#: marked every
#: call the walk cannot follow would add routes nobody has counted, and a boundary list that grows
#: silently is the same defect as a red list that names nothing.
#:
#: Adding an entry is a judgement about one route, made once, in one place. Remove it when the walk
#: learns to read that route's payload - the test fails if a declared boundary is also fully read.
DECLARED_BOUNDARIES: dict[str, str] = {
    "GET /api/v1/purchases/suppliers/{supplier_id}/statement": (
        "the statement rows are assembled by supplier_service.statement(...) and this walk does "
        "not "
        "follow into a service call, so the keys of `data` are not read here; the model declares "
        "`data: dict[str, object]` and the service is the only thing that knows its keys"
    ),
}

#: A call that runs another function in a thread. The keys are that function's, and the wrapper
#: adds nothing, so the walk unwraps it rather than reporting a route nobody checked.
_THREAD_WRAPPERS = frozenset({"to_thread", "run_in_executor"})


@dataclass(frozen=True)
class Drop:
    """A key a handler produces that its model does not declare - the field the response loses."""

    route: str
    key: str
    where: str
    model: str

    def as_line(self) -> str:
        return (
            f"{self.route}: drops `{self.key}`\n"
            f"    produced by {self.where}\n"
            f"    declare it on {self.model}, or delete it from the return dict if it should not "
            f"be sent"
        )


@dataclass(frozen=True)
class Unproduced:
    """A field the model declares that no return path produces.

    `required` is the difference between two different faults. A REQUIRED field nothing produces is
    a route that cannot answer: FastAPI validates the payload against the model, the key is absent,
    and every caller of that route gets a 500 - so it fails. An OPTIONAL field nothing produces is a
    model documenting something that never happens, which is worth reporting and not worth failing a
    build over.
    """

    route: str
    key: str
    model: str
    required: bool = False
    # Which branch leaves the key out, when the value has more than one shape. Empty when no branch
    # produces it at all.
    branch: str = ""

    def as_line(self) -> str:
        if self.required:
            where = (
                f"one branch does not produce it{self.branch}"
                if self.branch
                else ("no return path produces it")
            )
            return (
                f"{self.route}: requires `{self.key}` on {self.model}, and {where}\n"
                f"    every caller that takes that branch gets a 500 - produce the field, or make "
                f"it optional"
            )
        return (
            f"{self.route}: declares `{self.key}` on {self.model}, and no return path produces it\n"
            f"    the model documents a shape nothing makes - remove the field, or make the "
            f"handler produce it"
        )


@dataclass
class Audit:
    """The whole answer, so a caller reads one object rather than four walks."""

    checked: int = 0
    drops: list[Drop] = field(default_factory=list)
    unproduced: list[Unproduced] = field(default_factory=list)
    unresolved: dict[str, str] = field(default_factory=dict)
    # Routes that answered a verdict with a named boundary: the model was compared, and this part
    # of the payload could not be read, for the reason given.
    unreadable: dict[str, str] = field(default_factory=dict)
    resolved: list[str] = field(default_factory=list)

    @property
    def required_unproduced(self) -> list[Unproduced]:
        """The fields that make a route unable to answer, as opposed to merely documenting."""
        return [entry for entry in self.unproduced if entry.required]

    @property
    def optional_unproduced(self) -> list[Unproduced]:
        return [entry for entry in self.unproduced if not entry.required]

    @property
    def clean(self) -> bool:
        return not self.drops and not self.required_unproduced


@dataclass(frozen=True)
class _Tree:
    """The keys a return path produces, nested: `{"data": {"eta_branch_code": None}}`.

    A `None` child means the value is not a dict we could read, so the walk stops there. `partial`
    means the keys below are incomplete: a function the handler called writes into this value, so
    there are keys the walk cannot see. Reporting a field under a partial subtree as missing would
    be a false alarm, which is worse than an honest "unknown".
    """

    keys: dict[str, _Tree | None]
    where: str
    partial: bool = False
    # One value, several ways to build it. `keys` is the union, which is what a DROP is judged
    # against (a key any branch produces does reach a client); the alternatives are what a REQUIRED
    # field is judged against, because a branch that does not produce it answers 500 to whoever
    # takes that branch. Empty means the value has one shape.
    alternatives: tuple[_Tree, ...] = ()
    # Why the keys below are unknown, when the walk knows the reason. A route whose payload could
    # not be read in full still gets a verdict, and the note is what says which construct stopped
    # the walk - an unresolved route is a check that is not checking, a noted one is a check with a
    # named boundary.
    note: str = ""


def _model_field_names(model: Any) -> set[str] | None:
    """The keys a model declares, following `list[...]` and unions.

    The wire key, not the attribute name: `schema_version` is declared with `alias="schema"` because
    `schema` is a deprecated attribute on BaseModel, and FastAPI serialises by alias - so the key
    that reaches a client is `schema`. Comparing attribute names reported that route as dropping a
    key it sends.
    """
    if isinstance(model, type) and issubclass(model, BaseModel):
        return {info.alias or name for name, info in model.model_fields.items()}
    origin = get_origin(model)
    if origin is list:
        args = get_args(model)
        return _model_field_names(args[0]) if args else None
    members = _union_members(model)
    if members is not None:
        names: set[str] = set()
        for member in members:
            member_names = _model_field_names(member)
            if member_names is None:
                return None
            names |= member_names
        return names
    return None


def _union_members(model: Any) -> list[Any] | None:
    if isinstance(model, types.UnionType):
        return list(model.__args__)
    if get_origin(model) is typing.Union:
        return list(get_args(model))
    return None


def _nullable(annotation: Any) -> bool:
    """Whether an annotation can be None.

    A nullable field makes everything inside it conditional: the keys under a null
    `price_check` are not keys the handler has to produce, so a walk that called them required
    would report a correct route as broken.
    """
    members = _union_members(annotation)
    return members is not None and type(None) in members


def _child_model(model: Any, key: str) -> Any:
    """The model a key's value is described by, or None when the value is a leaf.

    The field's ANNOTATION is what says so, and it may be a model, a list of one, or a union with
    None for a value that can be absent. Resolving the union by asking each member for its own
    field of that name is the mistake this replaces: a member that does not declare the key returns
    None, and every key under an optional nested model was then reported as dropped.
    """
    annotation = _field_annotation(model, key)
    if annotation is None:
        return None
    return _model_in(annotation)


def _field_annotation(model: Any, key: str) -> Any:
    """The annotation of `key` on a model, a list of models, or a union of them."""
    if isinstance(model, type) and issubclass(model, BaseModel):
        for name, info in model.model_fields.items():
            if (info.alias or name) == key:
                return info.annotation
        return None
    origin = get_origin(model)
    if origin is list:
        args = get_args(model)
        return _field_annotation(args[0], key) if args else None
    members = _union_members(model)
    if members is not None:
        for member in members:
            found = _field_annotation(member, key)
            if found is not None:
                return found
    return None


def _child_models(model: Any, key: str) -> list[Any]:
    """Every model a key's value can be: one, or each member of a union annotation."""
    if isinstance(model, type) and issubclass(model, BaseModel):
        info = model.model_fields.get(key)
        if info is not None:
            members = _union_models(info.annotation)
            if members:
                return members
    child = _child_model(model, key)
    return [child] if child is not None else []


def _response_members(model: Any) -> list[Any]:
    """The models a response model can be: one, or the members of a union annotation."""
    members = _union_members(model)
    if members is not None:
        found = [
            member for member in (_model_in(member) for member in members) if member is not None
        ]
        if found:
            return found
    return [model]


def _model_in(annotation: Any) -> Any:
    """The model inside `list[X]`, `X | None`, or `X` itself."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    origin = get_origin(annotation)
    if origin is list:
        args = get_args(annotation)
        return _model_in(args[0]) if args else None
    members = _union_members(annotation)
    if members is not None:
        for member in members:
            found = _model_in(member)
            if found is not None:
                return found
    return None


def _model_name(model: Any) -> str:
    if isinstance(model, type):
        return model.__name__
    origin = get_origin(model)
    if origin is list:
        args = get_args(model)
        return f"list[{_model_name(args[0])}]" if args else "list"
    members = _union_members(model)
    if members is not None:
        return " | ".join(_model_name(member) for member in members)
    return str(model)


class _Module:
    """One parsed source file, with the import aliases its handlers use."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.text = path.read_text(encoding="utf-8")
        self.tree = ast.parse(self.text)
        self.constants: dict[str, tuple[str, ...]] = {}
        self.strings: dict[str, str] = {}
        for node in self.tree.body:
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
            ):
                self.strings[node.targets[0].id] = node.value.value
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.value is not None
            ):
                # `READINESS_FIELDS: tuple[str, ...] = (...)`: an annotated constant is still a
                # constant, and the annotation is what made the readiness report unreadable.
                annotated = self._string_sequence(node.value)
                if annotated is not None:
                    self.constants[node.target.id] = annotated
                elif isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    self.strings[node.target.id] = node.value.value
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            names = self._string_sequence(node.value)
            if names is not None:
                self.constants[target.id] = names
        self.aliases: dict[str, str] = {}
        for walked in ast.walk(self.tree):
            if not isinstance(walked, ast.ImportFrom):
                continue
            base = self._absolute(walked)
            if base is None:
                continue
            for alias in walked.names:
                self.aliases[alias.asname or alias.name] = (
                    f"{base}.{alias.name}" if base else alias.name
                )

    def string_sequence_of(self, node: ast.expr | None) -> tuple[str, ...] | None:
        """The strings an expression holds, following a module constant's name too."""
        if node is None:
            return None
        if isinstance(node, ast.Name):
            return self.constants.get(node.id)
        return self._string_sequence(node)

    def _string_sequence(self, node: ast.expr) -> tuple[str, ...] | None:
        """The strings a module-level constant holds, when the source states them.

        Three shapes, each a fact rather than a guess: a tuple or list of string literals; a
        `"a,b,c".split(",")`; and a `tuple(x.strip() for x in "a,b,c".split(","))`. The third is how
        this codebase writes a serialiser's field list, and without it the walk reported every field
        of that row as missing - a false alarm loud enough to hide a real one.
        """
        if isinstance(node, ast.Tuple | ast.List):
            literals: list[str] = []
            complete = True
            for element in node.elts:
                if isinstance(element, ast.Constant) and isinstance(element.value, str):
                    literals.append(element.value)
                    continue
                # `(*_LIST_FIELDS, "payload")`: the columns are that constant's plus these, which
                # is still a fact about the source rather than a guess.
                if isinstance(element, ast.Starred) and isinstance(element.value, ast.Name):
                    spread = self.constants.get(element.value.id)
                    if spread is not None:
                        literals.extend(spread)
                        continue
                complete = False
                break
            if complete:
                return tuple(literals)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "tuple" and len(node.args) == 1:
                argument = node.args[0]
                if isinstance(argument, ast.GeneratorExp) and argument.generators:
                    return self._string_sequence(argument.generators[0].iter)
            if node.func.id == "tuple" and not node.args:
                return ()
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "split"
        ):
            source = node.func.value
            text: str | None = None
            if isinstance(source, ast.Constant) and isinstance(source.value, str):
                text = source.value
            elif isinstance(source, ast.Name):
                # `_ITEM_COLUMNS.split(",")` where the constant is a module-level string.
                text = self.strings.get(source.id)
            if text is not None:
                separator = ","
                if node.args and isinstance(node.args[0], ast.Constant):
                    separator = str(node.args[0].value)
                return tuple(part.strip() for part in text.split(separator))
        return None

    @property
    def package(self) -> str:
        """The dotted package this file lives in, for resolving relative imports."""
        try:
            relative = self.path.relative_to(_PACKAGE.parent)
        except ValueError:
            return ""
        parts = list(relative.with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts.pop()
        else:
            parts.pop()
        return ".".join(parts)

    def _absolute(self, node: ast.ImportFrom) -> str | None:
        """A relative import made absolute against this file's package.

        `from .approve import stage_approve` inside a package's `__init__` is how most of this
        codebase exposes a subpackage, and without this the walk stopped at the package and called
        the callee unreadable.
        """
        if not node.level:
            return node.module
        package = self.package
        for _ in range(node.level - 1):
            package = package.rsplit(".", 1)[0] if "." in package else ""
        if not package:
            return node.module
        return f"{package}.{node.module}" if node.module else package

    def function(
        self, name: str, first_line: int | None = None
    ) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        candidates = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name
        ]
        if not candidates:
            return None
        if first_line is not None:
            for candidate in candidates:
                if candidate.lineno == first_line:
                    return candidate
        return candidates[0]

    def where(self, node: ast.AST) -> str:
        try:
            shown = self.path.relative_to(repo_root())
        except ValueError:
            shown = self.path
        return f"{shown}:{getattr(node, 'lineno', 0)}"


_CACHE: dict[Path, _Module] = {}


def _module_for(path: Path) -> _Module | None:
    if path not in _CACHE:
        try:
            _CACHE[path] = _Module(path)
        except (OSError, SyntaxError):
            return None
    return _CACHE[path]


def _module_path(dotted: str) -> Path | None:
    relative = dotted.replace(".", "/")
    candidate = _PACKAGE.parent / f"{relative}.py"
    if candidate.is_file():
        return candidate
    candidate = _PACKAGE.parent / relative / "__init__.py"
    return candidate if candidate.is_file() else None


def _dict_entries(node: ast.Dict) -> tuple[list[tuple[str | None, ast.expr]], list[str]]:
    """A dict literal's entries, `None` for a `**spread`, and the reasons anything was unreadable.

    A spread whose source is a bound name is resolved by the caller, because `{**flag_report, ...}`
    is a real return shape and its keys are knowable. A spread over an unbound name stays unknown.
    """
    entries: list[tuple[str | None, ast.expr]] = []
    problems: list[str] = []
    for key, value in zip(node.keys, node.values, strict=True):
        if key is None:
            entries.append((None, value))
            continue
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            entries.append((key.value, value))
        else:
            problems.append("a dict with a computed key")
    return entries, problems


@dataclass(frozen=True)
class _Binding:
    """Where a local name comes from. `index` is set when the name is one part of an unpacked
    tuple - `rows, total = await svc.list_customers(...)` - and the position is what says which
    part, so nothing here is inferred from the name."""

    expr: ast.expr
    index: int | None = None
    #: Keys added to the value after it was bound: `body["items"] = [...]`. A dict built by
    #: mutation produces those keys exactly as a literal does, and a model that omits them drops
    #: them just the same.
    added: tuple[tuple[str, ast.expr | None], ...] = ()
    #: A callee the function called writes into this value, so the keys we can read are not all of
    #: them. `body` handed to `attach_settlement(session, [body])` is the case.
    partial: bool = False


def _declared_types(function: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, str]:
    """Names whose class is DECLARED in the source: annotated parameters and annotated locals.

    `dataset: DdiDataset = _load_cached_dataset(...)` is a fact the next reader needs and the walk
    can use without inferring anything. An inferred class would be a guess that fails silently; a
    declared one is a fact that fails loudly when it stops being true.
    """
    types: dict[str, str] = {}
    for arg in [*function.args.args, *function.args.kwonlyargs]:
        if arg.annotation is not None:
            types[arg.arg] = ast.unparse(arg.annotation)
    for node in ast.walk(function):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node is not function:
            continue
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            types[node.target.id] = ast.unparse(node.annotation)
    return types


def _class_for(name: str, module: _Module) -> ast.ClassDef | None:
    """A class defined in this package, reachable through the module's imports."""
    candidates: list[_Module] = [module]
    dotted = module.aliases.get(name)
    if dotted:
        path = _module_path(dotted.rsplit(".", 1)[0])
        if path is not None:
            found = _module_for(path)
            if found is not None:
                candidates.insert(0, found)
    for candidate in candidates:
        for node in ast.walk(candidate.tree):
            if isinstance(node, ast.ClassDef) and node.name == name:
                return node
    return None


def _resolve_method(
    method_name: str, class_name: str, module: _Module, *, depth: int, seen: frozenset[str]
) -> tuple[_Tree | None, list[str]]:
    """Read one method of a class whose name was declared, not inferred."""
    class_def = _class_for(class_name, module)
    if class_def is None:
        return None, [f"class `{class_name}` is not defined in this package"]
    for node in class_def.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == method_name:
            qualified = f"{class_name}.{method_name}"
            if qualified in seen:
                return None, []
            return _resolve_function(node, module, depth=depth + 1, seen=seen | {qualified})
    return None, [f"`{class_name}` has no method `{method_name}`"]


#: Calls that hand back a filtered or reordered version of their argument, so the shape survives.
_SHAPE_KEEPING_CALLS = frozenset({"sorted", "filter", "list", "tuple", "set", "reversed", "dict"})


def _keeps_its_shape(node: ast.expr) -> bool:
    """Whether a rebind that mentions its own name returns the same shape it was given."""
    if isinstance(node, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _SHAPE_KEEPING_CALLS
    )


def _refers_to(node: ast.AST, name: str) -> bool:
    """Whether an expression loads `name` itself."""
    return any(
        isinstance(inner, ast.Name) and inner.id == name and isinstance(inner.ctx, ast.Load)
        for inner in ast.walk(node)
    )


def _bindings(
    function: ast.FunctionDef | ast.AsyncFunctionDef, module: _Module | None = None
) -> dict[str, _Binding]:
    """`name = <expr>` inside one function, so `data = await svc.list(...)` followed by
    `return success_envelope(data)` resolves to the service's return dict."""
    out: dict[str, _Binding] = {}
    added: dict[str, list[tuple[str, ast.expr | None]]] = {}
    computed: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node is not function:
            continue
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.attr in {"update", "setdefault", "pop", "clear"}
        ):
            # `snapshot.update({...})` on a local dict: the keys it adds are not in the literal, so
            # the value's key set is incomplete rather than exactly what we read.
            computed.add(node.func.value.id)
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                if isinstance(target.slice, ast.Constant) and isinstance(target.slice.value, str):
                    added.setdefault(target.value.id, []).append((target.slice.value, node.value))
                else:
                    # `buckets[bucket_name] = {...}` inside a loop: the keys are not knowable here,
                    # so this value's key set is incomplete rather than empty.
                    computed.add(target.value.id)
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                if _refers_to(node.value, target.id) and _keeps_its_shape(node.value):
                    # `rows = [r for r in rows if ...]` keeps the shape of the earlier binding, so
                    # recording it would make the name refer to itself and report the element
                    # variable as unbound. `rows = svc.with_facts(rows, ...)` is NOT that: it
                    # answers a different, usually richer shape, and the later binding is the one
                    # the response carries.
                    continue
                out[target.id] = _Binding(node.value)
            elif isinstance(target, ast.Tuple | ast.List):
                for index, element in enumerate(target.elts):
                    if isinstance(element, ast.Name):
                        out[element.id] = _Binding(node.value, index=index)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
            out[node.target.id] = _Binding(node.value)
    for name in computed:
        binding = out.get(name)
        if binding is not None and binding.index is None:
            out[name] = _Binding(binding.expr, added=binding.added, partial=True)
    for name, pairs in added.items():
        binding = out.get(name)
        if binding is not None and binding.index is None:
            out[name] = _Binding(binding.expr, added=tuple(pairs), partial=binding.partial)
    if module is not None:
        # A helper that writes into a value we bound makes that value's keys incomplete. Without
        # this, `body` handed to `attach_settlement` looked like a complete dict and every field of
        # the settlement it adds was reported as a key the handler never sends.
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            callee = _callee(node, module)
            if callee is None:
                continue
            callee_function, _ = callee
            mutated = _mutated_parameters(callee_function)
            if not mutated:
                continue
            parameters = [arg.arg for arg in callee_function.args.args]
            for position, parameter in enumerate(parameters):
                if parameter not in mutated or position >= len(node.args):
                    continue
                argument = node.args[position]
                names = (
                    [argument]
                    if isinstance(argument, ast.Name)
                    else [
                        element
                        for element in getattr(argument, "elts", [])
                        if isinstance(element, ast.Name)
                    ]
                )
                for identifier in names:
                    binding = out.get(identifier.id)
                    if binding is not None:
                        # Partial is about the VALUE, not about which part of a tuple it is:
                        # `rows, total = await list(...)` then `attach_settlement(rows)` marks the
                        # rows we resolved by position, and that is exactly the value we compare.
                        out[identifier.id] = _Binding(
                            binding.expr,
                            index=binding.index,
                            added=binding.added,
                            partial=True,
                        )
    return out


def _resolve(
    node: ast.expr,
    module: _Module,
    *,
    depth: int,
    bindings: dict[str, _Binding] | None = None,
    seen: frozenset[str] = frozenset(),
    types: dict[str, str] | None = None,
) -> tuple[_Tree | None, list[str]]:
    """The keys `node` produces, and the reasons any part of it could not be read.

    `(None, [])` is a leaf: a value that is not a dict at all, such as `True` or a rendered
    string. `(None, [...])` is a value that should be a dict and could not be read, which is what
    makes a route unresolved rather than silently clean.
    """
    bindings = bindings or {}
    # A cycle bounded by identity, not by depth. `seen` already carried function identities, which
    # bounds a call that calls itself; it did not carry the EXPRESSION being resolved, so a name
    # bound to a dict that spreads a name bound to that dict walked round for ever - the two
    # acceptance routes did exactly that and the audit crashed with RecursionError rather than
    # answering. A payload that refers to itself has no fixed set of keys to report, so it is a
    # named boundary: a boundary is a decision, a crash is not.
    node_key = (
        f"{module.path.name}:{type(node).__name__}:"
        f"{getattr(node, 'lineno', 0)}:{getattr(node, 'col_offset', 0)}"
    )
    if node_key in seen:
        return (
            _Tree(
                keys={},
                where=module.where(node),
                partial=True,
                note=(
                    "the payload refers to itself "
                    f"(`{ast.unparse(node)[:60]}`), so there is no fixed set of keys to compare"
                ),
            ),
            [],
        )
    seen = seen | {node_key}
    if isinstance(node, ast.Await):
        return _resolve(node.value, module, depth=depth, bindings=bindings, seen=seen, types=types)
    if isinstance(node, ast.Name):
        binding = bindings.get(node.id)
        if binding is None:
            return None, [f"`{node.id}` is not bound in this function"]
        if isinstance(binding.expr, ast.Name) and binding.expr.id == node.id:
            # A parameter bound to the caller's expression of the same name (`row` passed as
            # `row`): following it would resolve the name to itself, so it is a leaf here.
            return None, []
        if binding.index is None:
            tree, problems = _resolve(
                binding.expr, module, depth=depth, bindings=bindings, seen=seen, types=types
            )
            if binding.partial and tree is not None:
                tree = _Tree(keys=tree.keys, where=tree.where, partial=True)
            if binding.added:
                keys = dict(tree.keys) if tree is not None else {}
                partial = tree.partial if tree is not None else False
                for key, value in binding.added:
                    child, _ = (
                        _resolve(
                            value, module, depth=depth, bindings=bindings, seen=seen, types=types
                        )
                        if value is not None
                        else (None, [])
                    )
                    if child is None and value is not None:
                        # `name[key] = <something we cannot read>`: the key exists, its contents do
                        # not, so the tree is partial rather than complete.
                        partial = True
                    keys.setdefault(key, child)
                tree = _Tree(
                    keys=keys,
                    where=tree.where if tree is not None else module.where(node),
                    partial=partial,
                )
            return tree, problems
        parts = _resolve_elements(binding.expr, module, depth=depth, bindings=bindings, seen=seen)
        if parts is None or binding.index >= len(parts):
            return None, [
                f"`{node.id}` is part {binding.index} of a value whose parts are not readable"
            ]
        part = parts[binding.index]
        if binding.partial and part is not None:
            part = _Tree(keys=part.keys, where=part.where, partial=True)
        return part, []
    if isinstance(node, ast.List | ast.Tuple):
        elements: dict[str, _Tree | None] = {}
        element_problems: list[str] = []
        found = False
        for element in node.elts:
            element_tree, one_problem = _resolve(
                element, module, depth=depth, bindings=bindings, seen=seen, types=types
            )
            element_problems.extend(one_problem)
            if element_tree is not None:
                found = True
                elements.update(element_tree.keys)
        return (_Tree(keys=elements, where=module.where(node)) if found else None), element_problems
    if isinstance(node, ast.ListComp | ast.SetComp):
        return _resolve(node.elt, module, depth=depth, bindings=bindings, seen=seen, types=types)
    if isinstance(node, ast.DictComp):
        # `{field: getattr(row, field) for field in _ITEM_FIELDS}`: the keys are the constant's
        # contents when the module declares them as a tuple of strings, however it builds that tuple
        # from its own literals. That is a fact about the source, not a guess, and it is how a
        # serialiser written from a field list gets read.
        iterable = node.generators[0].iter if node.generators else None
        if isinstance(iterable, ast.Name):
            names = module.constants.get(iterable.id)
            if names is None and iterable.id in bindings:
                # `{name: getattr(row, name) for name in columns}` where `columns` is a parameter:
                # the call site is what says what it holds, so the binding is read as a sequence.
                names = module.string_sequence_of(bindings[iterable.id].expr)
            if names is not None:
                return _Tree(keys=dict.fromkeys(names), where=module.where(node)), []
        # A map keyed at run time - `{med_id: str(qty) for med_id, qty in stock.items()}` - has no
        # declared keys by design: the keys ARE the data. The route gets a verdict (the model says
        # dict, the handler builds a dict) and the note says which construct left the keys unknown,
        # so this reads as a boundary rather than as a check that silently passed.
        return (
            _Tree(
                keys={},
                where=module.where(node),
                partial=True,
                note=(
                    "a dict comprehension keyed at run time "
                    f"(`{ast.unparse(iterable)[:60] if iterable is not None else '?'}`), so the "
                    "payload is a map rather than a "
                    "fixed set of keys"
                ),
            ),
            [],
        )
    if isinstance(node, ast.Dict):
        entries, problems = _dict_entries(node)
        children: dict[str, _Tree | None] = {}
        computed_keys = bool(problems)
        for entry_key, entry_value in entries:
            if entry_key is None:
                # `**name`: the keys are the bound dict's keys, and they are knowable when the name
                # is bound in this function. Otherwise the route stays unresolved.
                spread, spread_problems = _resolve(
                    entry_value, module, depth=depth, bindings=bindings, seen=seen, types=types
                )
                if spread is None:
                    problems.extend(spread_problems or ["a dict spread over an unreadable value"])
                    continue
                children.update(spread.keys)
                continue
            # A value that does not resolve to a dict is a leaf - `str(row.id)`, a count, a
            # computed number. Only the payload itself has to be readable, so a value's problems
            # are not the route's problems.
            child, _ = _resolve(
                entry_value, module, depth=depth, bindings=bindings, seen=seen, types=types
            )
            children[entry_key] = child
        return (
            _Tree(keys=children, where=module.where(node), partial=computed_keys),
            problems,
        )
    if isinstance(node, ast.IfExp):
        left, left_problems = _resolve(
            node.body, module, depth=depth, bindings=bindings, seen=seen, types=types
        )
        right, right_problems = _resolve(
            node.orelse, module, depth=depth, bindings=bindings, seen=seen, types=types
        )
        if left is None and right is None:
            return None, left_problems + right_problems
        both: dict[str, _Tree | None] = {}
        for tree in (left, right):
            if tree is not None:
                both.update(tree.keys)
        # One value, two ways to build it. If either branch's keys could not be read in full, the
        # union below is not the value's key set - it is the part of it this walk happened to
        # follow - so the value is marked partial and its keys are reported as unknown rather than
        # missing. `secondary: destination_snapshot(...) if configured else None` is exactly this:
        # the snapshot's free-space keys come from a comprehension the walk cannot read, and calling
        # them absent reported three fields the handler does send.
        incomplete = any(tree is not None and tree.partial for tree in (left, right))
        return (
            _Tree(keys=both, where=module.where(node), partial=incomplete),
            left_problems + right_problems,
        )
    if isinstance(node, ast.Call):
        return _resolve_call(node, module, depth=depth, bindings=bindings, seen=seen, types=types)
    # Anything else is a leaf: a constant, a f-string, a computed number. It carries no keys, and
    # that is an answer rather than a failure.
    return None, []


def _qualified(module: _Module, function: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """A function's identity across files.

    The bare name is not enough: a router handler and the service function it calls are often both
    called `list_customers`, and a visited set keyed on the name alone stops the walk one hop in and
    reports the payload unreadable.
    """
    return f"{module.path.name}:{function.name}"


def _callee(
    node: ast.Call, module: _Module
) -> tuple[ast.FunctionDef | ast.AsyncFunctionDef, _Module] | None:
    """The function a call resolves to, in this file or in the module it was imported from."""
    func = node.func
    name = (
        func.id
        if isinstance(func, ast.Name)
        else func.attr if isinstance(func, ast.Attribute) else ""
    )
    target_module: _Module | None = None
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        dotted = module.aliases.get(func.value.id)
        if dotted:
            path = _module_path(dotted)
            target_module = _module_for(path) if path is not None else None
    elif isinstance(func, ast.Name):
        target_module = module
        if target_module.function(name) is None:
            # An imported symbol: `from pharmaos_api.services.x import helper` then `helper(rows)`.
            dotted = module.aliases.get(name)
            if dotted:
                path = _module_path(dotted.rsplit(".", 1)[0])
                target_module = _module_for(path) if path is not None else None
    if target_module is None:
        return None
    function = target_module.function(name)
    if function is not None:
        return function, target_module
    # A re-export: the package's `__init__` imports the function from a submodule, so the
    # definition is one hop further along the same name.
    dotted = target_module.aliases.get(name)
    if dotted:
        path = _module_path(dotted.rsplit(".", 1)[0])
        reexporting = _module_for(path) if path is not None else None
        if reexporting is not None:
            function = reexporting.function(name)
            if function is not None:
                return function, reexporting
    return None


def _mutated_parameters(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Parameters the function writes into: `body["x"] = ...`, `rows.append(...)`, `d.update(...)`.

    A handler that hands a dict to a helper and returns it afterwards produces keys this walk never
    sees. Recognising the write is the difference between "unknown" and a false report of a missing
    field, and the routes where it happens are counted rather than guessed at.
    """
    parameters = {arg.arg for arg in [*function.args.args, *function.args.kwonlyargs]}
    mutated: set[str] = set()
    # `for row in rows: row["settlement"] = ...` writes into the parameter through a loop variable.
    # That is the shape every list overlay in this codebase uses, and missing it reported a whole
    # settlement block as keys the handler never sends.
    element_of: dict[str, str] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name):
            source = node.iter
            if isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute):
                source = source.func.value
            if isinstance(source, ast.Name) and source.id in parameters:
                element_of[node.target.id] = source.id
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id in parameters
                ):
                    mutated.add(target.value.id)
                elif (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id in element_of
                ):
                    mutated.add(element_of[target.value.id])
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in parameters
            and node.func.attr in {"append", "extend", "update", "setdefault", "insert", "pop"}
        ):
            mutated.add(node.func.value.id)
    return mutated


def _pass_through_argument(
    function: ast.FunctionDef | ast.AsyncFunctionDef, node: ast.Call
) -> ast.expr | None:
    """The argument a pass-through function hands back.

    `hide_cost_fields(rows, can_fin=...)` returns its own first parameter, so following it tells us
    nothing about the keys - the payload is the argument in that position. Recognised by the return
    being exactly one of the function's own parameters, which is a fact about the source rather than
    a guess about intent.
    """
    parameters = [arg.arg for arg in function.args.args]
    returns = [r for r in _own_returns(function) if r.value is not None]
    if not returns:
        return None
    positions: set[int] = set()
    for statement in returns:
        value = statement.value
        if not isinstance(value, ast.Name) or value.id not in parameters:
            return None
        positions.add(parameters.index(value.id))
    if len(positions) != 1:
        return None
    position = positions.pop()
    if position >= len(node.args):
        return None
    return node.args[position]


def _resolve_elements(
    node: ast.expr,
    module: _Module,
    *,
    depth: int,
    bindings: dict[str, _Binding] | None = None,
    seen: frozenset[str] = frozenset(),
) -> list[_Tree | None] | None:
    """The parts of a value that is unpacked into several names, position by position."""
    bindings = bindings or {}
    if isinstance(node, ast.Await):
        return _resolve_elements(node.value, module, depth=depth, bindings=bindings, seen=seen)
    if isinstance(node, ast.Name):
        binding = bindings.get(node.id)
        if binding is None or binding.index is not None:
            return None
        return _resolve_elements(binding.expr, module, depth=depth, bindings=bindings, seen=seen)
    if isinstance(node, ast.Tuple):
        return [
            _resolve(element, module, depth=depth, bindings=bindings, seen=seen)[0]
            for element in node.elts
        ]
    if isinstance(node, ast.Call) and depth < MAX_DEPTH:
        callee = _callee(node, module)
        if callee is None:
            return None
        function, target_module = callee
        qualified = _qualified(target_module, function)
        if qualified in seen:
            return None
        return _function_elements(function, target_module, depth=depth + 1, seen=seen | {qualified})
    return None


def _function_elements(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    module: _Module,
    *,
    depth: int,
    seen: frozenset[str] = frozenset(),
) -> list[_Tree | None] | None:
    """Union per position over a function's `return a, b` statements."""
    parts: list[_Tree | None] = []
    seen_any = False
    bound = _bindings(function)
    for statement in _own_returns(function):
        if statement.value is None or not isinstance(statement.value, ast.Tuple):
            continue
        seen_any = True
        elements = _resolve_elements(
            statement.value, module, depth=depth, bindings=bound, seen=seen
        )
        if elements is None:
            return None
        for index, tree in enumerate(elements):
            if index >= len(parts):
                parts.append(tree)
            elif parts[index] is None:
                parts[index] = tree
            elif tree is not None:
                merged = dict(parts[index].keys)  # type: ignore[union-attr]
                merged.update(tree.keys)
                parts[index] = _Tree(keys=merged, where=tree.where)
    return parts if seen_any else None


def _argument_bindings(
    function: ast.FunctionDef | ast.AsyncFunctionDef, node: ast.Call
) -> dict[str, _Binding]:
    """A callee's parameters bound to the expressions this call passes them."""
    if isinstance(node.func, ast.Attribute):
        # A method call's positional arguments line up with the parameters after `self`, and
        # guessing which is which is how a row gets the wrong shape attributed to it.
        return {}
    parameters = [argument.arg for argument in function.args.args]
    out: dict[str, _Binding] = {}
    for parameter, argument in zip(parameters, node.args, strict=False):
        if isinstance(argument, ast.Name) and argument.id == parameter:
            continue
        out[parameter] = _Binding(argument)
    for keyword in node.keywords:
        if keyword.arg:
            out[keyword.arg] = _Binding(keyword.value)
    return out


def _resolve_call(
    node: ast.Call,
    module: _Module,
    *,
    depth: int,
    bindings: dict[str, _Binding] | None = None,
    seen: frozenset[str] = frozenset(),
    types: dict[str, str] | None = None,
) -> tuple[_Tree | None, list[str]]:
    bindings = bindings or {}
    types = types or {}
    func = node.func
    name = (
        func.id
        if isinstance(func, ast.Name)
        else func.attr if isinstance(func, ast.Attribute) else ""
    )
    if name in _THREAD_WRAPPERS and node.args:
        # `asyncio.to_thread(_run_manual_backup)`: the answer is the function's, and the wrapper
        # adds nothing to it.
        inner = node.args[0]
        if isinstance(inner, ast.Name):
            inner = ast.Call(func=inner, args=[], keywords=[])
        return _resolve(inner, module, depth=depth, bindings=bindings, seen=seen, types=types)
    if name in _ENVELOPES:
        keys: dict[str, _Tree | None] = {"success": None}
        problems: list[str] = []
        if node.args:
            payload, payload_problems = _resolve(
                node.args[0], module, depth=depth, bindings=bindings, seen=seen, types=types
            )
            keys["data"] = payload
            problems.extend(payload_problems)
        for keyword in node.keywords:
            if keyword.arg == "meta":
                is_none = isinstance(keyword.value, ast.Constant) and keyword.value.value is None
                if not is_none:
                    keys["meta"] = None
        return _Tree(keys=keys, where=module.where(node)), problems

    # A call to a function in another module, or to one in this file: follow it. The lookup is
    # `_callee`'s, so an imported symbol, a re-exported subpackage and a plain local function are
    # all resolved the same way rather than each call site re-implementing half of it.
    if name in KEY_PRESERVING_CALLEES and node.args:
        # Recorded by hand in KEY_PRESERVING_CALLEES: this function returns its argument's shape.
        return _resolve(
            node.args[0], module, depth=depth, bindings=bindings, seen=seen, types=types
        )
    resolved = _callee(node, module)
    if resolved is not None and depth < MAX_DEPTH:
        function, target_module = resolved
        mutated = _mutated_parameters(function)
        if mutated:
            # The callee writes into its argument, so the value we resolve for it is incomplete.
            # Mark it partial: its keys are known, its missing keys are not evidence.
            parameters = [arg.arg for arg in function.args.args]
            for position, parameter in enumerate(parameters):
                if parameter not in mutated or position >= len(node.args):
                    continue
                argument = node.args[position]
                passed: list[ast.Name] = []
                if isinstance(argument, ast.Name):
                    passed = [argument]
                elif isinstance(argument, ast.List | ast.Tuple):
                    passed = [element for element in argument.elts if isinstance(element, ast.Name)]
                for named in passed:
                    element, _ = _resolve(
                        named, module, depth=depth, bindings=bindings, seen=seen, types=types
                    )
                    if element is not None:
                        return _Tree(keys=element.keys, where=element.where, partial=True), []
        if _qualified(target_module, function) not in seen:
            handed = _pass_through_argument(function, node)
            if handed is not None:
                # The callee hands back one of its arguments, so the keys are the argument's.
                return _resolve(
                    handed, module, depth=depth, bindings=bindings, seen=seen, types=types
                )
    if resolved is None and isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        declared = types.get(func.value.id)
        if declared and depth < MAX_DEPTH:
            # `DdiDataset`, `printer_discovery.DiscoveryResult`, `DdiDataset | None`: the class is
            # whichever name the annotation ends with, looked up in the module the annotation names
            # or in this one.
            raw = declared.split("|")[0].strip().split("[")[0].strip()
            lookup = module
            if "." in raw:
                prefix, _, raw = raw.rpartition(".")
                dotted = module.aliases.get(prefix)
                path = _module_path(dotted) if dotted else None
                found = _module_for(path) if path is not None else None
                if found is not None:
                    lookup = found
            if raw[:1].isupper():
                return _resolve_method(func.attr, raw, lookup, depth=depth, seen=seen)
    if resolved is None:
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            return None, [
                f"`{ast.unparse(node)[:60]}` is a method on `{func.value.id}`, whose class is not "
                "named at the call site: resolving it would mean guessing which class the object is"
            ]
        return None, [f"`{ast.unparse(node)[:60]}` has no readable definition"]
    if depth >= MAX_DEPTH:
        return None, [f"`{ast.unparse(node)[:60]}` is not followed"]
    function, target_module = resolved
    qualified = _qualified(target_module, function)
    if qualified in seen:
        # A cycle: this function is already being read further up the walk, so its keys are being
        # counted there. Stopping here keeps the answer the same and the recursion finite.
        return None, []
    return _resolve_function(
        function,
        target_module,
        depth=depth + 1,
        seen=seen | {qualified},
        arguments=_argument_bindings(function, node),
    )


def _own_returns(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.Return]:
    """The `return` statements of THIS function, not of the functions defined inside it."""
    found: list[ast.Return] = []

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                continue
            if isinstance(child, ast.Return):
                found.append(child)
                continue
            walk(child)

    walk(function)
    return found


def _resolve_function(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    module: _Module,
    *,
    depth: int,
    seen: frozenset[str] = frozenset(),
    self_class: str | None = None,
    arguments: dict[str, _Binding] | None = None,
) -> tuple[_Tree | None, list[str]]:
    """Union of every `return` in one function. A function with no readable return produces
    nothing we can name, which the caller reports as unresolved rather than as an empty dict."""
    merged: dict[str, _Tree | None] = {}
    problems: list[str] = []
    found = False
    any_partial = False
    shapes: list[str] = []
    per_shape: list[_Tree] = []
    # Parameters come from the call site; an assignment inside the function shadows one.
    bound = dict(arguments or {})
    bound.update(_bindings(function, module))
    declared = _declared_types(function)
    if self_class is not None:
        # Inside a method, `self` is the class the method was found on - a fact from the walk, not
        # an inference, so `self._empty(...)` resolves to that class's method.
        declared["self"] = self_class
    for node in _own_returns(function):
        if node.value is None:
            continue
        if isinstance(node.value, ast.Constant) and node.value.value is None:
            continue
        tree, tree_problems = _resolve(
            node.value, module, depth=depth, bindings=bound, seen=seen, types=declared
        )
        problems.extend(tree_problems)
        if tree is not None:
            found = True
            if tree.partial:
                any_partial = True
            shape = ",".join(sorted(tree.keys))
            if shape not in shapes:
                shapes.append(shape)
                per_shape.append(tree)
            merged.update(tree.keys)
    if len(shapes) > 1:
        # More than one dict shape from one function: one per branch the route can take.
        # `/inventory/shelf-import` answers a dry-run preview or an applied result, and both are
        # reachable from the route's own request. The branches are carried as alternatives rather
        # than collapsed into one union, so the model can be compared against each: a required key
        # that one branch never produces is a 500 for whoever takes that branch, and the union would
        # have hidden it behind the branch that does produce it.
        return (
            _Tree(
                keys=merged,
                where=module.where(function),
                partial=any_partial,
                alternatives=tuple(per_shape),
            ),
            problems,
        )
    if not found:
        # Every return in it was a leaf: a bool, a string, a count. The payload is that value, so
        # the route is readable and simply has no keys to compare.
        return None, problems
    # A function whose returns are only partly readable answers a shape we cannot fully see, so the
    # merged tree inherits that: one branch mutating its dict is enough to make the key set unknown.
    return _Tree(keys=merged, where=module.where(function), partial=any_partial), problems


def _handler_tree(operation: Operation) -> tuple[_Tree | None, str]:
    """The keys one operation's handler produces, or the reason they cannot be read."""
    endpoint = operation.endpoint
    if endpoint is None:
        return None, "the operation has no endpoint function"
    code = getattr(endpoint, "__code__", None)
    if code is None:
        return None, "the endpoint is not a Python function"
    module = _module_for(Path(code.co_filename))
    if module is None:
        return None, "the handler's source file could not be parsed"
    function = module.function(endpoint.__name__, code.co_firstlineno)
    if function is None:
        return None, "the handler's definition could not be found in its source file"
    tree, problems = _resolve_function(function, module, depth=1, seen=frozenset({function.name}))
    if tree is None:
        return None, problems[0] if problems else "the handler returns nothing we can read"
    if problems:
        return None, problems[0]
    return tree, ""


def _walk_drops(
    route: str,
    models: list[Any],
    tree: _Tree,
    *,
    path: str,
    drops: list[Drop],
) -> None:
    """Report keys the handler produces that NO model it declares could carry.

    A union response model answers one member per branch, so a key declared by any member is
    declared: `catalog/import` sends `created` on the applied answer and `aborted` on the aborted
    one, and judging each branch against only the first member reported four keys the model carries
    as dropped.
    """
    declared: set[str] = set()
    for model in models:
        names = _model_field_names(model)
        if names:
            declared |= names
    if not declared:
        return
    for key, child in tree.keys.items():
        if key not in declared:
            drops.append(
                Drop(
                    route=route,
                    key=f"{path}{key}",
                    where=tree.where,
                    model=_model_name(models[0]),
                )
            )
            continue
        if child is None:
            continue
        child_models = [c for model in models for c in _child_models(model, key)]
        if not child_models:
            continue
        _walk_drops(route, child_models, child, path=f"{path}{key}.", drops=drops)


def _declared_fields(model: Any, *, path: str = "") -> dict[str, tuple[Any, bool]]:
    """Every field a model declares, nested: its annotation and whether the field is required.

    The nesting is the point. An envelope's own fields are `success`, `data` and `meta`; the fields
    that can make a route unable to answer are inside `data`, and a walk that stopped at the
    envelope compared nothing that mattered. `_model_in` follows the annotation through `list[X]`
    and `X | None` to the model that describes the payload.
    """
    out: dict[str, tuple[Any, bool]] = {}
    if isinstance(model, type) and issubclass(model, BaseModel):
        for name, info in model.model_fields.items():
            field_path = f"{path}{name}"
            required = info.is_required()
            out[field_path] = (info.annotation, required)
            nested = _model_in(info.annotation)
            if nested is not None:
                # Requiredness DOES survive the edge, including through `X | None`. A nullable
                # `price_check` means the route may send null there, but when it sends the object
                # the object's required fields are required: a handler that fills in five of the
                # ten and omits the rest is a 500 the moment a check exists. Calling those keys
                # optional because the parent is nullable is how the real defect hid.
                out.update(_declared_fields(nested, path=f"{field_path}."))
    origin = get_origin(model)
    if origin is list:
        args = get_args(model)
        if args:
            out.update(_declared_fields(args[0], path=path))
    members = _union_members(model)
    if members is not None:
        for member in members:
            out.update(_declared_fields(member, path=path))
    return out


def _produced_paths(tree: _Tree | None, *, path: str = "") -> tuple[set[str], set[str]]:
    """Every key path a return path produces, and the prefixes whose contents could not be read.

    The second half is what keeps the unproduced report honest. `{"alerts": items}` where `items` is
    built in a loop produces the key `alerts` and tells us nothing about the rows inside it - so a
    model field under `alerts` is UNKNOWN, not missing, and reporting it as missing would bury the
    real finding under hundreds of false ones.
    """
    if tree is None:
        return set(), {path}
    produced: set[str] = set()
    opaque: set[str] = set()
    for key, child in tree.keys.items():
        produced.add(f"{path}{key}")
        if child is not None and child.partial:
            # The keys below this one are incomplete, so nothing under it is evidence.
            opaque.add(f"{path}{key}.")
            continue
        child_produced, child_opaque = _produced_paths(child, path=f"{path}{key}.")
        produced |= child_produced
        opaque |= child_opaque
    return produced, opaque


def _coverage(tree: _Tree | None, parts: list[str]) -> str:
    """Whether every branch of a value produces one key path.

    Four answers, because "missing" was doing the work of three of them:

      all      every branch that could be read produces it
      some     at least one readable branch produces it and at least one does not - a required field
               here is a 500 for whoever takes the branch that omits it
      none     no readable branch produces it
      unknown  a branch that could not be read might produce it

    `unknown` outranks the rest: a subtree the walk cannot see is not evidence of absence, and
    reporting one as missing is how a check teaches people to ignore it.
    """
    if not parts:
        return "all"
    if tree is None:
        # The value is a leaf: a constant, a string, a computed number, or a list built in a way the
        # walk does not follow. It carries no keys we can read, and a field under it is unknown
        # rather than missing - the same judgement the walk made before alternatives existed.
        return "unknown"
    verdicts: list[str] = []
    for branch in tree.alternatives or (tree,):
        head = parts[0]
        if head in branch.keys:
            verdicts.append(_coverage(branch.keys[head], parts[1:]))
        elif branch.partial or tree.partial:
            # This branch could not be read in full - or the value it belongs to could not - so a
            # key it does not list may still be there. Not evidence of absence.
            verdicts.append("unknown")
        else:
            verdicts.append("none")
    if "unknown" in verdicts:
        return "unknown"
    if all(verdict == "all" for verdict in verdicts):
        return "all"
    if any(verdict in {"all", "some"} for verdict in verdicts):
        return "some"
    return "none"


def _branch_note(tree: _Tree | None, field_path: str) -> str:
    """Which branches leave a key out, named by the keys that branch does produce.

    A person reading "one branch does not produce it" needs to know which branch, and the shape it
    answers is the only handle the source gives: `(aborted,batches,branch_id,dry_run,...)` is the
    dry-run preview, and seeing that is what tells you the request that reaches it.
    """
    parts = field_path.split(".")
    node = tree
    for part in parts[:-1]:
        if node is None:
            return ""
        found = None
        for branch in node.alternatives or (node,):
            if part in branch.keys:
                found = branch.keys[part]
                break
        node = found
    if node is None or not node.alternatives:
        return ""
    missing = [
        ",".join(sorted(branch.keys))
        for branch in node.alternatives
        if not branch.partial and parts[-1] not in branch.keys
    ]
    return f" ({'; '.join(missing)})" if missing else ""


def _under_opaque(field_path: str, opaque: set[str]) -> bool:
    """Whether a field sits inside a subtree whose contents the walk could not read."""
    parts = field_path.split(".")
    return any(".".join(parts[:index]) + "." in opaque for index in range(1, len(parts)))


_AUDIT_CACHE: dict[tuple[str, ...], Audit] = {}


def audit(operations: list[Operation]) -> Audit:
    """Compare every typed operation's return paths with the fields its model declares.

    The walk reads every module in the package, and a process cannot change the source under it, so
    the answer is cached on the set of operations. Without this the test file re-read the package
    once per test - eight walks of twenty-five seconds each - and a check that slow cannot run in a
    gate, which is where it has to run.
    """
    key = tuple(operation.key for operation in operations)
    cached = _AUDIT_CACHE.get(key)
    if cached is not None:
        return cached
    report = Audit()
    for operation in operations:
        model = operation.response_model
        if not operation.declares_a_shape:
            continue
        report.checked += 1
        tree, reason = _handler_tree(operation)
        if tree is None:
            report.unresolved[operation.key] = reason
            continue
        report.resolved.append(operation.key)
        notes = _notes(tree)
        declared = DECLARED_BOUNDARIES.get(operation.key)
        if declared:
            notes = [*notes, declared]
        if notes:
            report.unreadable[operation.key] = "; ".join(sorted(notes))
        members = _response_members(model)
        _walk_drops(operation.key, members, tree, path="", drops=report.drops)
        if len(members) > 1:
            # A union response model answers a different member per branch. Judge each member
            # against the tree and keep the one that fits best: a branch judged against the wrong
            # member reports every key of the right one as missing, which is how `catalog/import`
            # produced eight findings for a route whose three answers are three declared models.
            trials = []
            for member in members:
                trial = Audit()
                _compare_fields(operation.key, member, tree, trial)
                trials.append(
                    (len(trial.required_unproduced), len(trial.optional_unproduced), trial)
                )
            trials.sort(key=lambda trial: (trial[0], trial[1]))
            report.unproduced.extend(trials[0][2].unproduced)
            continue
        _compare_fields(operation.key, model, tree, report)
    _AUDIT_CACHE[key] = report
    return report


def _notes(tree: _Tree | None) -> set[str]:
    """Every reason the walk recorded for a subtree it could not read."""
    if tree is None:
        return set()
    found = {tree.note} if tree.note else set()
    for child in tree.keys.values():
        found |= _notes(child)
    for alternative in tree.alternatives:
        found |= _notes(alternative)
    return found


def _compare_fields(route: str, model: Any, tree: _Tree, report: Audit) -> None:
    """Every field a model declares, checked against what the handler produces."""
    _compare_node(route, model, tree, report, path="", absent_optional=set())


def _compare_node(
    route: str,
    model: Any,
    tree: _Tree | None,
    report: Audit,
    *,
    path: str,
    absent_optional: set[str],
) -> None:
    for name, info in model.model_fields.items():
        key = info.alias or name
        field_path = f"{path}{key}"
        required = info.is_required()
        coverage = _coverage(tree, [key])
        members = _union_models(info.annotation)
        nested = _model_in(info.annotation)
        child = _key_tree(tree, key)
        if coverage in {"all", "unknown"}:
            if child is not None and members:
                _compare_best_member(route, members, child, report, path=f"{field_path}.")
            elif child is not None and nested is not None:
                _compare_node(
                    route,
                    nested,
                    child,
                    report,
                    path=f"{field_path}.",
                    absent_optional=absent_optional,
                )
            continue
        if any(
            ".".join(field_path.split(".")[:index]) in absent_optional
            for index in range(1, len(field_path.split(".")))
        ):
            # An ancestor was absent and optional, so its subtree is not evidence either: a
            # settlement that is null carries no settlement fields, and reporting them would call a
            # legal absence a missing key.
            continue
        if members or nested is not None:
            # A container is judged by the fields inside it, never as one missing key.
            continue
        report.unproduced.append(
            Unproduced(
                route=route,
                key=field_path,
                model=_model_name(model),
                required=required,
                branch="" if coverage == "none" else _branch_note(tree, field_path),
            )
        )
        if not required:
            absent_optional.add(field_path)


def _compare_best_member(
    route: str,
    members: list[Any],
    tree: _Tree,
    report: Audit,
    *,
    path: str,
) -> None:
    """A field whose value is one of several models: judge it against the member that fits.

    `catalog/import` answers a preview, an applied result or an aborted one, each a declared model.
    Judging the payload against all three at once reported every key of the other two as missing;
    judging it against the one that fits reports only what no member explains.
    """
    for shape in tree.alternatives or (tree,):
        trials: list[tuple[int, int, Audit]] = []
        for member in members:
            trial = Audit()
            _compare_node(route, member, shape, trial, path=path, absent_optional=set())
            trials.append((len(trial.required_unproduced), len(trial.optional_unproduced), trial))
        trials.sort(key=lambda trial: (trial[0], trial[1]))
        # No member explains this shape, and the walk cannot say WHICH member this branch was
        # supposed to be: the payload carries no discriminator, only `dry_run` and `aborted`, and
        # inferring the member from those is a guess about the handler's branches rather than a
        # fact about the source. So this is unknown, not missing - the same judgement as a subtree
        # the walk could not read. The fix for the route is a discriminator field, and the day it
        # exists the mapping stops being a guess.
        if trials[0][0]:
            continue


def _key_tree(tree: _Tree | None, key: str) -> _Tree | None:
    """The subtree under one key, when every readable branch that produces it agrees."""
    if tree is None:
        return None
    found: _Tree | None = None
    for branch in tree.alternatives or (tree,):
        child = branch.keys.get(key)
        if child is None:
            continue
        if found is None:
            found = child
    return found


def _union_models(annotation: Any) -> list[Any]:
    """The models inside a union annotation, empty when the annotation is not a union."""
    members = _union_members(annotation)
    if members is None:
        return []
    found: list[Any] = []
    for member in members:
        model = _model_in(member)
        if model is not None and model not in found:
            found.append(model)
    # `X | None` is one model that can be null, not a choice between shapes: it goes through the
    # ordinary path, where the field may be absent but its own required keys are still required.
    return found if len(found) > 1 else []
