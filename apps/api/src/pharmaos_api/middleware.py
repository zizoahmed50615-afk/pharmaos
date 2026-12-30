"""Security headers, login rate limiting, the licence gate, till printer context.

Rate limit: login 5/minute per client IP (in-memory sliding window — the local
pharmacy device serves a single POS; the cloud deployment fronts this with its
own gateway limits).
"""

import contextlib
import json
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from pharmaos_api import printer_context
from pharmaos_api.config import get_settings
from pharmaos_api.db import get_session_factory
from pharmaos_api.errors import ApiError, ErrorCode, error_envelope
from pharmaos_api.licensing import runtime
from pharmaos_api.maintenance_state import is_active
from pharmaos_api.security import client_identity
from pharmaos_api.security.client_identity import login_bucket_key
from pharmaos_api.services import till_printer_service

logger = logging.getLogger(__name__)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'self'",
}

_MAX_LICENSE_BYTES = 64 * 1024  # 64 KiB (P4 §6)

# The only paths the maintenance gate lets through. These are not a convenience list: they are the
# exact endpoint the restore's own refusal probes when a second process asks "is the API serving?"
# (backup_service.API_HEALTH_PATH, read by _api_is_serving). The two arms of the fix therefore ask
# the same question in the same words - the CLI asks this endpoint whether a server is up, and the
# server keeps this endpoint answering while it holds the device. A test asserts the path here and
# the path there are the same string, so the property cannot drift into coincidence.
_MAINTENANCE_EXEMPT_PATHS = frozenset({"/api/v1/health", "/api/v1/health/ready"})


class MaintenanceGateMiddleware(BaseHTTPMiddleware):
    """Fail closed while an in-process backup/restore owns the device."""

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if is_active() and request.url.path.rstrip("/") not in _MAINTENANCE_EXEMPT_PATHS:
            return JSONResponse(
                status_code=503,
                content=error_envelope(
                    ErrorCode.MAINTENANCE_ACTIVE,
                    "The system is temporarily unavailable for maintenance.",
                ),
                headers={"Retry-After": "5"},
            )
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for header, value in _SECURITY_HEADERS.items():
            response.headers[header] = value
        # HSTS is cloud-only (local device runs on localhost HTTP by design).
        if get_settings().cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


#: HOW LONG A DEVICE WAITS AFTER CONSECUTIVE FAILED ACTIVATION ATTEMPTS, in seconds, indexed by the
#: number of consecutive failures. A flat 5-per-minute window is a rate, not a backoff: it lets a
#: machine try the same wrong thing 7,200 times a day and never costs it more than the wait for the
#: next minute. This costs more each time.
#:
#: THE CAP IS FIVE MINUTES, AND THAT IS THE POINT. A licence activation is something a
#: pharmacist does by hand with a file the vendor sent; a wrong file is the ordinary case
#: (the wrong branch's file, a file for another machine), and an owner who finally gets
#: the right one must not be locked out of their own trading day by our schedule. So the wait grows,
#: stops growing at five minutes, and a single success clears it entirely.
ACTIVATION_BACKOFF_SECONDS: tuple[int, ...] = (0, 0, 0, 0, 5, 30, 300)


def activation_backoff_seconds(consecutive_failures: int) -> int:
    """The wait before the next activation attempt is even looked at."""
    if consecutive_failures <= 0:
        return 0
    index = min(consecutive_failures, len(ACTIVATION_BACKOFF_SECONDS) - 1)
    return ACTIVATION_BACKOFF_SECONDS[index]


