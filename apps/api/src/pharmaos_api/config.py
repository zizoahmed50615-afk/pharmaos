"""Application settings.

.env carries ONLY non-secret configuration (CLAUDE.md secrets policy).
Critical secrets (JWT keys, ENCRYPTION_KEY, DB_PASSWORD, backup key) come
from the OS keystore via pharmaos_api.security.keystore — never from .env.

Runtime path contract (installer M1, decisions 3/4):
- PHARMAOS_ENV_FILE / PHARMAOS_DATA_DIR make every path independent of the
  CWD (Task Scheduler, Electron, CLI, PowerShell all resolve identically)
  via a custom dotenv settings source — the static `env_file=` in
  model_config is a CWD-relative constant and cannot do this.
- PRODUCTION is fail-closed: the environment name is read from the process
  environment ONLY (the device launcher sets it before any child starts),
  the data dir and env file are FIXED (C:\\ProgramData\\PharmaOS whatever
  the user's shell exports), and an explicit DATABASE_URL is REJECTED —
  the device runtime builds its URL from the keystore DB_PASSWORD.
"""

import logging
import os
import sys
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from pharmaos_api import printer_context

logger = logging.getLogger(__name__)

# Dev/CI fallback when nothing else is configured (docker-compose parity).
_DEV_DATABASE_URL = "postgresql://pharmaos:pharmaos@localhost:5432/pharmaos"
_PRODUCTION_DATA_DIR_NAME = "PharmaOS"


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class ConfigError(RuntimeError):
    """Runtime configuration is inconsistent — fail fast with a clear cause."""


def process_env_name() -> str:
    """The environment name, from the process environment only.

    Fail-closed: a missing PHARMAOS_ENV means production (no dev keystore,
    no dev database fallback, fixed device paths). Local dev shells must
    export PHARMAOS_ENV=development explicitly — a .env file value alone
    does not affect path resolution (decision 3).

    A FROZEN BUILD RUNS IN PRODUCTION ONLY (2026-12-26). Measured with a keyring backend
    that raises:
    the bundled exe run with PHARMAOS_ENV=development wrote a plaintext 0600 dev store holding the
    database password, the JWT key and the backup key, accepted a DATABASE_URL it would otherwise
    refuse, and moved the data dir to the CWD - so one environment variable, set by anyone with
    local access, undid every one of those decisions. The check is on ``sys.frozen`` rather than on
    a build-time default, because a default is a value the environment can still change. A source
    checkout keeps development: local work does not go through a frozen binary.
    """
    name = os.environ.get("PHARMAOS_ENV", "production")
    if getattr(sys, "frozen", False) and name != "production":
        raise ConfigError(
            f"PHARMAOS_ENV={name!r} is refused: this is a frozen build and a frozen build runs in "
            "production only. Outside production the keystore falls back to a plaintext dev store, "
            "so allowing this here would let anyone with local access read the database password, "
            "the JWT key and the backup key by setting one environment variable. Development mode "
            "is for a source checkout."
        )
    return name


def is_production_process() -> bool:
    return process_env_name() == "production"


def license_state_dir() -> Path:
    """Where licence state that must outlive a database restore is kept.

    The high-water mark, the revocation mirror and the restore-review marker used
    to live in pgdata because that directory is outside the database and outside
    a restore. But pgdata belongs to the PostgreSQL service account: the launcher
    has to re-grant the daily user Modify across the whole tree at every boot, and
    a licence artefact in there is exactly what made that grant fail on a real
    install (install run of 13 Dec 2026, ".license-highwater: Access is denied").
    The installer creates this directory and grants it, so the files stay outside
    the database without living in the cluster's home.
    """
    return default_data_dir() / "license-state"


