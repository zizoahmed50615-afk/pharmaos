"""Password policy + argon2id hashing (F-08 / ASVS 2.1)."""

from pathlib import Path

import pharmaos_api.security.data as data_pkg
from pharmaos_api.security.passwords import (
    common_passwords,
    hash_password,
    validate_password_policy,
    verify_password,
)


def test_length_is_the_requirement_and_nothing_else() -> None:
    # ASVS 2.1.9: no composition rules. An all-Arabic or all-lowercase passphrase
    # of the right length is compliant — the old uppercase/digit/special rules
    # rejected exactly these (2.1.4).
    assert validate_password_policy("كلمة سر طويلة جدا") == []
    assert validate_password_policy("correct horse battery") == []
    assert validate_password_policy("aaaaaaaaaaaa") == []
    assert validate_password_policy("K7!mQ2vT9zLp") == []


def test_a_password_shorter_than_twelve_is_rejected() -> None:
    assert "password.too_short" in validate_password_policy("Ab1!efghijk")  # 11
    assert validate_password_policy("Ab1!efghijkl") == []  # 12


def test_a_password_over_the_ceiling_is_rejected_not_truncated() -> None:
    # ASVS 2.1.2/2.1.3: 128 characters are accepted whole, 129 are refused.
    assert validate_password_policy("Aa1!" + "x" * 124) == []
    assert "password.too_long" in validate_password_policy("Aa1!" + "x" * 125)


def test_a_common_password_is_rejected_whatever_its_case() -> None:
    violations = validate_password_policy("qwerty123")
    assert "password.breached" in violations
    assert "password.too_short" in violations
    # Case folding does not buy a way past the list.
    assert "password.breached" in validate_password_policy("Qwerty123")


def test_the_bundled_breach_list_is_present_and_complete() -> None:
    # The check is offline by design, so a truncated or missing data file would
    # silently weaken the policy. Pin the real thing: the package ships ~10k
    # entries and the file is where the loader looks for it.
    words = common_passwords()
    assert len(words) >= 9000
    assert "password" in words
    assert "123456789" in words
    shipped = Path(data_pkg.__file__).with_name("common_passwords.txt")
    assert shipped.stat().st_size > 50_000


def test_hash_is_argon2id_and_verifies() -> None:
    h = hash_password("Sup3r@dmin!")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "Sup3r@dmin!") is True
    assert verify_password(h, "wrong-password") is False
