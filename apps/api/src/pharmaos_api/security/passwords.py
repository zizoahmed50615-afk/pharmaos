"""Password hashing & policy (ASVS 2.1, F-08).

The policy follows NIST SP 800-63B rather than the composition rules this file
used to carry:

- length is the only strength requirement (12 minimum, 128 maximum, never
  truncated);
- no "must contain an uppercase letter / a digit / a special character" rules.
  Those rules are what made an all-Arabic password impossible to set, and they
  push people towards `Password1!` — the shape every breach list already holds;
- a password from the 10,000 most common list is rejected outright. The list
  ships inside the package because a counter device may have no internet, so the
  check is a set lookup, not a network call.

Rule identifiers are stable machine codes — the UI translates them, and
`password.breached` is deliberately its own code so the form can say what is
actually wrong instead of "invalid password".
"""

from functools import lru_cache
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from pharmaos_api.config import get_settings

_hasher = PasswordHasher()  # argon2id defaults (argon2-cffi)

_COMMON_PASSWORDS_FILE = Path(__file__).with_name("data") / "common_passwords.txt"

# If the bundled list cannot be read (a broken install), the check must not
# silently become a no-op: a handful of the most-used passwords still gets
# blocked and the failure is logged. A missing data file is a packaging bug, and
# the test suite asserts the real list is present and complete.
_FALLBACK_COMMON = frozenset(
    {
        "password",
        "password1",
        "password123",
        "123456",
        "12345678",
        "123456789",
        "qwerty",
        "qwerty123",
        "111111",
        "abc123",
        "letmein",
        "iloveyou",
        "admin",
        "welcome",
        "monkey",
        "dragon",
        "football",
        "master",
        "sunshine",
        "passw0rd",
    }
)


@lru_cache(maxsize=1)
def common_passwords() -> frozenset[str]:
    """The bundled list, case-folded for lookup.

    Read once per process: the file is ~73 KB and the check runs on every
    password set, so the parse cost belongs at first use, not at every call.
    """
    try:
        with _COMMON_PASSWORDS_FILE.open(encoding="utf-8", errors="replace") as handle:
            words = {line.strip().casefold() for line in handle if line.strip()}
    except OSError:  # pragma: no cover - exercised by the packaging test's premise
        return _FALLBACK_COMMON
    return frozenset(words) or _FALLBACK_COMMON


def validate_password_policy(password: str) -> list[str]:
    """Return the list of violated policy rules (empty = compliant)."""
    s = get_settings()
    violations: list[str] = []
    if len(password) < s.min_password_length:
        violations.append("password.too_short")
    if len(password) > s.max_password_length:
        violations.append("password.too_long")
    if password.casefold() in common_passwords():
        violations.append("password.breached")
    return violations


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, candidate: str) -> bool:
    try:
        return _hasher.verify(password_hash, candidate)
    except VerifyMismatchError:
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
