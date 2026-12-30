"""OS-keystore-backed secret storage (CLAUDE.md key-protection policy).

Production devices: secrets live in the operating-system store —
Windows DPAPI / macOS Keychain — accessed from Python via `keyring`
(the approved alternative to Electron safeStorage in CLAUDE.md).
.env carries only non-secret settings and key REFERENCES.

First run: keys are generated and stored in the secure store automatically.
An emergency copy of the keys is included in the ENCRYPTED backup (M9) —
without it, restore would be impossible (CLAUDE.md).

Non-production fallback: when no OS keyring backend exists (dev containers,
CI runners), secrets fall back to a 0600 file under ./.pharmaos-devkeys.
This fallback REFUSES to run in production (the spec forbids plaintext keys
on production devices).
"""

import concurrent.futures
import contextlib
import logging
import os
import secrets
from pathlib import Path

import keyring
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from keyring.errors import KeyringError

from pharmaos_api.config import get_settings

logger = logging.getLogger(__name__)

SERVICE_NAME = "pharmaos"
JWT_PRIVATE_KEY_NAME = "JWT_PRIVATE_KEY"
JWT_PUBLIC_KEY_NAME = "JWT_PUBLIC_KEY"
ENCRYPTION_KEY_NAME = "ENCRYPTION_KEY"
BACKUP_KEY_NAME = "BACKUP_ENCRYPTION_KEY"
RECOVERY_KEY_NAME = "BACKUP_RECOVERY_KEY"
CLOCK_HMAC_KEY_NAME = "LICENSE_CLOCK_HMAC_KEY"
# Device database password (installer decision 1): lives ONLY here — never in
# .env. Generated once by the first-run wizard, bundled (encrypted) inside
# every backup's keys.json so cross-device recovery is self-contained.
DB_PASSWORD_NAME = "DB_PASSWORD"  # noqa: S105  (a keystore entry NAME, not a password)
# The application role's own password (G-03/F-02): the API runs as `app_user`,
# which owns nothing and cannot disable a trigger. Kept separate from
# DB_PASSWORD so the owner credential exists only for migrations and restore.
DB_APP_PASSWORD_NAME = "DB_APP_PASSWORD"  # noqa: S105  (a keystore entry NAME)
#: The clock-chain append role (20261212002100). INSERT on one table and nothing
#: else - the credential is worthless for anything but appending to the chain.
CHAIN_WRITER_PASSWORD_NAME = "CHAIN_WRITER_PASSWORD"  # noqa: S105
# Shared secret the till gateway presents on every proxied request
# (docs/multi-till-lan-design-ar.md): the API believes X-PharmaOS-Till-Client
# only when this token matches. Generated on first use, never printed.
TILL_GATEWAY_TOKEN_NAME = "TILL_GATEWAY_TOKEN"  # noqa: S105  (a keystore entry NAME)
# Marker distinguishing an OWNER-IMPORTED recovery key from one auto-generated
# by a local backup: restore refuses to guess between them (decision 10).
BACKUP_KEY_IMPORTED_FLAG = "BACKUP_KEY_IMPORTED"
RECOVERY_KIT_CONFIRMED_FLAG = "BACKUP_RECOVERY_KIT_CONFIRMED"
# A durable acknowledgement that the owner has received the independent
# recovery root.  The key itself remains in the OS keystore; this marker only
# gates first-run completion and the persistent in-app warning.
BACKUP_KEY_EXPORTED_FLAG = "BACKUP_KEY_EXPORTED"

# Secrets that must survive an application upgrade. This is metadata only; the
# values are never returned by diagnostics or logs.
DEVICE_SECRET_NAMES = (
    DB_PASSWORD_NAME,
    DB_APP_PASSWORD_NAME,
    CHAIN_WRITER_PASSWORD_NAME,
    JWT_PRIVATE_KEY_NAME,
    JWT_PUBLIC_KEY_NAME,
    ENCRYPTION_KEY_NAME,
    BACKUP_KEY_NAME,
    CLOCK_HMAC_KEY_NAME,
)

