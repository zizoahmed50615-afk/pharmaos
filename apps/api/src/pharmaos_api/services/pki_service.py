"""The app's own PKI: one P-256 root the phones pin, and a short-lived leaf for
the LAN gateway (plan §4.5, §5.2, D18-B).

Why it lives here rather than in the installer: the phone pins the ROOT at
pairing time and refuses any other chain, so the root must exist before the
first QR can be drawn, and the leaf must be re-issuable on demand when the
gateway address changes. Both are operations on files the operator owns, so they
are CLI commands with JSON output, not a background service.

Key handling: P-256, written 0600 next to the certificates, never printed. The
root key is only read by `issue-leaf`; the leaf key is only read by the gateway.
"""

import datetime as dt
import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

#: The header the gateway stamps and the environment variable that carries its value.
#: Defined once here so the config, the helper and the API cannot drift apart.
GATEWAY_TOKEN_HEADER = "X-PharmaOS-Gateway-Token"  # noqa: S105 - a header name, not a secret
GATEWAY_TOKEN_ENV = "PHARMAOS_GATEWAY_TOKEN"  # noqa: S105 - a variable name, not a secret

_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")

ROOT_CN = "PharmaOS Root CA"
ROOT_DAYS = 3650  # the anchor the phones pin: long-lived, offline, under SYSTEM
CLIENT_DAYS = 90
LEAF_DAYS = 90  # D18-B: a stolen leaf expires in a quarter, not in a year


class PkiError(RuntimeError):
    """A PKI operation failed in a way the operator must see, not a stack trace."""


@dataclass(frozen=True)
class PkiPaths:
    base: Path

    @property
    def root_key(self) -> Path:
        return self.base / "root.key"

    @property
    def root_cert(self) -> Path:
        return self.base / "root.crt"

    @property
    def leaf_key(self) -> Path:
        return self.base / "gateway.key"

    @property
    def leaf_cert(self) -> Path:
        return self.base / "gateway.crt"

    @property
    def leaf_chain(self) -> Path:
        return self.base / "gateway-chain.crt"


def paths(base: Path | str) -> PkiPaths:
    return PkiPaths(Path(base))


def default_dir() -> Path:
    """Where the pharmacy's keys live: ProgramData on Windows, /var/lib elsewhere.

    Here rather than in the CLI because the till gateway generator needs the same
    answer as the operator's commands: it reads the gateway leaf from this
    directory, so both must resolve it the same way.
    """
    override = os.environ.get("PHARMAOS_PKI_DIR")
    if override:
        return Path(override)
    # Windows spells it `ProgramData`; the lookup is case-insensitive there.
    program_data = os.environ.get("ProgramData")  # noqa: SIM112
    if os.name == "nt" and program_data:
        return Path(program_data) / "PharmaOS" / "pki"
    return Path("/var/lib/pharmaos/pki")


def _write_private(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    os.chmod(path, 0o600)


def _key_pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _cert_pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def init_root(base: Path | str, *, force: bool = False, days: int = ROOT_DAYS) -> dict[str, Any]:
    """Create the root key + self-signed CA certificate. Refuses to overwrite."""
    p = paths(base)
    p.base.mkdir(parents=True, exist_ok=True)
    if (p.root_cert.exists() or p.root_key.exists()) and not force:
        raise PkiError(f"a root already exists in {p.base} (pass --force to replace it)")
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, ROOT_CN),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PharmaOS"),
        ]
    )
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write_private(p.root_key, _key_pem(key))
    p.root_cert.write_bytes(_cert_pem(cert))
    return {
        "root_cert": str(p.root_cert),
        "root_key": str(p.root_key),
        "not_after": cert.not_valid_after_utc.isoformat(),
        "spki_sha256": spki_sha256(cert),
    }


def spki_sha256(cert: x509.Certificate) -> str:
    import hashlib

    spki = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return hashlib.sha256(spki).hexdigest()


