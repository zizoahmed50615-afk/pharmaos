"""Typed licensing errors + the frozen E-LIC → HTTP status map (P4 §7).

The client branches on `error.code` (+ `details.reason`), NEVER on the HTTP
status alone (E-LIC-001/002 share 403 with E-AUTH-002 but are not permission
failures). Routers/gate (M2) convert these via LICENSE_HTTP_STATUS.
"""

from pharmaos_api.errors import ErrorCode

LICENSE_HTTP_STATUS: dict[str, int] = {
    ErrorCode.LICENSE_REQUIRED: 403,
    ErrorCode.LICENSE_READ_ONLY: 403,
    ErrorCode.LICENSE_INVALID_SIGNATURE: 400,
    ErrorCode.LICENSE_DEVICE_MISMATCH: 409,
    ErrorCode.LICENSE_EXPIRED: 409,
    ErrorCode.LICENSE_TAMPER_DETECTED: 423,
    ErrorCode.LICENSE_STATE_ERROR: 503,
    ErrorCode.LICENSE_KEY_LOST: 423,
    # A revoked licence is refused, not corrupted: the file is genuine and the
    # device's state is intact, so 409 reads like "this licence is not usable".
    ErrorCode.LICENSE_REVOKED: 409,
}


class LicensingError(Exception):
    """Raised by the licensing core; converted to the unified envelope by the
    gate/router. `reason` feeds error.details.reason (P4 §7 — e.g.
    `issued_at_in_future` must not read as a corrupt file to the client).

    `details` carries the structured facts a screen needs to say something more
    specific than the code's own sentence (the unknown-kid case: which kid, and
    which release can read the file). It is merged under `reason`, never over it,
    so `reason` stays the frozen field clients already branch on.
    """

    def __init__(
        self,
        code: str,
        reason: str | None = None,
        message: str | None = None,
        details: dict[str, str] | None = None,
    ) -> None:
        self.code = code
        self.reason = reason
        self.details = details
        super().__init__(message or f"Licensing error: {code}")


def licence_error_parts(
    exc: LicensingError,
) -> tuple[str, int, str | None, dict[str, str] | None]:
    (
        """The unified envelope's four parts, built where they can be tested without FastAPI.

    The router is a one-line caller of this. It used to build the parts itself, which meant the"""
        """ words a
    pharmacy reads could only be asserted through a running app - and the words are the whole"""
        """ point of
    the unknown-kid case.
    """
    )
    status = LICENSE_HTTP_STATUS.get(exc.code, 400)
    details: dict[str, str] = {}
    if exc.reason is not None:
        details["reason"] = exc.reason
    for key, value in (exc.details or {}).items():
        details.setdefault(key, value)
    message = str(exc)
    # The default text is a class name, not a sentence; anything the core wrote deliberately is
    # kept.
    return (
        exc.code,
        status,
        None if message.startswith("Licensing error:") else message,
        details or None,
    )