class ActivationBackoff:
    """Consecutive failed activations, and how long the next attempt has to wait.

    Its own object rather than three dicts inside the middleware, because the schedule is the part
    worth testing and the rate limiter would otherwise be the thing a test measured. In memory on
    purpose: a process that restarts has already lost every other reason to trust itself, and a
    pharmacy restarting its till must not inherit a penalty from before the restart.
    """

    def __init__(self) -> None:
        self._failures: dict[str, int] = {}
        self._last: dict[str, float] = {}

    def wait_remaining(self, key: str, now: float) -> int:
        wait = activation_backoff_seconds(self._failures.get(key, 0))
        last = self._last.get(key)
        if not wait or last is None:
            return 0
        remaining = wait - (now - last)
        return int(remaining) + 1 if remaining > 0 else 0

    def record_failure(self, key: str, now: float) -> None:
        self._failures[key] = self._failures.get(key, 0) + 1
        self._last[key] = now

    def record_success(self, key: str) -> None:
        self._failures.pop(key, None)
        self._last.pop(key, None)

    def failures(self, key: str) -> int:
        return self._failures.get(key, 0)


class LoginRateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window limiter for sensitive endpoints (login, license activation)."""

    def __init__(self, app: ASGIApp, window_seconds: int = 60) -> None:
        super().__init__(app)
        self._window = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._backoff = ActivationBackoff()

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path.rstrip("/")
        if request.method == "POST" and path in (
            "/api/v1/auth/login",
            "/api/v1/license/activate",
            "/api/v1/license/revocation",
        ):
            limit = get_settings().login_rate_limit_per_minute
            # Behind the till gateway every till arrives from 127.0.0.1, so the
            # socket peer alone would put them in one bucket: one till's bad
            # sign-ins would lock out the rest. The resolver trusts a
            # gateway-stamped address only from loopback with the secret.
            bucket_key = login_bucket_key(request)
            now = time.monotonic()
            bucket = self._hits.setdefault(bucket_key, deque())
            while bucket and now - bucket[0] > self._window:
                bucket.popleft()
            if len(bucket) >= limit:
                msg = (
                    "Too many login attempts."
                    if path == "/api/v1/auth/login"
                    else "Too many license activation attempts."
                )
                return JSONResponse(
                    status_code=429,
                    content=error_envelope(ErrorCode.RATE_LIMITED, msg),
                )
            # THE BACKOFF SITS BEFORE THE ATTEMPT IS LOOKED AT, and it is measured from the last
            # FAILURE, not from the last attempt: a device that is waiting must not be able to keep
            # its place by hammering the endpoint.
            if path == "/api/v1/license/activate":
                wait = self._backoff.wait_remaining(bucket_key, now)
                if wait:
                    return JSONResponse(
                        status_code=429,
                        content=error_envelope(
                            ErrorCode.RATE_LIMITED,
                            "Too many failed activation attempts. Try again shortly.",
                        ),
                        headers={"Retry-After": str(wait)},
                    )
            bucket.append(now)
            if path == "/api/v1/license/activate":
                response = await call_next(request)
                if response.status_code < 400:
                    self._backoff.record_success(bucket_key)
                elif response.status_code != 429:
                    self._backoff.record_failure(bucket_key, now)
                return response
        return await call_next(request)


# READ_ONLY_CONTROL_PLANE_POSTS (plan §6.5). Read-only means the pharmacy keeps
# looking things up; it does not mean the staff lose the ability to sign in. So
# the control plane stays reachable in READ_ONLY: web session login/refresh/
# logout (a pre-existing gap: they were blocked), the whole mobile session
# (login/refresh/logout/nonce), barcode lookup, and both device re-approval
# paths — a restore parks every phone in `pending_reapproval`, and leaving that
# repair behind an expired licence would strand the whole pharmacy's phones at
# the exact moment they need fixing. New pairing stays blocked: no new device
# enters in READ_ONLY.
_AUTH_CONTROL_PLANE_POSTS = frozenset(
    {
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/refresh"),
        ("POST", "/api/v1/auth/logout"),
        ("POST", "/api/v1/auth/mobile/login"),
        ("POST", "/api/v1/auth/mobile/refresh"),
        ("POST", "/api/v1/auth/mobile/logout"),
        ("POST", "/api/v1/auth/mobile/nonce"),
        ("POST", "/api/v1/mobile/barcode/lookup"),
        ("POST", "/api/v1/mobile/device/reapprove"),
    }
)

# Safety operations: finishing the work already in the drawer, and keeping a
# copy of your own records. Both states get these, because a pharmacy that cannot
# reconcile its cash or back up its data is being held hostage by a licence
# problem, and neither operation creates or moves value.
_SAFETY_CONTROL_PLANE_POSTS = frozenset(
    {
        # Keeping your own records: read-only mode already lets the pharmacy read
        # and export everything, and a backup of its own data is how it leaves
        # safely. Restore stays blocked — it rewrites state.
        ("POST", "/api/v1/system/backup/create"),
    }
)

# Only in READ_ONLY (expired past grace, licence still valid but stale): the
# drawer keeps working as a drawer. Opening a session and recording a cash
# movement are what let the physical cash match the ledger; refusing them is how
# a safe drop ends up outside the books. REVOKED deliberately does not get these
# — a withdrawn licence stops new sessions and stops new money movements, and
# only lets the shift that is already open be closed.
_READ_ONLY_EXTRA_POSTS = frozenset(
    {
        ("POST", "/api/v1/cashier/sessions/open"),
    }
)

_REAPPROVE_START = re.compile(r"^/api/v1/devices/[0-9a-fA-F-]{36}/reapprove/start$")
_CASHIER_CLOSE = re.compile(r"^/api/v1/cashier/sessions/[0-9a-fA-F-]{36}/close$")
_CASHIER_MOVEMENT = re.compile(r"^/api/v1/cashier/sessions/[0-9a-fA-F-]{36}/movements$")


def _read_only_control_plane(method: str, path: str) -> bool:
    """May this request through while the licence is expired (READ_ONLY)?

    READ_ONLY is the gentler state: the pharmacy's data and its drawer keep
    working, only selling and other value-changing writes stop. So the list is
    the auth surface, the device-reapproval flow, the safety operations (close a
    session, back up), and the drawer's own bookkeeping (open a session, record a
    cash movement).
    """
    if (method, path) in _AUTH_CONTROL_PLANE_POSTS:
        return True
    if (method, path) in _SAFETY_CONTROL_PLANE_POSTS:
        return True
    if (method, path) in _READ_ONLY_EXTRA_POSTS:
        return True
    if method != "POST":
        return False
    return any(
        pattern.match(path) is not None
        for pattern in (_REAPPROVE_START, _CASHIER_CLOSE, _CASHIER_MOVEMENT)
    )


def _revoked_control_plane(method: str, path: str) -> bool:
    """May this request through while the licence is REVOKED?

    Revoked means the owner withdrew the licence (refund, abandoned install).
    The pharmacy still reads and exports its own data and can still sign in, and
    it can still close the shift that is already open and take a backup — but no
    new session and no new money movement, because a revoked licence must not
    keep operating a till.
    """
    if (method, path) in _AUTH_CONTROL_PLANE_POSTS:
        return True
    if (method, path) in _SAFETY_CONTROL_PLANE_POSTS:
        return True
    if method != "POST":
        return False
    return any(pattern.match(path) is not None for pattern in (_REAPPROVE_START, _CASHIER_CLOSE))


#: What a session may reach while the licence is flagged for tampering.
#:
#: A flagged device must be able to authenticate: the recovery exists for a
#: pharmacy whose machine restarted into a tamper flag, and refusing login removes
#: the only path back for the person it was built for. Authentication adds no
#: reach - the gate confines the session, not the login step - and clearing still
#: needs the password, a reason, and lands on the audit record.
#:
#: This is the whole list, and it is named so that widening the gate cannot widen
#: the confinement without a test going red. The licence routes are here because a
#: flagged device has to be able to read its own state and take a new file; logout
#: is here because ending a session removes reach and never adds it.
#: THE ROUTES THAT ANSWER WITHOUT A LICENCE, AND THE REASON FOR EACH.
#:
#: The gate refuses every route while the device is unlicensed, so a route that has to
#: answer before a licence exists must be named here. It is a mapping rather than an
#: `or` chain because the list IS the decision: a route outside the gate that nobody
#: wrote down is a hole, and the test beside it fails when one appears. Every entry
#: names its reason, and the test also asserts each entry is a real route - an
#: exemption for a route that no longer exists is a licence nobody checks.
#:
#: NOT A BYPASS - READ THIS BEFORE WIDENING THE LIST. The two tamper routes are here
#: because tamper recovery has to be reachable WHILE the device is flagged, which is
#: exactly when the gate would refuse it. They authenticate the user, require
#: settings.edit and re-verify the password; this list only stops the licence state
#: from blocking its own cure. Every other path here is unauthenticated by design -
#: those two are not, which is why they answer 401 to an unauthenticated caller rather
#: than being refused by the gate.
LICENCE_GATE_EXEMPTIONS: dict[tuple[str, str], str] = {
    ("GET", "/api/v1/health"): "liveness: the installer probes it before a licence exists",
    (
        "GET",
        "/api/v1/health/ready",
    ): "readiness: says unlicensed rather than refusing, so a device can be set up",
    ("GET", "/api/v1/license/status"): "the device's own state, read to find out it has no licence",
    ("GET", "/api/v1/license/device"): "the device code a support call opens with",
    ("POST", "/api/v1/license/activate"): "the only way a licence gets onto a device",
    ("POST", "/api/v1/license/revocation"): "vendor-signed, and it only ever removes capability",
    (
        "GET",
        "/api/v1/license/tamper",
    ): "tamper recovery: reports the flag that blocks it (authenticated)",
    (
        "POST",
        "/api/v1/license/tamper/clear",
    ): "tamper recovery: clears the flag that blocks it (authenticated)",
}

TAMPER_RECOVERY_PATHS: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/logout"),
        ("GET", "/api/v1/license/status"),
        # The device code on its own. A flagged device is read out to support over the phone, and
        # the code is the first thing a support call asks for - refusing it here would confine the
        # recovery to a screen that cannot print what the recovery needs. It discloses one fact the
        # status read already sends to the same unauthenticated caller.
        ("GET", "/api/v1/license/device"),
        ("POST", "/api/v1/license/activate"),
        ("POST", "/api/v1/license/revocation"),
        ("GET", "/api/v1/license/tamper"),
        ("GET", "/api/v1/license/tamper/history"),
        ("POST", "/api/v1/license/tamper/clear"),
    }
)


class LicenseGateMiddleware:
    """Pure ASGI gate enforcing device license state (P4 §4 + §6).

    Lookup rule: accesses `runtime.get_state()` fresh on every request via
    module-attribute (never captures reference at init).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        raw_path = scope.get("path", "")
        path = raw_path.rstrip("/") if raw_path != "/" else raw_path

        # 1. Always allowed methods
        if method in ("OPTIONS", "HEAD"):
            await self.app(scope, receive, send)
            return

        # 2. Routes that answer WITHOUT a licence, and why each one does.
        # ONE LOOKUP, ONE LIST. These were an `or` chain here, which is the same
        # decision written where nothing can check it: two of its clauses named
        # method/path pairs no route serves (POST /license/tamper, GET
        # /license/tamper/clear), so the gate exempted combinations that do not
        # exist while a reader had to trace the chain to know the real set.
        # `LICENCE_GATE_EXEMPTIONS` is that set, with a reason on every entry, and
        # test_licence_gate_exemptions.py fails if a route answers without a licence
        # and is not named there - or if an entry names a route that no longer exists.
        if (method, path) in LICENCE_GATE_EXEMPTIONS:
            if path == "/api/v1/license/activate":
                # The 64 KiB cap still applies to /activate; status/activate never
                # bypass it.
                await self._activate_with_limit(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        # 3. Read runtime state (fail-closed if None)
        state = runtime.get_state()
        if state is None:
            await self._send_json(
                send,
                503,
                error_envelope(
                    ErrorCode.LICENSE_STATE_ERROR,
                    "License state is temporarily unavailable — retrying.",
                ),
            )
            return

        status = state.status

        # 4. Locked states (423/503)
        if status == runtime.STATUS_TAMPER:
            # A flagged device can sign in and reach the recovery surface, and
            # nothing else: every other request lands here and is refused. The list
            # is module-level so the confinement is testable as a list rather than
            # implied by whichever branches happen to run.
            if (method, path) in TAMPER_RECOVERY_PATHS:
                await self.app(scope, receive, send)
                return
            await self._send_json(
                send,
                423,
                error_envelope(
                    ErrorCode.LICENSE_TAMPER_DETECTED,
                    "License integrity check failed — contact support.",
                ),
            )
            return

        # THE CLOCK KEY IS GONE, AND SO IS THE FILE. This state had no branch here, so it fell to
        # the unknown-state fallback and answered 503 E-LIC-014 "a licence state this build does not
        # know" - while the screen mapped the same word to E-LIC-009 and replaced the upload button
        # with "restore the device keys first", an action no route in the router performs. Measured
        # 27 Dec 2026: GET /customers answered 503 E-LIC-014 while POST /activate was still open.
        #
        # The cure is the licence file itself: importing it re-establishes the key. So the recovery
        # paths stay open - the gate already exempts POST /license/activate - and every other
        # request is refused with the code whose sentence names that action, rather than with a
        # wall that names an action nobody can take.
        if status == runtime.STATUS_CLOCK_KEY_UNAVAILABLE:
            if (path == "/api/v1/license/status" and method == "GET") or (
                path == "/api/v1/license/device" and method == "GET"
            ):
                pass
            else:
                await self._send_json(
                    send,
                    423,
                    error_envelope(
                        ErrorCode.LICENSE_KEY_LOST,
                        (
                            "This device cannot hold the key that verifies its clock. Import your "
                            "licence file again: it restores that key."
                        ),
                    ),
                )
                return

        if status == runtime.STATUS_KEY_LOST:
            await self._send_json(
                send,
                423,
                error_envelope(
                    ErrorCode.LICENSE_KEY_LOST,
                    "License key is missing from this device — restore it or contact support.",
                ),
            )
            return

        # clock_error HAD A WALL AND NO PRODUCER, SO THE WALL IS GONE (27 Dec 2026, audit N7). The
        # two states beside it cover every case a pharmacy can be in: clock_ahead is "the clock is
        # ahead of its own record" and clock_key_unavailable is "this device cannot verify its clock
        # at all". There is no third condition where the clock is readable, verifiable and wrong in
        # some other way. AN EXCEPTION READING THE CLOCK MUST MAP TO ONE OF THOSE TWO, never to a
        # third state with no producer: a status nobody can reach is a screen nobody can leave.
        # The word is still recognised here, so a row persisted by an older build resolves to the
        # clock_ahead branch below and its cure, instead of falling to the unknown-state wall.
        if status == runtime.STATUS_CLOCK_ERROR:
            status = runtime.STATUS_CLOCK_AHEAD

        # THE CLOCK WAS SET FORWARD ONCE AND THE CHAIN VERIFIES (20261226000900,
        # status_words.py:29).
        # Not a tamper, and not sellable: a clock that disagrees with its own history cannot decide
        # whether a licence has expired. Its own code, because its cure is its own - a licence
        # issued at or after the last activation. Before this branch existed the status had no code
        # at all, so the shell fell through to
        # E-LIC-001 and told the pharmacy to activate a licence it already had.
        if status == runtime.STATUS_CLOCK_AHEAD:
            await self._send_json(
                send,
                423,
                error_envelope(
                    ErrorCode.LICENSE_CLOCK_AHEAD,
                    "This device's clock is ahead of its own licence record, so the licence "
                    "cannot be "
                    "checked. A licence issued on or after this device's last activation clears "
                    "it — import "
                    "that licence, or contact support.",
                ),
            )
            return

        if status == runtime.STATUS_ERROR:
            if state.diagnostic == runtime.DIAGNOSTIC_DEVICE_KEYSTORE:
                await self._send_json(
                    send,
                    503,
                    error_envelope(
                        ErrorCode.LICENSE_KEYSTORE_UNAVAILABLE,
                        (
                            "Device security keys are unavailable — restore the device "
                            "keys before activating."
                        ),
                    ),
                )
                return
            await self._send_json(
                send,
                503,
                error_envelope(
                    ErrorCode.LICENSE_STATE_ERROR,
                    "License state is temporarily unavailable — retrying.",
                ),
            )
            return

        # 5. Unlicensed state
        if status == runtime.STATUS_UNLICENSED:
            if (
                (path == "/api/v1/license/status" and method == "GET")
                # An unlicensed device is the one most likely to be read out over the phone: it
                # cannot print a receipt, so the code is the whole support conversation.
                or (path == "/api/v1/license/device" and method == "GET")
                or (path == "/api/v1/license/activate" and method == "POST")
            ):
                pass
            else:
                await self._send_json(
                    send,
                    403,
                    error_envelope(
                        ErrorCode.LICENSE_REQUIRED,
                        "License activation required.",
                    ),
                )
                return

        # 6. Read-only state (expired past grace)
        elif status == runtime.STATUS_READ_ONLY:
            if (
                method in ("POST", "PUT", "PATCH", "DELETE")
                and not (path == "/api/v1/license/activate" and method == "POST")
                and not _read_only_control_plane(method, path)
            ):
                # A device mismatch is read-only for a different reason than an
                # expiry, and "expired" would send the pharmacist looking for a
                # renewal they already paid for. Name it: E-LIC-004 is the code
                # activation uses for the same fact, and the client branches on the
                # code, never on the status text.
                if state.diagnostic == "device_mismatch":
                    await self._send_json(
                        send,
                        403,
                        error_envelope(
                            ErrorCode.LICENSE_DEVICE_MISMATCH,
                            "This licence was issued for a different machine. Send the "
                            "device code from Settings to your supplier for a licence for "
                            "this machine; reading and exporting keep working.",
                        ),
                    )
                    return
                await self._send_json(
                    send,
                    403,
                    error_envelope(
                        ErrorCode.LICENSE_READ_ONLY,
                        "License expired — the system is in read-only mode.",
                    ),
                )
                return

        # 6b. Revoked state (the owner withdrew this licence — refund, abandoned
        # install). Enforced exactly like READ_ONLY: the pharmacy keeps reading
        # and exporting its own data, and only a NEW licence file (a different
        # license_id) clears it. Never a hard lock: revoking a licence must not
        # hold a pharmacy's own records hostage.
        elif status == runtime.STATUS_REVOKED:
            if (
                method in ("POST", "PUT", "PATCH", "DELETE")
                and not (path == "/api/v1/license/activate" and method == "POST")
                and not _revoked_control_plane(method, path)
            ):
                await self._send_json(
                    send,
                    403,
                    error_envelope(
                        ErrorCode.LICENSE_REVOKED,
                        "This licence was revoked — the system is in read-only mode.",
                    ),
                )
                return

        # 7. Active / Grace (or dynamically expired between periodic runs)
        elif status in (
            runtime.STATUS_ACTIVE,
            runtime.STATUS_GRACE,
            runtime.STATUS_CLOCK_CORRECTION,
        ):
            if state.valid_until is not None:
                now_utc = datetime.now(UTC)
                # THE WINDOW IS JUDGED BY THE CORRECTED CLOCK. The high-water mark holds the jumped
                # boot's time, and getting past it is exactly what the window is for; so a device in
                # the window is asked whether ITS LICENCE has expired by the clock it now shows. The
                # window's own bound is the budget that granted it, not this comparison.
                eff_now = (
                    now_utc
                    if status == runtime.STATUS_CLOCK_CORRECTION
                    else runtime.effective_now(now_utc, state.high_water_utc)
                )
                if (
                    state.grace_until is not None
                    and eff_now >= state.grace_until
                    and method in ("POST", "PUT", "PATCH", "DELETE")
                    and not (path == "/api/v1/license/activate" and method == "POST")
                    and not _read_only_control_plane(method, path)
                ):
                    await self._send_json(
                        send,
                        403,
                        error_envelope(
                            ErrorCode.LICENSE_READ_ONLY,
                            "License expired — the system is in read-only mode.",
                        ),
                    )
                    return
        else:
            # ANY STATE THIS BUILD DOES NOT KNOW IS NOT "ACTIVATION REQUIRED". This branch used to
            # answer E-LIC-001, so a device holding a status word written by a different build was
            # told to activate a licence it already had - the defect the clock words had, one layer
            # down. It still fails closed (nothing is served) and says what it actually knows: the
            # state is not recognised, and the status
            # word is the support conversation.
            await self._send_json(
                send,
                503,
                error_envelope(
                    ErrorCode.LICENSE_STATE_UNKNOWN,
                    "This device is in a licence state this build does not recognise, so it "
                    "cannot be "
                    "checked. Contact support and quote the status shown in settings.",
                ),
            )
            return

        # 8. Enforce 64 KiB payload limit on license activate
        if path == "/api/v1/license/activate" and method == "POST":
            await self._activate_with_limit(scope, receive, send)
            return

        await self.app(scope, receive, send)

    async def _activate_with_limit(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Forward POST /license/activate with the 64 KiB cap enforced.

        Shared by the step-2b recovery allowlist (pre-lock) and the normal
        step-8 path so healing from a locked state can never bypass the cap.
        """
        content_length: int | None = None
        for name, val in scope.get("headers", []):
            if name.lower() == b"content-length":
                with contextlib.suppress(ValueError):
                    content_length = int(val.decode("latin1"))
                break

        if content_length is not None and content_length > _MAX_LICENSE_BYTES:
            await self._send_json(
                send,
                413,
                error_envelope(
                    ErrorCode.VALIDATION_FAILED,
                    "License file exceeds maximum size (64 KiB).",
                ),
            )
            return

        total_bytes = 0

        async def limited_receive() -> Message:
            nonlocal total_bytes
            msg = await receive()
            if msg["type"] == "http.request":
                body_chunk = msg.get("body", b"")
                total_bytes += len(body_chunk)
                if total_bytes > _MAX_LICENSE_BYTES:
                    raise ApiError(
                        ErrorCode.VALIDATION_FAILED,
                        413,
                        "License file exceeds maximum size (64 KiB).",
                    )
            return msg

        try:
            await self.app(scope, limited_receive, send)
        except ApiError as exc:
            await self._send_json(
                send,
                exc.http_status,
                error_envelope(exc.code, exc.message, exc.details),
            )

    async def _send_json(self, send: Send, status_code: int, data: dict[str, Any]) -> None:
        body = json.dumps(data).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": headers,
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": body,
            }
        )


# The two endpoints that actually talk to a printer (routers/pos.py). Matched by
# path on purpose: resolving a till costs one database read, and the POS surface
# is the hottest path in the product, so every other request keeps zero extra
# work instead of a cache to invalidate.
_PRINTING_PATH = re.compile(r"^/api/v1/pos/invoices/[0-9a-fA-F-]{36}/(print|receipt)/?$")


class TillPrinterMiddleware:
    """Bind the calling till's printer for the requests that print.

    Pure ASGI, and it must run INSIDE ClientIdentityMiddleware (which is added
    after it) so the address it keys on is the one the till gateway vouched for.
    A lookup failure falls back to the device .env printer rather than failing
    the request: a printer setting must never be the reason a sale cannot print.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not _PRINTING_PATH.match(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        identity = client_identity.current()
        target = None
        if identity is not None:
            try:
                async with get_session_factory()() as session:
                    target = till_printer_service.target(
                        await till_printer_service.for_address(session, identity.address)
                    )
            except Exception:  # a settings read must never break a sale
                logger.exception("till printer lookup failed — using the device printer")
        if target is None:
            await self.app(scope, receive, send)
            return
        with printer_context.bind(target):
            await self.app(scope, receive, send)
