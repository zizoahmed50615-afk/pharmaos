"""F-001 — branch isolation: ONE central authorization check.

Rule: `super_admin` is global. Every other role may only reach branches it is a
MEMBER of (table `user_branches`). The check runs as an app-level dependency
(`branch_scope_guard`) BEFORE any handler body, so it covers every read and write:

* an explicit `branch_id` (path, query, JSON body or multipart form) that is not
  the caller's -> 403 PERMISSION_DENIED;
* an entity addressed by id whose branch is not the caller's (`ENTITY_PATH_PARAMS`,
  `ENTITY_BODY_KEYS`) -> 404 NOT_FOUND, so another branch's ids are not even
  confirmed to exist.

Endpoints that roll up "all branches" when branch_id is omitted receive the
caller's allowed set through `allowed_branch_ids` (None = unrestricted/global).
`tests/test_branch_isolation.py` fails if a route that takes a branch or an entity
id is not covered by this module.
"""

import uuid
from collections.abc import Awaitable, Callable, Iterable

from fastapi import Depends, Request
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.db import get_session
from pharmaos_api.errors import ApiError, ErrorCode
from pharmaos_api.models import Branch, User, UserBranch

SUPER_ADMIN_ROLE_CODE = "super_admin"

# {path parameter name: table}. Tables are static identifiers (never user input).
ENTITY_PATH_PARAMS: dict[str, str] = {
    "batch_id": "medication_batches",
    "line_id": "stocktake_lines",
    "alert_id": "alerts",
    "po_id": "purchase_orders",
    "invoice_id": "invoices",
    "return_id": "returns",
    # PURCHASE RETURNS ARE A DIFFERENT TABLE, AND `return_id` IS NOT THEIR ID (27 Dec 2026).
    # The line above is the CUSTOMER returns table, and the purchase-return routes passed a
    # purchase_return id in a parameter of that name: the guard looked it up in `returns`, found
    # nothing, and _authorize_entities left an unresolvable id to the handler - so a branch_manager
    # of A posted B's purchase return, 200, with B's lot and payable moving, while the same user got
    # 403 on GET /inventory?branch_id=B. Keyed on the parameter NAME, so the fix is a name that
    # cannot be confused with the customer route's.
    "purchase_return_id": "purchase_returns",
    "prescription_id": "prescriptions",
    "expense_id": "expenses",
    "notification_id": "notifications",
    "shortage_id": "shortage_items",
    "customer_id": "customers",
    # A DATA SUBJECT IS SCOPED BY THE BRANCHES THAT HOLD AN ACCOUNT FOR THEM (plan 4.4, 30 Dec
    # 2026). `data_subjects` carries no branch, so the guard used to skip this id entirely and the
    # privacy routes answered any subject to anybody holding the privacy permission - a manager of
    # branch A could erase or export branch B's patient. The map below resolves the person to the
    # branches their accounts belong to; the privacy router then applies the stricter rule (ALL of
    # them, not one) because an erasure scrubs the one subject row both branches point at.
    "subject_id": "data_subjects",
    # WAVE 2 / B18 — a held cart is branch-owned like any operational row.
    "parked_id": "parked_sales",
    # First-run setup — a till belongs to the branch that owns the counter.
    "till_id": "tills",
    # Opening balances (20261218000200). Approval is the act that posts the ledger
    # entries, so a balance addressed by id has to be confined to the caller's branch
    # like any other operational row: without this line a branch manager holding
    # another branch's id could approve its opening claim and post money into books
    # they cannot see.
    "balance_id": "opening_balances",
    # Compliance: re-issuing a receipt by id. `{row_id}` appears in exactly one route in the
    # whole API (compliance.py, POST /compliance/ereceipts/{row_id}/reissue), so keying on the
    # parameter name cannot be ambiguous - and without this entry the guard never looked at the
    # id at all, so a manager scoped to one branch could re-issue another branch's receipt.
    "row_id": "ereceipt_queue",
    # The audit chain, by entry (2026-12-20). `{entry_id}` appears in one route
    # (audit.py, GET /audit/entry/{entry_id}) and answers where that entry sits in the chain.
    # It was never registered, so the guard never looked at it: a manager scoped to one branch
    # could read the position of another branch's entry. audit_logs.branch_id is nullable, and
    # a NULL (device-level) entry stays reachable here exactly as a global alert does.
    # A CLOSED ACCOUNTING PERIOD IS A BRANCH'S BOOK, AND ITS ID WAS NEVER LOOKED AT (30 Dec 2026).
    # POST /finance/periods/{period_id}/reopen read the id straight from the path and reopened
    # whatever period it named: accounting_periods.branch_id exists, so a manager scoped to branch A
    # could reopen branch B's month and every posting rule downstream follows that period. The route
    # was invisible to tests/test_branch_isolation.py because `period_id` was in neither table.
    "period_id": "accounting_periods",
    "entry_id": "audit_logs",
    # A collection reversal (20261222000500) addresses a customer_ledger_entries row.
    # `collection_id`, not `entry_id`: the name `entry_id` already belongs to the audit
    # chain, and reusing it would check the wrong table - the exact bug this map exists
    # to prevent.
    "collection_id": "customer_ledger_entries",
    # A clinical flag is branch-owned: it is recorded at a branch and the delete route addresses it
    # by id. Without this entry the guard never looked at `flag_id`, so a manager scoped to one
    # branch could delete another branch's allergy note if they held the id.
    "flag_id": "customer_clinical_flags",
    # A stock transfer has TWO branches - the sender and the receiver - and both are participants,
    # so the check answers a row for each and the guard accepts either (the many-to-many rule it
    # already applies to customer_branches). Before this, `transfer_id` was unchecked and
    # GET /transfers/{id} answered any branch's transfer to anyone holding the id.
    "transfer_id": "branch_transfers",
    # A supplier payment reversal addresses a supplier_ledger_entries row by id, and that row is
    # branch-owned: without this entry a manager holding another branch's payment id could reverse
    # it. The name is `payment_entry_id` and not `entry_id`, because `entry_id` already belongs to
    # the audit chain - reusing it would make the guard check the wrong table (20261230006000).
    "payment_entry_id": "supplier_ledger_entries",
    # A cheque is branch-owned (supplier_cheques.branch_id) and the two action routes address one by
    # id. Registered here because the tip carried them unchecked: `test_every_entity_path_id_is_
    # registered` was red on 8f98a4b, and a red guard map is the one red that makes every other
    # route's isolation claim unverified. Found by running that test, not by reading the router.
    "cheque_id": "supplier_cheques",
}
# `session_id` means a different table per router.
SESSION_ID_TABLES: dict[str, str] = {
    "/api/v1/cashier/": "cash_sessions",
    "/api/v1/stocktake/": "stocktake_sessions",
}
# {JSON body key: table} for single-id references; list-valued keys below.
ENTITY_BODY_KEYS: dict[str, str] = {
    "original_invoice_id": "invoices",
    "customer_id": "customers",
}
ENTITY_BODY_LIST_KEYS: dict[str, str] = {"ids": "shortage_items"}
_ENTITY_LIST_PATHS = ("/api/v1/shortages/",)