def default_data_dir() -> Path:
    """Device data root (pgdata/backups/logs/.env live under it).

    Production: FIXED %ProgramData%\\PharmaOS — a user's shell cannot
    redirect it. Dev/CI: PHARMAOS_DATA_DIR or the CWD.
    """
    if is_production_process():
        # PROGRAMDATA is the canonical name; Windows env lookup is
        # case-insensitive so this resolves on every device.
        program_data = os.environ.get("PROGRAMDATA") or "C:\\ProgramData"
        return Path(program_data) / _PRODUCTION_DATA_DIR_NAME
    raw = os.environ.get("PHARMAOS_DATA_DIR")
    return Path(raw).expanduser() if raw else Path.cwd()


def runtime_env_file() -> Path:
    """The .env the settings loader reads. Production: the fixed device path
    (env-provided PHARMAOS_ENV_FILE is ignored — decision 3)."""
    if is_production_process():
        return default_data_dir() / ".env"
    raw = os.environ.get("PHARMAOS_ENV_FILE")
    return Path(raw).expanduser() if raw else Path(".env")


# Hosts that mean "every interface". A comparison set, not a bind address.
_WILDCARD_LISTEN_HOSTS = frozenset({"", "0.0.0.0", "::", "[::]", "*"})  # noqa: S104