# ANCHORED TO THE DATA DIR, NEVER TO THE CWD. A relative path here forked the store in
# two: starting the API from apps/api made a second, empty keystore, every licence path
# answered key_lost while the real key sat one directory up, and the lane lost a night.
_dev_data_dir = os.environ.get("PHARMAOS_DATA_DIR")
_DEV_STORE_DIR = (Path(_dev_data_dir) if _dev_data_dir else Path(".")) / ".pharmaos-devkeys"


def _configure_keyring_persist() -> None:
    """keyring's Windows backend defaults to CRED_PERSIST_ENTERPRISE, whose
    credential blob is capped at 256 bytes - SMALLER THAN A PEM KEY, so the
    JWT keypair write dies with CredWrite 1783 (found by the M2 smoke gate).
    A single-device app has no roaming use for ENTERPRISE: switch to
    LOCAL_MACHINE (blob limit 5*512 = 2560 bytes). No-op off Windows."""
    if os.name != "nt":
        return
    try:
        import importlib

        win32cred = importlib.import_module("win32ctypes.pywin32.win32cred")

        backend = keyring.get_keyring()
        backend._persist = win32cred.CRED_PERSIST_LOCAL_MACHINE  # type: ignore[attr-defined]
    except Exception:  # non-Windows keystore / fail backend - nothing to tune
        logger.debug("keyring persist override skipped", exc_info=True)


_configure_keyring_persist()


class KeystoreUnavailableError(RuntimeError):
    """No secure keystore available in production."""


def _dev_store_path(name: str) -> Path:
    return _DEV_STORE_DIR / name


def _dev_get(name: str) -> str | None:
    path = _dev_store_path(name)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return None


def _dev_set(name: str, value: str) -> None:
    # parents=True: a fresh machine has no data directory yet, and the first activation is exactly
    # when this store is first written. Without it the mkdir raises FileNotFoundError and the
    # activation path answers E-SYS-001 500 - a stack trace where a licensing answer belongs.
    _DEV_STORE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = _dev_store_path(name)
    path.write_text(value, encoding="utf-8")
    os.chmod(path, 0o600)


# A KEYRING READ HAS NO DEADLINE OF ITS OWN, AND THE BOOT HAS ONE. `keyring.get_password` is a
# synchronous call into the OS store. Measured 25 Dec 2026 with a backend that sleeps: the read
# waited the full duration and returned, so nothing cuts it short - and a backend that blocks
# (Windows Credential Manager, a locked Secret Service) blocks for as long as it likes. Above it,
# the desktop launcher waits 90 seconds for /api/v1/health and then gives up, so a hung keyring
# reads on screen as "PharmaOS did not start" with nothing connecting the two. Two numbers in the
# wrong order is a bug whatever else is decided about what a timeout MEANS, so the read gets a
# deadline well under the boot's patience, with one retry inside a total bound. What a timed-out
# read then means is a separate question (the licence keeps trading on the last verified state, in
# a state the product names, capped the way the device-mismatch window is capped); this constant
# only makes the call finite.
_KEYRING_READ_TIMEOUT_SECONDS = 5.0
_KEYRING_READ_ATTEMPTS = 2

#: How long the desktop launcher waits for /api/v1/health before it gives up. Mirrored here so the
#: two numbers are COMPARED IN CODE rather than in a comment: orchestrator.ts calls
#: `waitHttp(..., 90000, 'API')`, and a test reads that file and fails if the two drift - a comment
#: cannot notice when somebody changes the launcher.
_BOOT_PATIENCE_SECONDS = 90.0