_ALL_TABLES = (
    set(ENTITY_PATH_PARAMS.values())
    | set(SESSION_ID_TABLES.values())
    | set(ENTITY_BODY_KEYS.values())
    | set(ENTITY_BODY_LIST_KEYS.values())
)
# Fully static statements: no SQL text is ever built from a runtime value.
_BRANCH_OF_SQL: dict[str, str] = {
    "medication_batches": "SELECT id, branch_id FROM medication_batches WHERE id = ANY(:ids)",
    "stocktake_lines": "SELECT id, branch_id FROM stocktake_lines WHERE id = ANY(:ids)",
    "alerts": "SELECT id, branch_id FROM alerts WHERE id = ANY(:ids)",
    "purchase_orders": "SELECT id, branch_id FROM purchase_orders WHERE id = ANY(:ids)",
    "invoices": "SELECT id, branch_id FROM invoices WHERE id = ANY(:ids)",
    "returns": "SELECT id, branch_id FROM returns WHERE id = ANY(:ids)",
    "purchase_returns": "SELECT id, branch_id FROM purchase_returns WHERE id = ANY(:ids)",
    "prescriptions": "SELECT id, branch_id FROM prescriptions WHERE id = ANY(:ids)",
    "expenses": "SELECT id, branch_id FROM expenses WHERE id = ANY(:ids)",
    "opening_balances": "SELECT id, branch_id FROM opening_balances WHERE id = ANY(:ids)",
    "notifications": "SELECT id, branch_id FROM notifications WHERE id = ANY(:ids)",
    "shortage_items": "SELECT id, branch_id FROM shortage_items WHERE id = ANY(:ids)",
    "cash_sessions": "SELECT id, branch_id FROM cash_sessions WHERE id = ANY(:ids)",
    "stocktake_sessions": "SELECT id, branch_id FROM stocktake_sessions WHERE id = ANY(:ids)",
    "parked_sales": "SELECT id, branch_id FROM parked_sales WHERE id = ANY(:ids)",
    "tills": "SELECT id, branch_id FROM tills WHERE id = ANY(:ids)",
    "ereceipt_queue": "SELECT id, branch_id FROM ereceipt_queue WHERE id = ANY(:ids)",
    "customers": (
        "SELECT c.id, cb.branch_id FROM customers c "
        "LEFT JOIN customer_branches cb ON cb.customer_id = c.id AND NOT cb.is_deleted "
        "WHERE c.id = ANY(:ids) AND NOT c.is_deleted"
    ),
    "customer_clinical_flags": (
        "SELECT id, branch_id FROM customer_clinical_flags WHERE id = ANY(:ids)"
    ),
    # A person, resolved to the branches that hold an account for them. LEFT JOIN, so a subject
    # whose accounts carry no membership row (plan 4.5: the owner's until a sale assigns one) still
    # resolves - as a row with no branch, which the guard treats as device-wide and the privacy
    # router then refuses to anyone but the owner.
    "data_subjects": (
        "SELECT s.id, cb.branch_id FROM data_subjects s "
        "JOIN customers c ON c.subject_id = s.id "
        "LEFT JOIN customer_branches cb ON cb.customer_id = c.id AND NOT cb.is_deleted "
        "WHERE s.id = ANY(:ids)"
    ),
    # `collection_id` was registered in ENTITY_PATH_PARAMS without an entry here, and a table with
    # no SQL is a 403 for everyone who is not global (`_authorize_entities` raises rather than
    # skipping) - so a branch manager could not reverse a collection at all. Found by walking this
    # map against the other one, not by a failing test.
    "customer_ledger_entries": (
        "SELECT id, branch_id FROM customer_ledger_entries WHERE id = ANY(:ids)"
    ),
    # `entry_id` (the audit chain) had the same half-fix as `collection_id`: registered so the guard
    # would look at it, with no statement to look it up with, so GET /audit/entry/{entry_id}
    # answered 403 to every branch-scoped user. audit_logs.branch_id is nullable and a NULL row is
    # device-wide: the guard already treats those as reachable rather than as a branch you may
    # not see.
    "audit_logs": "SELECT id, branch_id FROM audit_logs WHERE id = ANY(:ids)",
    "supplier_cheques": "SELECT id, branch_id FROM supplier_cheques WHERE id = ANY(:ids)",
    # Both ends of a transfer are its owners: a member of either may address it, and the guard's
    # intersection rule treats that as the many-to-many scope it is.
    "branch_transfers": (
        "SELECT id, branch_id FROM branch_transfers WHERE id = ANY(:ids) "
        "UNION ALL "
        "SELECT id, to_branch_id AS branch_id FROM branch_transfers WHERE id = ANY(:ids)"
    ),
    # `payment_entry_id` was registered in ENTITY_PATH_PARAMS above, and a table with no statement
    # here is a 403 for every branch-scoped user - the guard raises rather than skipping. That has
    # happened twice in this file already (`collection_id`, `entry_id`); this is the third entry
    # that would have shipped unusable without it.
    "supplier_ledger_entries": (
        "SELECT id, branch_id FROM supplier_ledger_entries WHERE id = ANY(:ids)"
    ),
    # THE FOURTH TIME, AND THIS ONE WAS MINE. `period_id` was registered in ENTITY_PATH_PARAMS above
    # with no statement here, and a table with no SQL is a 403 for every branch-scoped user - the
    # guard raises rather than skipping. On 30 Dec 2026 that turned the reopen route from one nobody
    # could branch-check into one nobody could use: both branch_isolation inventory tests,
    # test_every_registered_entity_is_a_real_table, the role sweep (branch_manager refused on a
    # route its grants cover) and test_period_screen's 422 all went red together. The registration
    # and the statement are one change, not two.
    "accounting_periods": "SELECT id, branch_id FROM accounting_periods WHERE id = ANY(:ids)",
}