def listen_parts(value: str) -> tuple[str, int | None]:
    """Split a Caddy listen address into (host, port); an empty host means all."""
    text = (value or "").strip()
    if not text:
        return "", None
    host, sep, port = text.rpartition(":")
    if not sep:
        return text.lower(), None
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        return host.lower(), int(port)
    except ValueError:
        return host.lower(), None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file_encoding="utf-8", extra="ignore")

    # Environment: development | test | production.
    # Fail-closed default: production. Dev shells export PHARMAOS_ENV explicitly.
    pharmaos_env: str = "production"

    # Explicit DATABASE_URL override — dev/CI/docker only. Production REJECTS
    # it (fail-closed, decision 3); the device builds its URL from the
    # keystore DB_PASSWORD instead (decision 1 — the password is never in .env).
    database_url: str = ""

    # URL components used when building from the keystore (device runtime).
    db_host: str = "127.0.0.1"
    db_port: int = 5433
    db_name: str = "pharmaos"
    db_user: str = "pharmaos"

    # The least-privilege role the API runs as once the switch is complete (G-03).
    # Its password is device state, never part of a backup: the provisioning step
    # sets it from here, and an empty value leaves the role unable to log in.
    db_app_user: str = "app_user"
    db_app_password: str = ""

    # Bundled PostgreSQL binaries directory (the installer points this at
    # <install>\\resources\\pg\\bin). Empty = resolve from PATH (dev/CI).
    pg_bin_dir: str = ""

    # Minimum Android build the API will serve (plan §7.4, G16). Empty = no gate.
    # Checked at mobile login and refresh; an older build gets E-MOB-007 (426).
    # Set it below the version actually published, or the app locks itself out.
    min_app_version: str = ""

    # The pharmacy's LOCAL time zone (P3-M7 root fix). Every local-day semantic
    # in the product (Z-report, daily invoice sequences, report date windows,
    # CURRENT_DATE) resolves through the DB session's TimeZone — a docker PG
    # defaults to UTC, so a sale at 00:30 local would land on the WRONG day and
    # "today" reports would silently go empty. The session timezone is forced
    # to this IANA zone on every connection (db.py); it must match the device's
    # clock (Africa/Cairo = the primary market).
    device_timezone: str = "Africa/Cairo"

    # The market the books are kept for. Normally the same zone as the device, and
    # when it is not, the product does not "fix" anything: it prints the device's
    # local time (a receipt that disagrees with the day's takings is worse) and says
    # so, in the log on every receipt and once per session in the app's status line.
    # A till whose Windows clock was set to UTC is a realistic pharmacy; an auditor
    # finding a receipt two hours off is not a realistic outcome to accept quietly.
    market_timezone: str = "Africa/Cairo"

    # Bind address — CLAUDE.md security: local API listens on 127.0.0.1 ONLY.
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # --- EDA dispense reporting (EPTTS) ---------------------------------------
    # OFF by default. The flag gates REPORTING - the drain that submits events to the national
    # system - not the local record: a dispense row is written either way, so a pharmacy that
    # registers with EDA later still has its own history instead of a hole. Turning it on without
    # a location code and real credentials does not report anything: it leaves the queue pending
    # with a stated reason (see services/compliance/tt_service.py).
    eda_tt_reporting_enabled: bool = False
    #: Real EDA reporting endpoint. Unset (the default) means the local simulator is the adapter -
    #: and production refuses a simulator outright (fail-closed), so "unset" can never be mistaken
    #: for a working integration.
    eda_tt_api_base: str | None = None

    #: How long a queued e-receipt may sit before the health dashboard calls it stalled. The drain
    #: runs every 15 minutes, so an hour is four missed runs: long enough not to cry wolf over one
    #: slow pass, short enough to catch a machine whose scheduled task never registered.
    compliance_stall_seconds: int = 3600

    # HOW OFTEN THE DERIVED INVENTORY CACHE IS RE-DERIVED (19 Dec). The cache is repaired at
    # boot and on this cadence, so this interval IS the bound on a stale cache: a drift written
    # from outside the product - a support fix in SQL, a partial restore, a hand-run script -
    # stays on the inventory list's number, its low-stock filter and the shortage trigger for
    # up to one interval. 900 s is the default and nothing behaves differently for anyone who
    # never sets it; the field exists so an operator who wants a tighter bound can have one,
    # and so the cadence is testable without waiting fifteen minutes. The task floors it at 60.
    inventory_cache_sweep_seconds: int = 900
    # --- the expiry sweep, on a cadence rather than at boot -------------------
    # The sweep ran at boot and by CLI only, so a pharmacy that leaves its server up for a
    # month quarantined nothing for a month and had no way to know: a boot-time task sits in
    # front of nobody. 86400 s (daily) is the default; the task floors it at 60 so a typo
    # cannot turn it into a busy loop. Nothing changes for an operator who never sets it.
    expiry_sweep_seconds: int = 86400
    # --- ETA e-receipt (real submission) ------------------------------------
    # Everything here is per-pharmacy and issued to the pharmacy as taxpayer, so it is
    # configuration, not product defaults: unset means "not enrolled yet", never "guess one".
    # Sources: sdk.invoicing.eta.gov.eg/ereceiptapi/01-authenticate-pos/ (identity host, client id,
    # the four POS headers) and /toolkit/config/ (pre-production vs production hosts).
    # The client SECRET and the pre-shared key are NOT here: they are secrets and live in the OS
    # keystore as ETA_CLIENT_SECRET and ETA_PRESHARED_KEY (see the header of this module).
    eta_identity_url: str | None = None
    eta_api_url: str | None = None
    eta_portal_url: str | None = None
    eta_client_id: str | None = None
    eta_pos_serial: str | None = None
    eta_pos_os_version: str | None = None
    eta_pos_model_framework: str | None = None
    eta_timeout_seconds: float = 30.0
    #: The total at which a walk-in buyer - a natural person with no id on the payload - must
    #: give a national ID before ETA will take the receipt. It is a setting and NOT a figure in
    #: the law, so it lives here and never in the adapter; 150000 is the value this device has
    #: been sending, kept as the default so the field changes nothing until someone sets it.
    eta_national_id_threshold: Decimal = Decimal("150000")
    #: Development only. The local ETA/EDA simulator is unreachable unless this is set, so a
    #: missing credential cannot silently fall back to a simulator that "accepts" receipts: the
    #: default must be the state a production device is in, and that state has no simulator.
    compliance_simulator_enabled: bool = False

    # --- Multi-till gateway (opt-in; docs/multi-till-lan-design-ar.md) -------
    # Off by default: one till on the pharmacy machine, API on 127.0.0.1.
    # Turning this on does NOT move the API off loopback. The only LAN-facing
    # process is Caddy, the same TLS terminator the mobile path already uses;
    # it proxies to the local web server, which proxies /api/v1 to the
    # loopback API. A pharmacy with two tills opens two browsers at
    # https://<server-lan-ip>:8443 instead of installing a second stack.
    till_gateway_enabled: bool = False
    #: Caddy listen address for the till gateway. Deliberately NOT :8443: that
    #: is the mobile gateway's port, and two gateways cannot share a socket.
    till_gateway_listen: str = ":9443"
    #: The local web server (Next.js standalone) the gateway proxies to.
    till_web_upstream: str = "127.0.0.1:3000"
    #: Where the generated till Caddyfile is written (0600). Default:
    #: <data dir>/caddy/Caddyfile.tills, next to Caddy's own config. The
    #: allowlist is deliberately NOT a setting: it is the set of active tills
    #: (services/till_gateway_service.py), so a device cannot be admitted by an
    #: environment variable that the till registry does not know about.
    till_caddyfile_path: Path | None = None
    #: The installer's reload helper: one fixed executable that restarts the
    #: Caddy service and exits 0 only once the gateway is serving again. The API
    #: runs `<helper> reload <caddyfile>` with no shell and a timeout, so nothing
    #: here is a command line an operator composes. No helper installed means a
    #: change that moves the allowlist is refused
    #: (installer/till-gateway/Install-TillGatewayHelper.ps1 puts it in <data>/till-gateway).
    till_caddy_helper: Path | None = None
    till_caddy_reload_timeout_seconds: float = 30.0

    # JWT (CLAUDE.md mandatory settings)
    jwt_algorithm: str = "RS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_hours: int = 7 * 24

    # Password policy (F-08 / ASVS 2.1). Length is the only composition rule:
    # 12 minimum, 128 maximum with no truncation, plus a check against the
    # bundled 10k common-password list. The old uppercase/digit/special rules are
    # gone — they rejected all-Arabic passwords (2.1.4) and ASVS 2.1.9 forbids
    # them. Changing the floor does NOT lock anyone out: the policy runs when a
    # password is set, never at login, so an existing shorter password keeps
    # working until that person changes it.
    min_password_length: int = 12
    max_password_length: int = 128
    max_login_attempts: int = 5
    lockout_minutes: int = 15

    # Login rate limit (CLAUDE.md: login 5/minute)
    login_rate_limit_per_minute: int = 5

    # Cookies
    cookie_secure: bool = False  # True in cloud (HTTPS); local device is localhost HTTP
    access_cookie_name: str = "pharmaos_access"
    refresh_cookie_name: str = "pharmaos_refresh"
    csrf_cookie_name: str = "pharmaos_csrf"

    # Country/currency defaults (Egypt per CLAUDE.md; configurable per branch)
    country_code: str = "EG"
    default_currency: str = "EGP"

    # Receipt printer (P1-M9) — device-local, non-secret. Network ESC/POS
    # (JetDirect port 9100); the Electron USB transport is a later hardware item.
    printer_host: str | None = None
    printer_port: int = 9100
    printer_timeout_seconds: float = 5.0
    # Printer model as sold (e.g. "XP-N160II", "RP335"). Selects the Arabic
    # strategy in printing/capabilities.py: an unknown or unverified model
    # renders Arabic as a raster image, which every ESC/POS printer prints.
    printer_model: str | None = None

    # Backup retention (release-prep phase 2): how many newest backups the
    # daily `backup create` keeps on the device (older ones are pruned).
    backup_keep_count: int = 14
    # Optional second local destination (USB drive, external disk, or a
    # network-backed folder). It is deliberately a path, not a secret.
    backup_secondary_path: Path | None = None
    # Take an encrypted backup before applying pending migrations on an
    # existing database (R-05). On failure the migrations are NOT applied.
    # Turning it off is an explicit, logged operator decision.
    pre_migration_backup: bool = True
    # Wave 1 §2: the device refuses to stay quiet about a nearly-full disk or
    # an ageing backup. Both are operator-tunable and non-secret.
    disk_free_min_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GiB
    backup_max_age_hours: float = 36.0

    # --- Mobile gateway (plan §4.3, §5.2) -----------------------------------
    #: The LAN URL the phone dials (Caddy terminates TLS on :8443). Empty until
    #: M0ب provisions the gateway; pairing cannot build a QR before it is set.
    mobile_gateway_url: str = ""
    #: Caddy listen address for the mobile gateway. Checked against
    #: TILL_GATEWAY_LISTEN so the two gateways can never bind the same socket.
    mobile_gateway_listen: str = ":8443"
    #: PEM file of the PharmaOS root certificate the phone must pin.
    mobile_root_cert_path: Path | None = None
    # Local offline DDI package. Empty means the API reports the check as
    # unavailable/incomplete; it never falls back to a network lookup.
    ddi_dataset_dir: str = ""
    # Development-only technical trial mode. It can show source-backed
    # warning-only records, but can never block a sale or activate production.
    ddi_test_mode: bool = False

    # Statement deadlines for schema migrations (boot and the post-restore
    # phase). Server-side on purpose: the server cancels the statement, aborts
    # its transaction, releases its locks and records the reason in its own log,
    # which a client-side cancel cannot promise. A migration that exceeds either
    # limit is a migration to look at, not one to wait on: without a deadline a
    # blocked statement waits forever, and after a restore swap that leaves the
    # device on a restored cluster with the schema half-way between two versions
    # and nobody watching. lock_timeout is deliberately much shorter than
    # statement_timeout so a lock wait is reported as contention (55P03) rather
    # than as a slow statement (57014).
    migration_statement_timeout_seconds: int = 300
    migration_lock_timeout_seconds: int = 30

    @property
    def resolved_database_url(self) -> str:
        """The URL the runtime actually connects with.

        Precedence: an explicit DATABASE_URL wins in dev/CI/docker; on a
        production device it is REJECTED (a user shell must not be able to
        redirect the runtime to another database). With no explicit URL the
        URL is built from the keystore DB_PASSWORD; in production a missing
        password means first-run never completed — fail loudly. Dev keeps the
        docker-compose default so `docker compose up` keeps working.
        """
        if self.database_url:
            if self.is_production:
                raise ConfigError(
                    "DATABASE_URL must not be set on a production device — the "
                    "runtime builds it from the keystore DB_PASSWORD (fail-closed)."
                )
            return self.database_url

        from pharmaos_api.security import keystore  # local: keystore imports config

        # F-02: the runtime connects as the APPLICATION role, which owns nothing
        # and cannot disable a trigger — that is what makes the REVOKEs real.
        # The owner credential is still required (migrations, restore), so a
        # device without the application password falls back to it and says so.
        app_password = keystore.get_db_app_password()
        if app_password:
            return (
                f"postgresql://{self.db_app_user}:{quote(app_password, safe='')}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )

        password = keystore.get_db_password()
        if password:
            logger.warning(
                "DB_APP_PASSWORD is missing from the keystore — the runtime is "
                "connecting as the database OWNER (%s); run role provisioning to "
                "switch it to %s",
                self.db_user,
                self.db_app_user,
            )
            return (
                f"postgresql://{self.db_user}:{quote(password, safe='')}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )
        if self.is_production:
            raise ConfigError(
                "DB_PASSWORD is missing from the keystore — first-run setup has "
                "not completed on this device (open PharmaOS to run setup)."
            )
        return _DEV_DATABASE_URL

    @property
    def owner_database_url(self) -> str:
        """The OWNER URL: migrations, role provisioning and cluster restore only.

        Never used by the serving runtime — that is the whole point of F-02.
        """
        if self.database_url:
            return self.database_url

        from pharmaos_api.security import keystore

        password = keystore.get_db_password()
        if password:
            return (
                f"postgresql://{self.db_user}:{quote(password, safe='')}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}"
            )
        if self.is_production:
            raise ConfigError(
                "DB_PASSWORD is missing from the keystore — first-run setup has "
                "not completed on this device (open PharmaOS to run setup)."
            )
        return _DEV_DATABASE_URL

    @property
    def resolved_chain_writer_url(self) -> str | None:
        """The URL the clock-chain append uses, or None when the device has no
        chain-writer credential yet (a cluster that predates 20261212002100).

        Deliberately narrow: this role can INSERT on license_clock_events and read
        nothing, so the serving process can append to the chain without ever holding a
        credential that could rewrite it.
        """
        from pharmaos_api.security import keystore

        # Explicit override for a split-database deployment (and for the test
        # harness, which points each cloned database at its own chain_writer).
        override = os.environ.get("PHARMAOS_CHAIN_WRITER_URL", "").strip()
        if override:
            return override
        password = keystore.get_chain_writer_password()
        if not password:
            return None
        # ONE SOURCE OF TRUTH FOR WHERE THE DATABASE IS. This used to build the DSN from
        # db_host/db_port, whose defaults are 127.0.0.1:5433, while DATABASE_URL - the string the
        # runtime and the migrations actually use - pointed at 5432. On a fresh install nothing
        # listened on 5433, so licence activation failed three times with failure_class=connection
        # and a message that named neither the host nor the port: the pharmacy's first action after
        # installing looked like a broken product, and the support call had nothing to go on.
        # The host and port now come from the same URL the runtime connects with, so the two cannot
        # disagree by construction. An explicit PHARMAOS_CHAIN_WRITER_URL still wins, for a
        # split-database deployment.
        base = urlsplit(self.resolved_database_url)
        host = base.hostname or self.db_host
        port = base.port or self.db_port
        # THE DATABASE NAME COMES FROM THE SAME URL, AND THAT WAS THE HALF LEFT BEHIND (24 Dec). The
        # 2026-12-19 fix unified the host and the port and left `self.db_name` here, whose
        # default is "pharmaos". So on a device whose DATABASE_URL names any other database,
        # activation dialled the right host, the right port and the WRONG database, and answered
        # "database \"pharmaos\" does not exist" - the same wall as before, one field over, and
        # just as unreadable to the pharmacy. Found by tests/test_license_activation_fresh.py -
        # the test this gate said did not exist.
        database = (base.path or "").lstrip("/") or self.db_name
        # +asyncpg: SQLAlchemy would otherwise reach for psycopg2, which the device
        # does not ship.
        return (
            f"postgresql+asyncpg://chain_writer:{quote(password, safe='')}"
            f"@{host}:{port}/{database}"
        )

    @property
    def chain_writer_target(self) -> str:
        """Where the clock-chain append will dial, as host:port/database.

        Named so a failure can print it. A connection error that does not say which endpoint it
        tried is a support ticket generator: the operator cannot tell a wrong port from a stopped
        server, and the product cannot tell them either.
        """
        url = self.resolved_chain_writer_url
        if not url:
            return "(no chain-writer credential on this device)"
        base = urlsplit(url)
        database = (base.path or "").lstrip("/") or self.db_name
        return f"{base.hostname or '?'}:{base.port or '?'}/{database}"

    @property
    def runtime_role(self) -> str:
        """The role the serving runtime actually connects as.

        Read from the URL the runtime will use, not from configuration, so a
        fallback cannot be reported as a success.
        """
        from urllib.parse import urlparse

        try:
            user = urlparse(self.resolved_database_url).username
        except ValueError:  # pragma: no cover - a malformed URL is caught elsewhere
            return "unknown"
        return user or "unknown"

    @property
    def runtime_uses_owner_role(self) -> bool:
        """True while the runtime is still on the owner (temporary migration state)."""
        return self.runtime_role == self.db_user

    @property
    def async_database_url(self) -> str:
        """SQLAlchemy async URL (asyncpg driver)."""
        url = self.resolved_database_url
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    @property
    def is_production(self) -> bool:
        return self.pharmaos_env == "production"

    @model_validator(mode="after")
    def _gateways_must_not_share_an_address(self) -> "Settings":
        """The till gateway and the mobile gateway need different sockets.

        Both used to default to :8443, so a pharmacy that enabled the till
        gateway either failed to bind or silently took over the phone surface.
        Fail at config load, naming both settings, rather than at start-up.
        """
        if not self.till_gateway_enabled:
            return self
        till_host, till_port = listen_parts(self.till_gateway_listen)
        mobile_host, mobile_port = listen_parts(self.mobile_gateway_listen)
        if till_port is None or mobile_port is None or till_port != mobile_port:
            return self
        if (
            till_host in _WILDCARD_LISTEN_HOSTS
            or mobile_host in _WILDCARD_LISTEN_HOSTS
            or till_host == mobile_host
        ):
            raise ConfigError(
                f"TILL_GATEWAY_LISTEN ({self.till_gateway_listen!r}) and "
                f"MOBILE_GATEWAY_LISTEN ({self.mobile_gateway_listen!r}) would bind "
                "the same address. Give them different ports "
                "(defaults: till :9443, mobile :8443)."
            )
        return self

    @model_validator(mode="after")
    def _refuse_insecure_cookies_when_exposed(self) -> "Settings":
        """F-009: a production API reachable beyond loopback must serve session
        cookies as Secure. The on-device build (127.0.0.1, plain HTTP) is the
        only place cookie_secure=False is legitimate."""
        if (
            self.pharmaos_env == "production"
            and not self.cookie_secure
            and self.api_host.strip().lower() not in _LOOPBACK_HOSTS
        ):
            raise ConfigError(
                f"COOKIE_SECURE must be true in production when API_HOST ({self.api_host!r}) "
                "is not a loopback address (the session would travel over plain HTTP)."
            )
        return self

    @model_validator(mode="after")
    def _refuse_an_api_that_listens_off_loopback(self) -> "Settings":
        """
        A PRODUCTION API NEVER BINDS OFF LOOPBACK. The gateway is the only door.

        The old rule here was a convention: a non-loopback API_HOST was allowed as long as
        COOKIE_SECURE was also true, which means the one thing standing between a pharmacy's API
        and every device on its wifi was an operator setting two variables consistently. A guard
        that can be satisfied by getting a second variable right is not a guard - it is the same
        shape as a licence check that a flag can turn off, and the one time it is set wrong is
        the one that matters.

        So a production process whose host is not loopback does not start, and says why. The
        supported path is the gateway (TILL_GATEWAY_LISTEN / MOBILE_GATEWAY_LISTEN behind the
        Caddy PKI), which listens on the LAN and proxies to this API on loopback - one place to
        authenticate a device, instead of two places that can disagree.

        Development keeps the freedom, because the sandbox and the rehearsal device need it and
        they are not a pharmacy.
        """
        host = self.api_host.strip().lower()
        if self.pharmaos_env == "production" and host not in _LOOPBACK_HOSTS:
            raise ConfigError(
                f"API_HOST ({self.api_host!r}) is not a loopback address. In production the API "
                "listens on 127.0.0.1 only; a device on the pharmacy network reaches it through "
                "the gateway (TILL_GATEWAY_LISTEN / MOBILE_GATEWAY_LISTEN, served with the gateway "
                "certificate), which is the one place a device is authenticated. Set API_HOST to "
                "127.0.0.1 and point the gateway at it."
            )
        return self

    @model_validator(mode="after")
    def _till_gateway_needs_secure_cookies(self) -> "Settings":
        """A till session crosses the pharmacy LAN, so it must be Secure.

        Same reasoning as F-009 below, one hop out: the API still sits on
        loopback, but the browser that holds the cookie is on another machine.
        """
        if self.till_gateway_enabled and not self.cookie_secure:
            raise ConfigError(
                "COOKIE_SECURE must be true when TILL_GATEWAY_ENABLED is set "
                "(the till session crosses the LAN)."
            )
        return self

    @model_validator(mode="after")
    def _device_timezone_must_resolve(self) -> "Settings":
        """A CONFIGURED zone that does not resolve refuses the boot; an EMPTY one does not.

        Decided 24 Dec, and the distinction is the point. A non-empty DEVICE_TIMEZONE that no
        database can resolve is a typo - "Cairo", "Africa/Cairo ", a trailing space - and there
        is no zone such a string could have meant. Left to run, every local-day rule in the
        product (expiry, FEFO, the document-number day prefix, the Z-report) silently follows
        the machine's clock instead, so a pharmacy trades on yesterday's expiry logic with one
        warning line in a log nobody opens. The refusal is a sentence somebody can act on now,
        and it fires HERE, when the value is loaded, not at the first sale: a till that will not
        open at 9am is a worse morning than an installer that stopped with a reason.

        An EMPTY value is a setup step, not a typo. A freshly installed machine whose installer
        has not set the zone yet must still trade, so it keeps the documented fallback - and
        says so in words, because an unset field somebody has not got to yet is not the same
        defect as a field they filled in wrong, and neither may be quiet.
        """
        if not self.device_timezone.strip():
            logger.warning(
                "DEVICE_TIMEZONE is not set: no pharmacy timezone is configured, so the business "
                "day - expiry, FEFO, document numbers and the Z-report - follows this machine's "
                "clock until one is. Set DEVICE_TIMEZONE to the pharmacy's IANA zone "
                "(for this market: Africa/Cairo)."
            )
            return self
        try:
            ZoneInfo(self.device_timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(
                f"DEVICE_TIMEZONE is {self.device_timezone!r}, which is not a time zone any "
                "database here knows: the bundled tzdata package and this machine's own zone "
                "database both refused it. It is a typo - a valid value looks like "
                "'Africa/Cairo'. Without this refusal the device would start and run every "
                "local-day rule (expiry, FEFO, document numbers, the Z-report) on this machine's "
                "clock instead, silently."
            ) from exc
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # The dotenv source reads the RUNTIME-resolved env file (decision 4) —
        # a static model_config env_file would pin the CWD-relative "./.env".
        return (
            init_settings,
            env_settings,
            DotEnvSettingsSource(
                settings_cls, env_file=runtime_env_file(), env_file_encoding="utf-8"
            ),
            file_secret_settings,
        )


@lru_cache
def _device_settings() -> Settings:
    return Settings()


def get_settings() -> Settings:
    """The settings ONE call sees. Two layers, in this order:

    1. the device's .env — ``printer_host`` is the printer wired to the machine;
    2. the calling till's own printer, resolved once per request by
       ``TillPrinterMiddleware`` into ``printer_context``. A pharmacy with two
       counters has two printers, and the second till must not print on the
       first one's printer.

    Only the printer is per-till; everything else is device-wide, so callers
    outside a printing request get the cached settings object unchanged.
    ``get_settings.cache_clear`` is kept (the device layer's cache) because the
    installer, the dev tools and the tests reset settings that way.
    """
    base = _device_settings()
    target = printer_context.current()
    if target is None:
        return base
    return base.model_copy(update={"printer_host": target.host, "printer_port": target.port})


get_settings.cache_clear = _device_settings.cache_clear  # type: ignore[attr-defined]


def session_server_settings(**extra: str) -> dict[str, str]:
    """The ``server_settings`` every database session must carry.

    A session that does not set ``timezone`` resolves CURRENT_DATE, ``::date`` casts and
    ``date_trunc`` from the SERVER's zone. On a machine whose PostgreSQL is UTC - a docker
    image, a CI runner, a customer's server - that is a different calendar day from the
    pharmacy's for three hours of every night, so "today's sales" reads zero and a daily
    report files itself under yesterday. ``device_timezone`` is the pharmacy's zone and this
    is the only place it reaches SQL.

    Both engines in :mod:`pharmaos_api.db` pass it, and so must any connection opened
    directly: a raw ``asyncpg.connect`` inherits whatever the server was started with.
    """
    settings = {"timezone": get_settings().device_timezone}
    settings.update(extra)
    return settings