def issue_leaf(base: Path | str, *, hosts: list[str], days: int = LEAF_DAYS) -> dict[str, Any]:
    """Issue the gateway leaf for `hosts` (IPs and/or DNS names), signed by the root."""
    if not hosts:
        raise PkiError("at least one host (LAN IP or DNS name) is required")
    p = paths(base)
    if not p.root_cert.is_file() or not p.root_key.is_file():
        raise PkiError(f"no root in {p.base}: run `pki init` first")
    root_key = serialization.load_pem_private_key(p.root_key.read_bytes(), password=None)
    root_cert = x509.load_pem_x509_certificate(p.root_cert.read_bytes())
    if not isinstance(root_key, ec.EllipticCurvePrivateKey):
        raise PkiError("the root key is not an EC key")

    san: list[x509.GeneralName] = []
    cn = hosts[0]
    for host in hosts:
        try:
            import ipaddress

            san.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            san.append(x509.DNSName(host))

    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [
                    x509.NameAttribute(NameOID.COMMON_NAME, cn),
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PharmaOS"),
                ]
            )
        )
        .issuer_name(root_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
            critical=False,
        )
        .sign(root_key, hashes.SHA256())
    )
    _write_private(p.leaf_key, _key_pem(key))
    p.leaf_cert.write_bytes(_cert_pem(cert))
    # Caddy wants the leaf first and the root after it in one file.
    p.leaf_chain.write_bytes(_cert_pem(cert) + _cert_pem(root_cert))
    return {
        "leaf_cert": str(p.leaf_cert),
        "leaf_key": str(p.leaf_key),
        "chain": str(p.leaf_chain),
        "hosts": hosts,
        "not_after": cert.not_valid_after_utc.isoformat(),
        "days": days,
        "gateway_url": f"https://{cn}:8443",
    }


def issue_client_cert(
    base: Path | str,
    *,
    common_name: str,
    days: int = CLIENT_DAYS,
    not_before_days_ago: int = 0,
) -> dict[str, Any]:
    """Issue a TILL certificate, signed by the same root, for the gateway to ask for.

    THE GATEWAY ASKED FOR A CERTIFICATE THAT NOTHING COULD ISSUE. `till_caddyfile` renders
    `client_auth` with this root as the trust pool, and every leaf this module issued until now
    carried SERVER_AUTH only - so a till had nothing to present and the edge reported an empty
    serial for all of them. This is the missing half: a client certificate with CLIENT_AUTH, written
    `<base>/tills/<name>.crt` and `.key` with the key private.

    `not_before_days_ago` exists for one reason: an EXPIRED certificate is a state the edge has to
    survive, and a test that cannot produce one cannot prove it does. It is not for installers.
    """
    p = paths(base)
    if not p.root_cert.is_file() or not p.root_key.is_file():
        raise PkiError(f"no root in {p.base}: run `pki init` first")
    name = common_name.strip()
    if not name or any(ch in name for ch in "/\\.."):
        raise PkiError(f"refusing a till name that is not a plain name: {common_name!r}")
    root_key = serialization.load_pem_private_key(p.root_key.read_bytes(), password=None)
    root_cert = x509.load_pem_x509_certificate(p.root_cert.read_bytes())
    if not isinstance(root_key, ec.EllipticCurvePrivateKey):
        raise PkiError("the root key is not an EC key")

    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    start = now - dt.timedelta(minutes=5, days=not_before_days_ago)
    end = start + dt.timedelta(days=days)
    cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [
                    x509.NameAttribute(NameOID.COMMON_NAME, name),
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PharmaOS till"),
                ]
            )
        )
        .issuer_name(root_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(end)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()),
            critical=False,
        )
        .sign(root_key, hashes.SHA256())
    )
    tills = p.base / "tills"
    tills.mkdir(parents=True, exist_ok=True, mode=0o700)
    cert_path = tills / f"{name}.crt"
    key_path = tills / f"{name}.key"
    _write_private(key_path, _key_pem(key))
    cert_path.write_bytes(_cert_pem(cert))
    return {
        "common_name": name,
        "cert": str(cert_path),
        "key": str(key_path),
        "not_before": cert.not_valid_before_utc.isoformat(),
        "not_after": cert.not_valid_after_utc.isoformat(),
        "serial": format(cert.serial_number, "x"),
    }