def is_global(user: User) -> bool:
    return user.role is not None and user.role.code == SUPER_ADMIN_ROLE_CODE


async def accessible_branch_ids(session: AsyncSession, user: User) -> frozenset[uuid.UUID] | None:
    """None = unrestricted (super_admin); otherwise the member branch ids."""
    if is_global(user):
        return None
    rows = (
        await session.execute(
            select(UserBranch.branch_id).where(
                UserBranch.user_id == user.id, UserBranch.is_deleted.is_(False)
            )
        )
    ).scalars()
    return frozenset(rows)


async def default_branch_id(session: AsyncSession, user: User) -> uuid.UUID | None:
    """The branch a screen shows when nobody told it which one.

    A catalogue with a stock column has to answer "how many do we have HERE",
    and every screen that shows branch data needs an answer that is not
    `branches[0]` picked by accident. The rule matches the web's
    `resolveSelectedBranch`: the first branch the caller may use, by name. For a
    one-branch pharmacy - the launch scope - that is the only branch there is;
    for a second branch it is a default the screen overrides with the selector,
    not a silent guess.

    None only when the caller may reach no active branch at all, which is a
    user with no membership yet, not a normal state.
    """
    allowed = await accessible_branch_ids(session, user)
    if allowed is not None and not allowed:
        return None
    stmt = (
        select(Branch.id)
        .where(Branch.is_deleted.is_(False), Branch.is_active.is_(True))
        .order_by(Branch.name)
        .limit(1)
    )
    if allowed is not None:
        stmt = stmt.where(Branch.id.in_(allowed))
    return (await session.execute(stmt)).scalar_one_or_none()


