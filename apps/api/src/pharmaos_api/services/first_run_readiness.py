"""First-run readiness: can this install sell a prescription-free item today?

The question this answers is the pharmacy owner's, not the installer's:
``readiness.check_readiness`` says "may this build serve at all?" (schema gate),
and ``operational_health`` says "is my system healthy right now?". Neither says
"is this counter ready to ring up a sale", which is what a person who just
installed PharmaOS needs to know before they trust it with a customer.

The rule that shapes this module: **never report ready without verifying**. Every
check is one of

* ``verified`` — the device confirmed it (a licence evaluated active, a till row
  exists, a test receipt was sent AND the owner confirmed the paper);
* ``pending`` — not done yet, and the screen knows which single action fixes it;
* ``failed`` — attempted and refused (a licence in tamper, a printer that did not
  answer);
* ``warning`` — true, honest, and not this device's to fix (ETA credentials the
  vendor supplies).

Nothing here is inferred from a file existing or a step having been reached: the
answer comes from the database, the licence runtime and the recorded test, and a
check that cannot be evaluated is ``pending`` with a reason, never ``verified``.

Bilingual rule (CLAUDE.md): this module returns machine facts and stable keys.
The Arabic lives in the UI dictionary, not here.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Branch, Medication, User
from pharmaos_api.services import (
    backup_service,
    installation_state,
    operational_health,
    printer_test_service,
    till_printer_service,
    till_service,
)

#: Check keys — the UI owns their Arabic titles and the action each one offers.
CHECK_LICENSE = "license"
CHECK_DATABASE = "database"
CHECK_OWNER = "owner_account"
CHECK_BRANCH = "branch"
#: THE NAME ON THE PAPER IS THE PHARMACY'S, AND IT HAS TO BE THERE BEFORE THE FIRST SALE. A receipt
#: without the seller's name, address and tax registration number is not a document a tax inspector
#: accepts, and the first one a pharmacy prints is the one it will be judged by.
CHECK_IDENTITY = "pharmacy_identity"
#: WHO CAN SELL ON THIS DEVICE (2.9). The panel asked about the paper the pharmacy would print and
#: never about the person at the counter: an installation whose only account holds no role looks
#: finished on every other check and refuses the first customer. A one-person pharmacy is a real
#: configuration, so this does NOT ask for a second user - it asks whether ANYONE can sell.
CHECK_USERS = "users_and_roles"
#: A SHELF OF ZERO-PRICED ITEMS RINGS UP AT ZERO. `catalog` asks whether the pharmacy has items and
#: `stock` asks whether any is on a shelf; neither asks whether the level the till would sell from
#: has a price above zero, and an imported catalogue routinely arrives without the pharmacy's own
#: retail prices. A sale at zero costs the stock and the margin and looks normal on every report.
CHECK_PRICES = "priced_catalog"
CHECK_TILL = "till"
CHECK_PRINTER = "printer"
CHECK_PRINTER_TEST = "printer_test"
CHECK_CATALOG = "catalog"
#: THE CATALOGUE IS NOT THE SHELF. `catalog` asks whether the pharmacy has items at all; this
#: asks whether the till could ring ONE of them up today. They are separate checks because the
#: cures are separate (import the catalogue / enter or import stock), and because a panel that
#: merged them could only ever name one of the two.
CHECK_STOCK = "stock"
CHECK_BACKUP_KEY = "backup_key"
CHECK_TAX_CREDENTIALS = "tax_credentials"

VERIFIED = "verified"
PENDING = "pending"
FAILED = "failed"
WARNING = "warning"

#: The single action the screen offers for a check that is not verified. The UI
#: turns each into a button that goes to the one place that fixes it.
ACTION_ACTIVATE = "activate_license"
ACTION_REPAIR_DATABASE = "repair_database"
ACTION_CREATE_OWNER = "create_owner"
ACTION_CREATE_BRANCH = "create_branch"
ACTION_SET_IDENTITY = "set_pharmacy_identity"
ACTION_MANAGE_USERS = "manage_users"
ACTION_SET_PRICES = "set_prices"
ACTION_CREATE_TILL = "create_till"
ACTION_SET_PRINTER = "set_printer"
ACTION_TEST_PRINT = "test_print"
ACTION_IMPORT_CATALOG = "import_catalog"
ACTION_EXPORT_BACKUP_KEY = "export_backup_key"
ACTION_CONTACT_SUPPLIER = "contact_supplier"


def _check(
    key: str,
    status: str,
    *,
    blocking: bool = True,
    action: str | None = None,
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "status": status,
        "blocking": blocking,
        "action": action if status != VERIFIED else None,
        "facts": facts or {},
    }


async def _license_check() -> dict[str, Any]:
    from pharmaos_api.licensing import runtime

    state = runtime.get_state()
    if state is None:
        # Fail-closed: the licence has not been evaluated, which is not the same
        # as "fine". A screen that guesses here is the false green this forbids.
        return _check(CHECK_LICENSE, PENDING, action=ACTION_ACTIVATE)
    facts: dict[str, Any] = {
        "status": state.status,
        "days_left": state.days_left,
        "needs_activation": state.needs_activation,
    }
    if state.status in (runtime.STATUS_ACTIVE, runtime.STATUS_GRACE):
        # Grace is usable but expiring; active-inside-the-renewal-window warns.
        # A warning keeps the install usable and keeps the screen off green,
        # which is the honest pair for "works today, expires soon".
        status = WARNING if (state.warning or state.status == runtime.STATUS_GRACE) else VERIFIED
        return _check(CHECK_LICENSE, status, action=ACTION_ACTIVATE, facts=facts)
    return _check(CHECK_LICENSE, FAILED, action=ACTION_ACTIVATE, facts=facts)


async def _database_check() -> dict[str, Any]:
    from pharmaos_api.services.readiness import check_readiness

    report = await check_readiness()
    if report.get("status") == "ready":
        return _check(CHECK_DATABASE, VERIFIED, facts={"schema": report.get("schema")})
    return _check(
        CHECK_DATABASE,
        FAILED,
        action=ACTION_REPAIR_DATABASE,
        facts={
            "reason": report.get("reason"),
            "schema": report.get("schema"),
            "expected_schema": report.get("expected_schema"),
        },
    )


async def _counts(session: AsyncSession) -> dict[str, int]:
    users = int((await session.execute(select(func.count()).select_from(User))).scalar_one())
    branches = int((await session.execute(select(func.count()).select_from(Branch))).scalar_one())
    medications = int(
        (
            await session.execute(
                select(func.count()).select_from(Medication).where(Medication.is_deleted.is_(False))
            )
        ).scalar_one()
    )
    return {"users": users, "branches": branches, "medications": medications}


async def _till_check(session: AsyncSession) -> dict[str, Any]:
    """At least one counter in service, anywhere in the pharmacy.

    Not per-branch on purpose: readiness answers "can this device sell", and a
    till named in any branch of this device can. A chain that wants a per-branch
    view gets it from the till list, not from the first-run gate.
    """
    active = await till_service.active_count(session)
    facts = {"active_tills": active}
    if active > 0:
        return _check(CHECK_TILL, VERIFIED, facts=facts)
    return _check(CHECK_TILL, PENDING, action=ACTION_CREATE_TILL, facts=facts)


async def _printer_check(session: AsyncSession) -> dict[str, Any]:
    """Is a printer configured for the counter that is asking?"""
    from pharmaos_api.config import get_settings
    from pharmaos_api.security import client_identity

    settings = get_settings()
    address = client_identity.effective_address()
    configured = bool(settings.printer_host)
    source = "device_default" if configured else None
    if address and not till_printer_service.reserved_address(address):
        row = await till_printer_service.get(session, address)
        if row is not None:
            configured, source = True, "this_till"
    facts = {
        "configured": configured,
        "source": source,
        "host": settings.printer_host if configured else None,
        "port": int(settings.printer_port) if configured else None,
    }
    if configured:
        return _check(CHECK_PRINTER, VERIFIED, facts=facts)
    return _check(CHECK_PRINTER, PENDING, action=ACTION_SET_PRINTER, facts=facts)


async def _printer_test_check(session: AsyncSession, printer_configured: bool) -> dict[str, Any]:
    state = await printer_test_service.status(session)
    facts = {
        "verdict": state["verdict"],
        "reason": state["reason"],
        "arabic_mode": state["arabic_mode"],
        "confirmed_at": state["confirmed_at"],
        "unsupported_chars": state["unsupported_chars"],
        "target": state["target"],
    }
    if state["verified"]:
        return _check(CHECK_PRINTER_TEST, VERIFIED, facts=facts)
    if not printer_configured:
        # Nothing to print on yet; the printer check already carries the action.
        return _check(CHECK_PRINTER_TEST, PENDING, action=None, facts=facts)
    if state["reason"] == "send_failed":
        return _check(CHECK_PRINTER_TEST, FAILED, action=ACTION_TEST_PRINT, facts=facts)
    return _check(CHECK_PRINTER_TEST, PENDING, action=ACTION_TEST_PRINT, facts=facts)


async def _tax_check() -> dict[str, Any]:
    """ETA/EDA credentials: legally required, supplied by the vendor, not by us.

    Non-blocking on purpose, and never green on its own: the owner has to know
    that a sale will queue its e-receipt until real credentials are installed.
    "credentials_configured" is the only mode that counts as ready, so a client id with no
    secrets behind it (the state between installing and finishing ETA setup) is not verified.
    """
    services: dict[str, Any] = operational_health.service_state()
    eta: dict[str, Any] = services["eta"]
    eda: dict[str, Any] = services["eda"]
    eta_ready = eta["mode"] == "credentials_configured"
    eda_ready = eda["mode"] == "channel_configured"
    facts = {
        "eta": eta["mode"],
        "eta_detail": eta["detail"],
        "eda": eda["mode"],
        "eda_detail": eda["detail"],
    }
    if eta_ready and eda_ready:
        return _check(CHECK_TAX_CREDENTIALS, VERIFIED, blocking=False, facts=facts)
    return _check(
        CHECK_TAX_CREDENTIALS, WARNING, blocking=False, action=ACTION_CONTACT_SUPPLIER, facts=facts
    )


async def _identity_check(session: AsyncSession) -> dict[str, Any]:
    """Does every branch print a receipt that names the seller?

    Settings are PER BRANCH (one row each), and the receipt prints the row of the branch that made
    the sale. So the question is not "is there a name somewhere" but "would every counter in this
    device print its own": one branch with the fields and a second without is a device that prints
    a legal receipt in the morning and a blank header after lunch.

    The tax number is the 9-digit seller RIN ETA issues; `normalize_tax_registration_no` is the same
    normalisation the settings route and the e-receipt path use, so Arabic-Indic digits typed on an
    Arabic keyboard count as the number they are, and anything that is not nine digits does not.
    """
    from pharmaos_api.models import Settings
    from pharmaos_api.validation_text import normalize_tax_registration_no

    # ONLY THE BRANCHES THAT STILL EXIST. A branch that was created and then deleted keeps its
    # settings row, and this check used to count that row while counting the branches it compares
    # against by `Branch.is_deleted = false` - so a pharmacy that opened a second counter, never
    # named it, and deleted it could never finish setup: the check demanded an identity for a branch
    # the screen it offers does not list, and nothing could clear it.
    rows = (
        (
            await session.execute(
                select(Settings)
                .join(Branch, Branch.id == Settings.branch_id)
                .where(Settings.is_deleted.is_(False), Branch.is_deleted.is_(False))
            )
        )
        .scalars()
        .all()
    )
    branches = int(
        (
            await session.execute(
                select(func.count()).select_from(Branch).where(Branch.is_deleted.is_(False))
            )
        ).scalar_one()
    )
    complete = [
        row
        for row in rows
        if (row.pharmacy_name or "").strip()
        and (row.address or "").strip()
        and normalize_tax_registration_no(row.tax_registration_no) is not None
    ]
    facts: dict[str, Any] = {
        "branches": len(rows),
        "complete_branches": len(complete),
        # A branch with no settings row at all is reported, not judged here: creating a branch is
        # the `branch` check's business, and this check is about the paper the branches that exist
        # would print.
        "branches_without_settings": max(0, branches - len(rows)),
        "missing_name": sum(1 for row in rows if not (row.pharmacy_name or "").strip()),
        "missing_address": sum(1 for row in rows if not (row.address or "").strip()),
        "missing_tax_number": sum(
            1 for row in rows if normalize_tax_registration_no(row.tax_registration_no) is None
        ),
    }
    if rows and len(complete) == len(rows):
        return _check(CHECK_IDENTITY, VERIFIED, facts=facts)
    return _check(CHECK_IDENTITY, PENDING, action=ACTION_SET_IDENTITY, facts=facts)


async def _users_check(session: AsyncSession) -> dict[str, Any]:
    """Can anyone on this device ring up a sale?

    `owner_account` asks whether the installation has an owner; it does not ask whether that owner,
    or anyone else, holds a role that carries `sales.create`. The gap is real: a role assignment is
    a separate step in the users screen, and a pharmacy that finished the wizard and skipped it is
    told it is ready by every other check and then refused at the first customer.

    A user with no role while someone else can sell is a WARNING, not a blocker: the counter works,
    and an account that can do nothing is a configuration debt someone should see rather than a
    reason to call a working pharmacy unready.
    """
    from pharmaos_api.models import User
    from pharmaos_api.models.rbac import Permission, RolePermission

    rows = (
        await session.execute(
            select(User.id, User.role_id).where(
                User.is_active.is_(True), User.is_deleted.is_(False)
            )
        )
    ).all()
    sellers = int(
        (
            await session.execute(
                select(func.count(func.distinct(User.id)))
                .select_from(User)
                .join(RolePermission, RolePermission.role_id == User.role_id)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .where(
                    User.is_active.is_(True),
                    User.is_deleted.is_(False),
                    RolePermission.is_deleted.is_(False),
                    Permission.is_deleted.is_(False),
                    Permission.code == "sales.create",
                )
            )
        ).scalar_one()
    )
    facts: dict[str, Any] = {
        "active_users": len(rows),
        "users_without_role": sum(1 for _, role_id in rows if role_id is None),
        "users_who_can_sell": sellers,
    }
    if not rows or sellers == 0:
        return _check(CHECK_USERS, PENDING, action=ACTION_MANAGE_USERS, facts=facts)
    if facts["users_without_role"]:
        return _check(CHECK_USERS, WARNING, blocking=False, facts=facts)
    return _check(CHECK_USERS, VERIFIED, facts=facts)


async def _price_check(session: AsyncSession) -> dict[str, Any]:
    """Would every item the till can sell ring up at a price above zero?

    Emptiness is not this check's business: a catalogue with nothing in it is `catalog`'s question
    and a shelf with nothing on it is `stock`'s, and both block on their own. What this one adds is
    the case the other two pass: items present, stock present, and no price on the level the till
    would add to a line.
    """
    from pharmaos_api.services import inventory_service

    facts = await inventory_service.pricing_summary(session)
    if facts["unpriced_packaging"]:
        return _check(CHECK_PRICES, PENDING, action=ACTION_SET_PRICES, facts=facts)
    return _check(CHECK_PRICES, VERIFIED, facts=facts)


async def _stock_check(session: AsyncSession) -> dict[str, Any]:
    """Can the till ring anything up today, by the till's own rule?

    Zero sellable stock is a blocking fact, not a warning: every sale on that device is refused
    for want of stock, so a screen that said ready over it would be the false green this module
    exists to forbid. The facts name WHICH zero it is, because the three causes have three
    different cures and a person at a counter should not have to guess.
    """
    from pharmaos_api.services import inventory_service

    facts = await inventory_service.shelf_stock_summary(session)
    if facts["sellable_items"] > 0:
        return _check(CHECK_STOCK, VERIFIED, facts=facts)
    return _check(CHECK_STOCK, PENDING, action=ACTION_IMPORT_CATALOG, facts=facts)


async def build(session: AsyncSession) -> dict[str, Any]:
    """The whole first-run picture, plus the one next action to offer."""
    counts = await _counts(session)

    owner = (
        _check(CHECK_OWNER, VERIFIED, facts={"users": counts["users"]})
        if counts["users"] > 0
        else _check(CHECK_OWNER, PENDING, action=ACTION_CREATE_OWNER, facts={"users": 0})
    )
    branch = (
        _check(CHECK_BRANCH, VERIFIED, facts={"branches": counts["branches"]})
        if counts["branches"] > 0
        else _check(CHECK_BRANCH, PENDING, action=ACTION_CREATE_BRANCH, facts={"branches": 0})
    )
    catalog = (
        _check(CHECK_CATALOG, VERIFIED, facts={"medications": counts["medications"]})
        if counts["medications"] > 0
        else _check(CHECK_CATALOG, PENDING, action=ACTION_IMPORT_CATALOG, facts={"medications": 0})
    )
    from pharmaos_api.security import keystore

    key_exported = keystore.backup_key_exported()
    backup_key = (
        _check(CHECK_BACKUP_KEY, VERIFIED)
        if key_exported
        else _check(CHECK_BACKUP_KEY, PENDING, action=ACTION_EXPORT_BACKUP_KEY)
    )

    printer = await _printer_check(session)
    checks = [
        await _database_check(),
        await _license_check(),
        owner,
        branch,
        await _identity_check(session),
        await _users_check(session),
        await _till_check(session),
        printer,
        await _printer_test_check(session, bool(printer["facts"].get("configured"))),
        catalog,
        await _stock_check(session),
        await _price_check(session),
        backup_key,
        await _tax_check(),
    ]

    state = await installation_state.get_all(session)
    blocking_open = [c for c in checks if c["blocking"] and c["status"] in (PENDING, FAILED)]
    warnings = [c for c in checks if c["status"] == WARNING]
    if blocking_open:
        overall = "not_ready"
    elif warnings:
        overall = "ready_with_warnings"
    else:
        overall = "ready"

    # One action at a time, in the order a person would actually do them: the
    # licence first (nothing else is reachable without it), then the counter,
    # then the printer it prints on, then the goods, then the final check.
    next_action = None
    for check in checks:
        if check["blocking"] and check["status"] in (PENDING, FAILED) and check["action"]:
            next_action = check["action"]
            break

    return {
        "overall": overall,
        "ready": overall != "not_ready",
        "setup_complete": state.get("setup_complete") == "1",
        "schema_version": backup_service.SUPPORTED_SCHEMA_VERSION,
        "checks": checks,
        "open_blocking": [c["key"] for c in blocking_open],
        "warnings": [c["key"] for c in warnings],
        "next_action": next_action,
    }


async def blocking_open(session: AsyncSession) -> list[str]:
    """Keys of the blocking checks that are not verified (for the finish gate)."""
    report = await build(session)
    return list(report["open_blocking"])