def status(base: Path | str) -> dict[str, Any]:
    """What the desktop and the operator need to know, without reading files by hand."""
    p = paths(base)
    out: dict[str, Any] = {"dir": str(p.base), "root": None, "leaf": None}
    if p.root_cert.is_file():
        root = x509.load_pem_x509_certificate(p.root_cert.read_bytes())
        out["root"] = {
            "subject": root.subject.rfc4514_string(),
            "not_after": root.not_valid_after_utc.isoformat(),
            "days_left": (root.not_valid_after_utc - dt.datetime.now(dt.UTC)).days,
            "spki_sha256": spki_sha256(root),
            "is_ca": root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca,
        }
    if p.leaf_cert.is_file():
        leaf = x509.load_pem_x509_certificate(p.leaf_cert.read_bytes())
        try:
            san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            hosts = [str(n.value) for n in san]
        except x509.ExtensionNotFound:
            hosts = []
        out["leaf"] = {
            "subject": leaf.subject.rfc4514_string(),
            "hosts": hosts,
            "not_after": leaf.not_valid_after_utc.isoformat(),
            "days_left": (leaf.not_valid_after_utc - dt.datetime.now(dt.UTC)).days,
        }
    return out


def caddyfile(base: Path | str, *, listen: str = ":8443", upstream: str = "127.0.0.1:8000") -> str:
    """The gateway config: TLS with our own leaf, and ONLY the mobile surface.

    The admin surface stays on 127.0.0.1:8000 where the desktop already is; the
    LAN never sees a settings, finance or user route (plan §4.3).
    """
    p = paths(base)
    if not p.leaf_chain.is_file():
        raise PkiError(f"no leaf in {p.base}: run `pki issue-leaf` first")
    return f"""# Generated by `pharmaos-api pki caddyfile` — PharmaOS mobile gateway (plan §4.3).
# TLS is our own leaf; the phone trusts only the PharmaOS root it was paired with.
{{
\tauto_https off
\tadmin off
}}

{listen} {{
\ttls {p.leaf_chain} {p.leaf_key}

\t# Health for the installer's gate check. Readiness too: the installer needs
\t# to tell "up" from "usable", and both answer with status only.
\thandle /api/v1/health {{
\t\treverse_proxy {upstream}
\t}}
\thandle /api/v1/health/ready {{
\t\treverse_proxy {upstream}
\t}}

\t# Mobile read routes + the mobile auth surface + pairing.
\thandle /api/v1/mobile/* {{
\t\treverse_proxy {upstream}
\t}}
\thandle /api/v1/auth/mobile/* {{
\t\treverse_proxy {upstream}
\t}}

\t# Everything else (settings, users, finance, reports) is not on the LAN.
\thandle {{
\t\trespond "Not found" 404
\t}}
}}
"""


#: What a device with LAN access OFF carries instead of a gateway. No site block, so
#: nothing is bound; the reason lives in the file because a reader who opens it must
#: not have to guess whether the gateway is closed or broken.
CLOSED_TILL_GATEWAY = """# THE PHARMAOS TILL GATEWAY IS DISABLED ON THIS DEVICE.
# No address is admitted and nothing is served on the LAN: there is no site block
# below, so Caddy binds no port at all and the acceptance gate's TG.7a sees :9443 refuse.
#
# A CLOSED GATEWAY THAT STILL LISTENS IS A DIFFERENT FACT. It answers 404 to every till,
# which reads the same from a distance and leaves the surface up. This file is the record
# of the decision, and the helper stops the process that served the previous allowlist.
#
# TURNING LAN ACCESS ON writes the real gateway instead: a :9443 site with the registry's
# allowlist, TLS from the device's own leaf, and the gateway secret in the helper's
# environment. That path needs a leaf issued for the NAME a till dials - client_auth turns
# on strict SNI, so an address alone gets 421 Misdirected Request.
{
	auto_https off
	admin off
}
"""