def no_branch_error(user: User, branch_id: uuid.UUID | None = None) -> ApiError:
    """THE REFUSAL FOR AN ACCOUNT WITH NO BRANCH, which is not the refusal for a forbidden one.

    A user created five minutes ago has no membership yet, and every branch-scoped endpoint answered
    E-AUTH-002 - "you are not allowed" - when the truth was "nobody has assigned you a branch". That
    is the first morning of every pharmacy that adopts this product, and it should be a sentence
    with a remedy in it, not a support call. The details carry what is missing so the screen can
    name it.
    """
    return ApiError(
        ErrorCode.NO_BRANCH_ASSIGNED,
        403,
        details={
            "scope": "branch",
            "branch_id": str(branch_id) if branch_id is not None else None,
            "user_id": str(user.id),
        },
    )


async def authorize_branch(session: AsyncSession, user: User, branch_id: uuid.UUID) -> None:
    allowed = await accessible_branch_ids(session, user)
    if allowed is None:
        return
    if not allowed:
        raise no_branch_error(user, branch_id)
    if branch_id not in allowed:
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)


async def _authorize_entities(
    session: AsyncSession,
    allowed: frozenset[uuid.UUID],
    table: str,
    ids: Iterable[uuid.UUID],
) -> None:
    sql = _BRANCH_OF_SQL.get(table)
    if sql is None:  # defensive: only registered tables are resolvable
        raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
    id_list = list(ids)
    if not id_list:
        return
    rows = (await session.execute(text(sql).bindparams(ids=id_list))).all()
    # An id that does not exist is left to the handler's own 404/422. For
    # many-to-many scopes (currently customer_branches), one accessible branch
    # is enough; an unrelated membership must not make a shared customer fail.
    #
    # A row with branch_id NULL is device-wide, not "a branch you may not see"
    # (F-12b: a security alert belongs to the device). Filing it as an empty
    # branch set made every global alert unreachable by id — acknowledge and
    # resolve answered 404 to everyone but super_admin. Device-wide rows are
    # reachable here; WHO may act on them is the permission layer's question.
    branches_by_id: dict[uuid.UUID, set[uuid.UUID]] = {}
    resolved: set[uuid.UUID] = set()
    for entity_id, branch_id in rows:
        resolved.add(entity_id)
        if branch_id is None:
            continue
        branches_by_id.setdefault(entity_id, set()).add(branch_id)
    # AN ID THAT RESOLVES TO NO ROW FAILS CLOSED, and this is the line the purchase-return escape
    # went through. The old rule left an unresolvable id to the handler's own 404/422 on the ground
    # that a missing document is the handler's business - but a registered table that answers NO row
    # means one of two things, and only one of them is harmless: the document does not exist (the
    # handler's 404, the same answer this raises), or the registration names the wrong table - which
    # is what happened, where a purchase-return id was looked up in the customer `returns`
    # table, found nothing, and the handler then acted on the document's own branch
    # without asking who was calling.
    #
    if any(entity_id not in resolved for entity_id in id_list):
        raise ApiError(ErrorCode.NOT_FOUND, 404)
    if any(
        entity_id in branches_by_id and not branches_by_id[entity_id].intersection(allowed)
        for entity_id in id_list
    ):
        raise ApiError(ErrorCode.NOT_FOUND, 404)