#: The whole keyring read, retries included, must fit inside the boot's patience with room for the
#: rest of the boot. Asserted at import: a build whose keyring bound grew past this would hold the
#: launcher to its limit and read on screen as "PharmaOS did not start", the defect this prevents.
_KEYRING_BUDGET_SECONDS = _KEYRING_READ_TIMEOUT_SECONDS * _KEYRING_READ_ATTEMPTS
if _KEYRING_BUDGET_SECONDS >= _BOOT_PATIENCE_SECONDS / 3:  # pragma: no cover - a build-time guard
    raise RuntimeError(
        f"the keyring read budget ({_KEYRING_BUDGET_SECONDS:.0f}s) is not comfortably inside the "
        f"boot's patience ({_BOOT_PATIENCE_SECONDS:.0f}s): a hung keyring would hold the launcher "
        "to its limit"
    )


def _keyring_read_with_deadline(name: str) -> str | None:
    """`_keyring_read`, bounded. A timeout is raised as KeyringError so every caller's existing
    handling applies: fail closed in production, dev-store fallback in development.

    The worker thread cannot be killed, so a timed-out read leaves one thread behind. That is the
    honest cost of a synchronous OS call: the alternative is the boot waiting for ever, and a leaked
    thread is cheaper than a pharmacy that cannot open its till.
    """
    last: BaseException | None = None
    for attempt in range(_KEYRING_READ_ATTEMPTS):
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(_keyring_read, name)
            return future.result(timeout=_KEYRING_READ_TIMEOUT_SECONDS)
        except concurrent.futures.TimeoutError as exc:
            last = exc
            logger.warning(
                "OS keyring read timed out after %.1fs for %s (attempt %d of %d)",
                _KEYRING_READ_TIMEOUT_SECONDS,
                name,
                attempt + 1,
                _KEYRING_READ_ATTEMPTS,
            )
        finally:
            executor.shutdown(wait=False)
    raise KeyringError(f"keystore read timed out for {name}") from last


def get_secret(name: str) -> str | None:
    """Read a secret from the OS keystore, falling back to the dev store."""
    try:
        value = _keyring_read_with_deadline(name)
        if value is not None:
            return value
    except KeyringError as exc:
        logger.warning("OS keyring unavailable while reading %s", name)
        if get_settings().is_production:
            # A failed READ is not "no such secret": returning None here would
            # let callers treat a transient keyring error as a missing key
            # (license key_lost, first-run key generation). Fail closed.
            raise KeystoreUnavailableError(f"keystore read failed for {name}") from exc
    if get_settings().is_production:
        return None
    return _dev_get(name)


def set_secret(name: str, value: str) -> None:
    """Write a secret to the OS keystore (dev-store fallback outside production)."""
    try:
        _keyring_write(name, value)
        return
    except KeyringError:
        pass
    except Exception as exc:  # win32ctypes raises raw pywintypes.error, not KeyringError
        if get_settings().is_production:
            raise KeystoreUnavailableError(f"keystore write failed: {exc}") from exc
        logger.warning("OS keyring write failed (%s) - using 0600 dev-store for %s", exc, name)
        _dev_set(name, value)
        return
    if get_settings().is_production:
        raise KeystoreUnavailableError(
            "No OS keystore available - refusing to store secrets in plaintext "
            "on a production device."
        ) from None
    logger.warning("OS keyring unavailable - using 0600 dev-store for %s", name)
    _dev_set(name, value)


# Windows Credential Manager rejects CredWrite blobs above a practical limit
# we measured at 1280 bytes (found by the M2 smoke gate: the JWT private-key
# PEM is ~1679 chars). Larger secrets are split across sibling credentials
# ("NAME.parts" holds the count; "NAME.part0..N-1" the chunks) transparently.
_KEYRING_CHUNK_SIZE = 1000


