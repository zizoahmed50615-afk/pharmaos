"""TOTP (RFC 6238) — the second factor for the owner account (F-08c).

Thirty lines of HMAC instead of a dependency: the device ships pinned versions
and is often offline, and RFC 6238 is small enough to test against its own
published vectors. SHA-1, 30-second step, 6 digits — what every authenticator app
already speaks.

The secret is base32 (what the QR carries) and never leaves this module in clear
form except when it is handed to the person enrolling.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
import urllib.parse

STEP_SECONDS = 30
DIGITS = 6
# One step either side: phone clocks drift, and a code typed as it rolls over
# must not fail. Replay inside the window is stopped by the stored last step.
WINDOW_STEPS = 1
SECRET_BYTES = 20


def generate_secret() -> str:
    """A fresh base32 secret, no padding (authenticator-app convention)."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii").rstrip("=")


def _normalise(secret: str) -> bytes:
    padded = secret.strip().upper()
    padded += "=" * (-len(padded) % 8)
    return base64.b32decode(padded, casefold=True)


def code_at(secret: str, *, at: float | None = None) -> str:
    """The code for the step containing `at` (default: now)."""
    moment = time.time() if at is None else at
    counter = int(moment // STEP_SECONDS)
    digest = hmac.new(_normalise(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(binary % (10**DIGITS)).zfill(DIGITS)


def matching_step(secret: str, code: str, *, at: float | None = None) -> int | None:
    """The step a submitted code belongs to, or None.

    Compared with hmac.compare_digest so a wrong code cannot be narrowed down by
    timing. Returns the step rather than a bool because the caller stores it: a
    code that was already used must not be accepted twice inside its window.
    """
    candidate = (code or "").strip().replace(" ", "")
    if len(candidate) != DIGITS or not candidate.isdigit():
        return None
    moment = time.time() if at is None else at
    current = int(moment // STEP_SECONDS)
    for offset in range(-WINDOW_STEPS, WINDOW_STEPS + 1):
        step = current + offset
        expected = code_at(secret, at=step * STEP_SECONDS + 1)
        if hmac.compare_digest(expected, candidate):
            return step
    return None


def provisioning_uri(secret: str, *, account: str, issuer: str = "PharmaOS") -> str:
    """The otpauth:// URI an authenticator app scans as a QR code."""
    label = urllib.parse.quote(f"{issuer}:{account}")
    query = urllib.parse.urlencode(
        {
            "secret": secret,
            "issuer": issuer,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": STEP_SECONDS,
        }
    )
    return f"otpauth://totp/{label}?{query}"