def _as_uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _is_form(request: Request) -> bool:
    """Case-insensitive: `Content-Type: MULTIPART/FORM-DATA` is still form data."""
    ctype = request.headers.get("content-type", "").lower()
    return "multipart/form-data" in ctype or "urlencoded" in ctype


async def _json_body(request: Request) -> dict[str, object]:
    # Media types are case-insensitive (RFC 9110): FastAPI parses the body as JSON for
    # `APPLICATION/JSON` too, so this check must not be case-sensitive or the guard
    # sees an empty body while the handler sees the real one. Anything that is not
    # form data is attempted as JSON; a non-JSON body simply yields {}.
    if _is_form(request):
        return {}
    try:
        data = await request.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


async def _form_branch_id(request: Request) -> object | None:
    if not _is_form(request):
        return None
    # A GUARD MUST NOT DESTROY A BODY IT DOES NOT OWN. request.form() consumes the ASGI stream and
    # keeps nothing, so a route that reads its own raw body afterwards raised
    # "RuntimeError: Stream consumed" - which reached the operator as E-SYS-001 "Unexpected error"
    # with an incident id instead of a judgement about the file (found 2026-12-21 posting a licence
    # with a form content type). Three cases, in order:
    #   1. FastAPI already parsed the form for a route that declares File/Form parameters: reuse it,
    #      touch nothing (the catalog upload path);
    #   2. the bytes are already cached (an earlier body()/json() call): parse from them;
    #   3. nothing has read it yet: cache the bytes first, so the parser and every later reader -
    #      the licence route is one - see the same body. Request.stream() replays a cached _body.
    # A stream someone consumed without keeping it (the upload cap does that) leaves nothing to
    # parse; the guard yields rather than turning the request into a 500.
    if request._form is not None:  # noqa: SLF001 - Starlette's own parsed-form cache
        return request._form.get("branch_id")
    if getattr(request, "_body", None) is None:  # noqa: SLF001
        if request._stream_consumed:  # noqa: SLF001
            return None
        await request.body()
    try:
        form = await request.form()
    except RuntimeError:
        return None
    return form.get("branch_id")


def _route_permission_guards(request: Request) -> list[Callable[..., Awaitable[None]]]:
    """The permission guards the matched route declares, in dependency order.

    WHY THIS EXISTS: PERMISSION ANSWERS FIRST, BRANCH SECOND. This guard is an app-level
    dependency, so FastAPI runs it before any route dependency - including the route's own
    `require_permission`. A caller with neither a branch nor the permission was therefore told
    "nobody has assigned you a branch" (E-AUTH-006), which is a fact about the account's setup
    disclosed to somebody who was never allowed to ask about it. The permission verdict is the
    one that belongs first: it is a fact about their role, and it is the same answer they would
    get on any other route.

    The guards are found by the attribute `deps.require_permission` sets on the callable it
    returns (`__pharmaos_permission_guard__`), walked out of the route's dependency tree, so no
    route has to declare its permissions twice.
    """
    dependant = getattr(request.scope.get("route"), "dependant", None)
    found: list[Callable[..., Awaitable[None]]] = []

    def walk(dep: object) -> None:
        for sub in getattr(dep, "dependencies", ()):  # type: ignore[attr-defined]
            call = getattr(sub, "call", None)
            if getattr(call, "__pharmaos_permission_guard__", False):
                found.append(call)
            walk(sub)

    if dependant is not None:
        walk(dependant)
    return found