def _keyring_read(name: str) -> str | None:
    parts = keyring.get_password(SERVICE_NAME, f"{name}.parts")
    if parts is None:
        return keyring.get_password(SERVICE_NAME, name)
    count = int(parts)
    chunks = []
    for i in range(count):
        chunk = keyring.get_password(SERVICE_NAME, f"{name}.part{i}")
        if chunk is None:
            raise KeystoreUnavailableError(
                f"keystore credential {name} is incomplete (part {i} missing)"
            )
        chunks.append(chunk)
    return "".join(chunks)


def _keyring_write(name: str, value: str) -> None:
    chunks = [value[i : i + _KEYRING_CHUNK_SIZE] for i in range(0, len(value), _KEYRING_CHUNK_SIZE)]
    if len(chunks) > 1:
        keyring.set_password(SERVICE_NAME, f"{name}.parts", str(len(chunks)))
        for i, chunk in enumerate(chunks):
            keyring.set_password(SERVICE_NAME, f"{name}.part{i}", chunk)
        # Rewrite from small to large: drop the single-credential copy.
        with contextlib.suppress(KeyringError):
            keyring.delete_password(SERVICE_NAME, name)
    else:
        # Single-credential layout: clear any previous chunk marker.
        with contextlib.suppress(KeyringError):
            keyring.delete_password(SERVICE_NAME, f"{name}.parts")
        keyring.set_password(SERVICE_NAME, name, value)


def _keyring_clear(name: str) -> None:
    # Chunked layout keeps at most a handful of parts for our secrets
    # (largest is the ~1.7KB PEM = 2 chunks); sweep a generous fixed range.
    targets = (name, f"{name}.parts") + tuple(f"{name}.part{i}" for i in range(8))
    for target in targets:
        with contextlib.suppress(KeyringError):
            keyring.delete_password(SERVICE_NAME, target)


def _refuse_secret_regeneration(name: str) -> None:
    """Prevent silent key replacement on an already-provisioned device.

    A missing JWT/encryption/backup key after provisioning is a recovery event,
    not a first-run event. Generating a replacement would make existing tokens,
    encrypted fields, or backups unreadable while appearing to succeed.
    """

    # The PostgreSQL cluster is the durable, non-secret provisioning marker.
    # A DB_PASSWORD entry by itself is not enough: after an interrupted or
    # partial reinstall, the old password may survive while the cluster and
    # the other device keys do not. In that state there is no database to
    # decrypt, so first-run provisioning must be allowed to complete instead
    # of crashing on a missing JWT key. Once PG_VERSION exists, regeneration
    # remains forbidden because it could make existing data unreadable.
    from pharmaos_api.config import default_data_dir

    # A DEVICE THAT REACHES THIS WITH NO RECOVERY KEY HAS NO IN-PRODUCT ROUTE TO A FIRST BACKUP, AND
    # THAT IS A RECORDED DECISION, NOT AN OVERSIGHT (30 December 2026). Since device-init provisions
    # the recovery key with the other secrets, a fresh device never gets here; the only ways in
    # are a device provisioned by a build older than that change, or a wiped keystore. No device has
    # shipped, so no customer can be in that state, and no escape hatch is built for a state nobody
    # can occupy.
    #
    # WHEN ONE IS NEEDED - a pilot machine provisioned from an older build, before its first
    # backup - the route out is an explicitly named operator command in which they state they hold
    # no archive they need to open, with the consequence printed before it runs. It must never be
    # automatic and never on a path a normal backup can fall into: a key generated while the
    # cluster exists makes every off-device archive unopenable, and this device cannot see those
    # archives to warn about them. That is the whole reason this guard exists.
    marker = default_data_dir() / "pgdata" / "PG_VERSION"
    if get_settings().is_production and marker.is_file():
        # Say where it looked and what it found, in the one line an operator will
        # read. "Missing key" without the store is a support call; the store and the
        # marker together say whether this is the wrong Windows account, a wiped
        # keystore, or a device whose data directory moved.
        raise KeystoreUnavailableError(
            f"device keystore entry {name} is missing from {SERVICE_NAME} "
            f"(the OS keystore, read for this Windows account) while a database "
            f"cluster is present at {marker}; this is a recovery event, not a first "
            "run - restore the device keys or an encrypted backup instead of "
            "generating a replacement"
        )