def till_caddyfile(
    base: Path | str,
    *,
    listen: str = ":9443",
    web_upstream: str = "127.0.0.1:3000",
    api_upstream: str = "127.0.0.1:8000",
    allowed_cidrs: Sequence[str] = (),
    gateway_token_env: str = GATEWAY_TOKEN_ENV,
    serve_nobody: bool = False,
) -> str:
    """The multi-till gateway: same TLS terminator, a wider surface.

    Unlike the mobile gateway this one proxies the WEB APP, because a second
    till runs in a browser. The API still listens on 127.0.0.1 only
    (CLAUDE.md): the web server reaches it over its own loopback proxy, so the
    LAN never speaks to the API directly and no admin route is published here.

    ``allowed_cidrs`` is the whole access model of this phase: an address that
    is not on it falls through to the same 404 the mobile gateway gives the
    admin surface. An empty allowlist is refused rather than written, because a
    gateway that lets everyone in is exactly what must not ship by accident.

    ``serve_nobody`` is the one deliberate exception: an administrator turned LAN
    access off for the device, so the edge admits no till at all while the local
    device keeps working on loopback. It is a decision with its own audit row
    (services/till_gateway_service.py), never the result of an empty registry.

    Every proxied request carries the client address Caddy saw and the gateway
    secret. That is what lets the API tell one till from another, since they all
    arrive from 127.0.0.1. The API ignores both headers unless the peer is
    loopback and the secret matches, so the token is not access control: it is
    the proof that the request really came through this gateway. Caddy's
    `header_up` replaces any value the client sent, so a forged token cannot
    ride along next to ours.

    The token itself never enters this file. The generated config names the
    environment variable (``{env.PHARMAOS_GATEWAY_TOKEN}``) and the helper hands
    Caddy the value in its environment, so no account that can read the config can
    read the secret. Rotating it means re-running this command with the new secret
    and reloading Caddy.
    """
    p = paths(base)
    if serve_nobody:
        # A DISABLED GATEWAY HAS NO SITE BLOCK, NO TLS AND NO CERTIFICATE, so this
        # returns before the leaf is required. What it writes is a record that the
        # surface is closed, and Caddy binds nothing on it: the helper stops the
        # process that served the previous allowlist, so :9443 refuses. A closed
        # gateway that still listens - 404 to every till - is a different fact and a
        # worse one, because the surface is up and only the answers changed.
        #
        # Turning LAN access on is the path that needs a leaf, and it needs the NAME a
        # till dials: client_auth turns on strict SNI, so an address alone gets 421.
        return CLOSED_TILL_GATEWAY
    if not p.leaf_chain.is_file():
        raise PkiError(f"no leaf in {p.base}: run `pki issue-leaf` first")
    allow = [c.strip() for c in allowed_cidrs if c.strip()]
    if not allow:
        raise PkiError(
            "refusing to write a till gateway with no allowed addresses: pass at "
            "least one --allow CIDR/IP (an empty allowlist would expose the counter "
            "surface to every device on the LAN). Serving nobody is an explicit "
            "administrator decision, not an empty list."
        )
    env_name = gateway_token_env.strip()
    if not _ENV_NAME.match(env_name):
        raise PkiError(
            "refusing to write a till gateway whose secret variable is not a plain "
            f"environment name: {gateway_token_env!r}"
        )

    lines = [
        "# Generated by `pharmaos-api pki till-caddyfile` — PharmaOS multi-till gateway.",
        "# Opt-in: docs/multi-till-lan-design-ar.md. TLS is our own leaf; the API stays",
        "# on loopback and is only reached through the local web server.",
        "{",
        "\tauto_https off",
        "\tadmin off",
        "}",
        "",
        f"{listen} {{",
        # A TILL PRESENTS A CERTIFICATE, AND A BROKEN ONE NEVER STOPS IT SELLING - WHICH IS ALSO
        # WHY IT PROVES NOTHING. Measured against the pinned Caddy v2.10.2 on 25 Dec 2026 with four
        # clients (valid, none, expired, foreign root): all four are admitted, and the expired and
        # the foreign serials are reported exactly like the valid one's. `mode request` asks for a
        # certificate and does not verify it, so the trust pool below is inert.
        #
        # That is deliberate, not an oversight. The tills are CLIENTS of one machine, so a mode that
        # fails the handshake on a bad certificate (`verify_if_given`) means a till that cannot
        # reach the server at all - the clock bug wearing a different hat. There is no mode that
        # both verifies and cannot lock a till out, and a renewal schedule does not change that: it
        # only decides when the lockout happens.
        #
        # SO THE GATEWAY'S IDENTITY MECHANISM IS THE PER-TILL TOKEN AND THE REGISTRY ALLOWLIST,
        # both revocable in one action and neither expiring on a date. The certificate is a REPORT:
        # the serial below is evidence for a support engineer and never authority, and a client that
        # presents nothing sends this placeholder's literal text rather than an empty value.
        #
        # Two field consequences worth knowing before an upgrade: configuring client_auth turns on
        # Caddy's strict SNI-Host enforcement, so a till that reaches the gateway by IP address gets
        # 421 Misdirected Request - tills must reach it by NAME - and the placeholder text above is
        # why nothing may read the header as an identity.
        f"\ttls {p.leaf_chain} {p.leaf_key} {{",
        "\t\tclient_auth {",
        "\t\t\tmode request",
        f"\t\t\ttrust_pool file {p.root_cert}",
        "\t\t}",
        "\t}",
        "",
    ]
    lines += [
        "\t# Only registered tills get past the edge. Anything else is a 404.",
        f"\t@tills remote_ip {' '.join(allow)}",
    ]
    lines += [
        "",
        "\t# Health stays open for the installer's gate check (status only).",
        "\thandle /api/v1/health {",
        f"\t\treverse_proxy {api_upstream}",
        "\t}",
        "\thandle /api/v1/health/ready {",
        f"\t\treverse_proxy {api_upstream}",
        "\t}",
    ]
    lines += [
        "",
        "\thandle @tills {",
        f"\t\treverse_proxy {web_upstream} {{",
        "\t\t\t# The web server forwards /api/v1 to the loopback API itself, so this",
        "\t\t\t# header is the only record of which till a request came from.",
        "\t\t\theader_up X-PharmaOS-Till-Client {http.request.remote.host}",
        # Reported, not trusted yet: the API still proves provenance with the gateway
        # token, and this header is the certificate's serial when the till presented a
        # valid one and empty otherwise. A till with a broken certificate shows empty
        # here and keeps selling.
        "\t\t\theader_up X-PharmaOS-Till-Cert {http.request.tls.client.serial}",
        "\t\t\t# The proof that the address above came from this gateway. header_up",
        "\t\t\t# replaces whatever the client sent, so a forged token cannot ride",
        "\t\t\t# along next to ours.",
        f"\t\t\theader_up {GATEWAY_TOKEN_HEADER} {{env.{env_name}}}",
        "\t\t\theader_up X-Forwarded-Proto https",
        "\t\t}",
        "\t}",
    ]
    lines += [
        "",
        "\thandle {",
        '\t\trespond "Not found" 404',
        "\t}",
        "}",
        "",
    ]
    return "\n".join(lines)


def dumps(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)