async def branch_scope_guard(
    request: Request, session: AsyncSession = Depends(get_session, scope="function")
) -> None:
    """App-level dependency: authorize every branch / entity reference in the
    request. No-op for requests that reference neither (login, health, ...)."""
    from pharmaos_api.deps import get_current_user  # local: deps imports this module

    path = request.url.path
    branch_refs: set[uuid.UUID] = set()
    entity_refs: list[tuple[str, list[uuid.UUID]]] = []

    for key in ("branch_id",):
        for raw in (request.path_params.get(key), request.query_params.get(key)):
            if raw is not None:
                parsed = _as_uuid(raw)
                if parsed is not None:
                    branch_refs.add(parsed)
    for param, table in ENTITY_PATH_PARAMS.items():
        parsed = _as_uuid(request.path_params.get(param))
        if parsed is not None:
            entity_refs.append((table, [parsed]))
    sid = _as_uuid(request.path_params.get("session_id"))
    if sid is not None:
        for prefix, table in SESSION_ID_TABLES.items():
            if path.startswith(prefix):
                entity_refs.append((table, [sid]))

    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        body = await _json_body(request)
        parsed = _as_uuid(body.get("branch_id")) if "branch_id" in body else None
        if parsed is not None:
            branch_refs.add(parsed)
        for bkey, table in ENTITY_BODY_KEYS.items():
            parsed = _as_uuid(body.get(bkey))
            if parsed is not None:
                entity_refs.append((table, [parsed]))
        if path.startswith(_ENTITY_LIST_PATHS):
            for bkey, table in ENTITY_BODY_LIST_KEYS.items():
                raw_list = body.get(bkey)
                if isinstance(raw_list, list):
                    parsed_ids = [p for p in map(_as_uuid, raw_list[:500]) if p is not None]
                    entity_refs.append((table, parsed_ids))
        form_branch = _as_uuid(await _form_branch_id(request))
        if form_branch is not None:
            branch_refs.add(form_branch)

    if not branch_refs and not entity_refs:
        return

    cached = getattr(request.state, "current_user", None)
    user = cached if cached is not None else await get_current_user(request, session)

    # PERMISSION FIRST, BRANCH SECOND. This runs before any branch or entity decision, so a
    # caller who lacks the permission is refused for that and is never told anything about the
    # account's branch setup. A caller who holds it falls through to the branch rules below,
    # which is where "you have no branch yet" belongs.
    for guard in _route_permission_guards(request):
        await guard(request=request, current_user=user, session=session)

    allowed = await accessible_branch_ids(session, user)
    request.state.branch_scope = allowed
    if allowed is None:
        return
    if not allowed:
        # No membership at all. A DEVICE-WIDE ENTITY IS STILL REACHABLE: an alert or an entry with
        # a NULL branch belongs to the device rather than to a branch, the permission layer is the
        # control for acting on it, and refusing the caller here on account setup would make every
        # device-wide row unreachable to anyone who has not been assigned a branch - which is what
        # `_authorize_entities` already refuses to do for NULL rows. So the entity rule runs first,
        # and the missing assignment is the answer only when the request actually needs a branch:
        # a branch id, or no entity to defer to.
        for table, ids in entity_refs:
            await _authorize_entities(session, allowed, table, ids)
        if branch_refs or not entity_refs:
            raise no_branch_error(user, next(iter(branch_refs)) if branch_refs else None)
        return
    if branch_refs:
        # A branch id that does not exist at all is left to the handler's own
        # validation error; an EXISTING branch the caller is not a member of is 403.
        existing = set(
            (
                await session.execute(
                    text("SELECT id FROM branches WHERE id = ANY(:ids)").bindparams(
                        ids=list(branch_refs)
                    )
                )
            ).scalars()
        )
        if any(b in existing and b not in allowed for b in branch_refs):
            raise ApiError(ErrorCode.PERMISSION_DENIED, 403)
    for table, ids in entity_refs:
        await _authorize_entities(session, allowed, table, ids)


async def request_scope(
    request: Request,
    session: AsyncSession = Depends(get_session, scope="function"),
) -> frozenset[uuid.UUID] | None:
    """Dependency for roll-up endpoints: the caller's allowed branch ids
    (None = unrestricted). Resolved independently of the guard's cache."""
    from pharmaos_api.deps import get_current_user

    user = await get_current_user(request, session)
    return await accessible_branch_ids(session, user)