def ensure_jwt_keypair() -> tuple[str, str]:
    """Return (private_pem, public_pem), generating & storing them on first run."""
    private_pem = get_secret(JWT_PRIVATE_KEY_NAME)
    public_pem = get_secret(JWT_PUBLIC_KEY_NAME)
    if private_pem and public_pem:
        return private_pem, public_pem
    _refuse_secret_regeneration(JWT_PRIVATE_KEY_NAME)

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    set_secret(JWT_PRIVATE_KEY_NAME, private_pem)
    set_secret(JWT_PUBLIC_KEY_NAME, public_pem)
    logger.info("Generated new RS256 JWT keypair and stored it in the keystore.")
    return private_pem, public_pem


def get_encryption_key() -> bytes | None:
    """The field-encryption key if this device already holds one, else None.

    A READ PATH MUST NEVER CREATE A SECRET. `ensure_encryption_key` generates on a device
    that has none, which is right on the write path of a first run and wrong on a lookup: a
    device that lost its key would silently start a second digest space, every national ID
    already stored would stop being findable, and the search meant to prevent a duplicate
    would be the thing that creates one. Callers that only look something up use this.
    """
    stored = get_secret(ENCRYPTION_KEY_NAME)
    return bytes.fromhex(stored) if stored else None


def ensure_encryption_key() -> bytes:
    """Return the 32-byte AES-256 field-encryption key, generating on first run."""
    stored = get_secret(ENCRYPTION_KEY_NAME)
    if stored:
        return bytes.fromhex(stored)
    _refuse_secret_regeneration(ENCRYPTION_KEY_NAME)
    key = os.urandom(32)
    set_secret(ENCRYPTION_KEY_NAME, key.hex())
    logger.info("Generated new AES-256 field-encryption key and stored it in the keystore.")
    return key


def ensure_backup_key() -> bytes:
    """Return the INDEPENDENT 32-byte backup-encryption key (CLAUDE.md:
    backups are always encrypted with a key separate from the field key).

    Generating on first backup is legitimate; RESTORE paths must never call
    this — they use get_backup_key() so a missing key fails loudly instead of
    silently creating one that can never decrypt the backup (decision 10)."""
    stored = get_secret(BACKUP_KEY_NAME)
    if stored:
        return bytes.fromhex(stored)
    _refuse_secret_regeneration(BACKUP_KEY_NAME)
    key = os.urandom(32)
    set_secret(BACKUP_KEY_NAME, key.hex())
    logger.info("Generated new AES-256 backup-encryption key and stored it in the keystore.")
    return key


def ensure_recovery_key() -> bytes:
    """Return the 32-byte RECOVERY key that wraps the archive's key bundle.

    A second secret, deliberately not the backup key: the backup key encrypts
    db.dump and lives on the device, so a stolen device plus a stolen archive
    would be enough without this. The recovery key is generated at the first
    backup, printed once as the pharmacy's kit, and kept in their safe.

    Generating on first backup is legitimate; restore paths must use
    get_recovery_key() so a missing key fails loudly instead of quietly making
    one that can never open the archive."""
    stored = get_secret(RECOVERY_KEY_NAME)
    if stored:
        return bytes.fromhex(stored)
    _refuse_secret_regeneration(RECOVERY_KEY_NAME)
    key = os.urandom(32)
    set_secret(RECOVERY_KEY_NAME, key.hex())
    logger.info("Generated new recovery key for backup key envelopes.")
    return key


def get_recovery_key() -> bytes | None:
    """Non-generating read of the recovery key (restore paths)."""
    stored = get_secret(RECOVERY_KEY_NAME)
    return bytes.fromhex(stored) if stored else None


def set_recovery_key(key: bytes) -> None:
    """Store a recovery key the owner already holds (import-recovery-kit)."""
    if len(key) != 32:
        raise ValueError("the recovery key must be exactly 32 bytes")
    set_secret(RECOVERY_KEY_NAME, key.hex())


def mark_recovery_kit_confirmed() -> None:
    """Record that the owner has confirmed they hold the printed kit."""
    set_secret(RECOVERY_KIT_CONFIRMED_FLAG, "1")


def recovery_kit_confirmed() -> bool:
    return get_secret(RECOVERY_KIT_CONFIRMED_FLAG) == "1"


def get_backup_key() -> bytes | None:
    """Non-generating read of the backup-encryption key (restore paths)."""
    stored = get_secret(BACKUP_KEY_NAME)
    return bytes.fromhex(stored) if stored else None


def mark_backup_key_imported() -> None:
    """Record that the current backup key came from the owner's offline copy."""
    set_secret(BACKUP_KEY_IMPORTED_FLAG, "1")
    mark_backup_key_exported()


def backup_key_imported() -> bool:
    return get_secret(BACKUP_KEY_IMPORTED_FLAG) == "1"


def mark_backup_key_exported() -> None:
    """Record that the owner has been given the recovery key."""
    set_secret(BACKUP_KEY_EXPORTED_FLAG, "1")


def backup_key_exported() -> bool:
    return get_secret(BACKUP_KEY_EXPORTED_FLAG) == "1"


def get_db_app_password() -> str | None:
    """The application role's password — absent until provisioning sets it."""
    return get_secret(DB_APP_PASSWORD_NAME)


def set_db_app_password(password: str) -> None:
    set_secret(DB_APP_PASSWORD_NAME, password)


def get_chain_writer_password() -> str | None:
    """The clock-chain append role's password - absent until provisioning sets it."""
    return get_secret(CHAIN_WRITER_PASSWORD_NAME)


def set_chain_writer_password(password: str) -> None:
    set_secret(CHAIN_WRITER_PASSWORD_NAME, password)


def get_db_password() -> str | None:
    """The device database password — absent until the first-run wizard
    provisions it. The runtime builds DATABASE_URL from it (decision 1)."""
    return get_secret(DB_PASSWORD_NAME)


def set_db_password(password: str) -> None:
    set_secret(DB_PASSWORD_NAME, password)


def get_till_gateway_token() -> str | None:
    """The till-gateway shared secret, or None when it was never created."""
    return get_secret(TILL_GATEWAY_TOKEN_NAME)


def ensure_till_gateway_token() -> str:
    """Return the gateway secret, generating it once on first use.

    A missing gateway token on a provisioned device is the same recovery event as a
    missing key: a fresh token would silently lock every till out of the gateway that
    still holds the old one."""
    existing = get_till_gateway_token()
    if existing:
        return existing
    _refuse_secret_regeneration(TILL_GATEWAY_TOKEN_NAME)
    token = secrets.token_urlsafe(32)
    set_secret(TILL_GATEWAY_TOKEN_NAME, token)
    return token


def delete_secret(name: str) -> None:
    """Remove a secret (restore rollback: undo an import after a failed swap)."""
    with contextlib.suppress(KeyringError):
        _keyring_clear(name)
    if not get_settings().is_production:
        path = _dev_store_path(name)
        if path.is_file():
            path.unlink()


def durable_clock_key_path() -> Path:
    """Where the last link of the clock-key chain lives: the DATA DIR, never the cwd."""
    raw = os.environ.get("PHARMAOS_DATA_DIR")
    base = Path(raw) if raw else Path(".")
    return base / "licence-clock.key"


def get_or_create_clock_hmac_key() -> tuple[bytes | None, str]:
    """Resolve the clock key through a chain whose LAST LINK IS DURABLE.

    keyring -> <data_dir>/licence-clock.key (created once, 0600, fsync'd, never
    regenerated) -> refuse, with the source named.

    WHY THIS EXISTS. The previous resolution generated a fresh key with os.urandom()
    whenever the OS keyring had none - and on Linux there is no keyring. So every
    process got a different key, an intact chain failed to verify on the next boot,
    and the product told a pharmacist who had done nothing that they had tampered
    with their own licence. A key that changes per process is not a key; and a
    failure to resolve one is not evidence of tampering. The caller distinguishes
    the two: None here means "this machine cannot hold the key", not "someone
    rolled the chain back".
    """
    stored = get_secret(CLOCK_HMAC_KEY_NAME)
    if stored is not None:
        return bytes.fromhex(stored), "keyring"
    path = durable_clock_key_path()
    try:
        if path.is_file():
            key = bytes.fromhex(path.read_text(encoding="utf-8").strip())
            if len(key) == 32:
                return key, "file"
            logger.error("licence clock key file is not a 32-byte key: %s", path)
            return None, "file-corrupt"
        key = secrets.token_bytes(32)
        # 0o700 on the directory the key lands in: the same intent _dev_set states for the dev
        # store, and this is the call that creates the data directory on a fresh machine. Without it
        # the
        # directory that holds the clock key comes out 0755 and any local user can list it.
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(key.hex())
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(path, 0o600)
        return key, "file-created"
    except OSError as exc:
        logger.error("licence clock key could not be resolved durably (%s)", exc)
        return None, "unavailable"


def _read_durable_clock_key() -> bytes | None:
    """Read <data_dir>/licence-clock.key, or None when it is absent or unusable."""
    path = durable_clock_key_path()
    try:
        if not path.is_file():
            return None
        key = bytes.fromhex(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError) as exc:
        logger.error("licence clock key file could not be read (%s)", exc)
        return None
    if len(key) != 32:
        logger.error("licence clock key file is not a 32-byte key: %s", path)
        return None
    return key


def get_clock_hmac_key() -> bytes | None:
    """Return the 32-byte license clock-HMAC key, or None when absent.

    keyring -> dev store -> <data_dir>/licence-clock.key. THE FILE IS A READ PATH, NOT
    ONLY A WRITE PATH. It used to be written once by get_or_create_clock_hmac_key()
    and never read again, and that function is only reached in the no-local-state
    branch - so on a keyring-less device (Linux, the target) every boot after the
    first found no key, took the key_lost branch before the file was ever consulted,
    and told a pharmacist who had done nothing that their licence was lost. The file
    exists precisely for that device; a durable fallback nothing reads is not durable.

    The P4 §3 virgin check lives in pharmaos_api.licensing (it must inspect the
    chain/external stores before deciding): missing key + existing state is
    `key_lost` (E-LIC-008) and must NEVER regenerate here."""
    stored = get_secret(CLOCK_HMAC_KEY_NAME)
    if stored is not None:
        return bytes.fromhex(stored)
    return _read_durable_clock_key()


def set_clock_hmac_key(key: bytes) -> None:
    """Store a 32-byte license clock-HMAC key (first-run generation, backup
    `import-keys`, or owner-initiated key rotation — P4 §3)."""
    set_secret(CLOCK_HMAC_KEY_NAME, key.hex())


def device_secret_health() -> dict[str, bool]:
    """Return presence-only health for the device keystore.

    The result is intentionally boolean-only: secret values never leave this
    module. A secret that is simply absent reports False. In production a
    FAILED keyring read is NOT "absent": get_secret fails closed and this raises
    KeystoreUnavailableError (message names the secret, never its value) so that
    diagnostics and upgrade preflight cannot report a broken keystore as healthy
    or as merely unprovisioned. Callers map it to DIAGNOSTIC_DEVICE_KEYSTORE.
    """

    return {name: bool(get_secret(name)) for name in DEVICE_SECRET_NAMES}
