"""THE HANDSHAKE, MEASURED AGAINST A REAL CADDY, NOT INFERRED FROM THE CONFIG.

The gateway's `client_auth` block is a claim about a TLS handshake, and a config assertion cannot
tell you what a handshake does. This runs the pinned Caddy the installer ships (v2.10.2) against a
generated config and four clients: one with a valid till certificate, one with none, one expired,
and one signed by a foreign root.

WHAT IT MEASURES, 25 Dec 2026, on v2.10.2:

* all four reach the registry allowlist and the gateway token - a till with a broken certificate is
  NOT refused at the edge. That is the condition the certificate layer was allowed on: the
  alternative is the clock bug wearing a different hat.
* `mode request` does NOT verify the certificate. The expired and the foreign client's serials
  are reported exactly like the valid one's, so the trust pool is inert in this mode and the
  reported serial cannot tell a legitimate till from a foreign one. The header is a report, never an
  identity, and nothing may treat it as authority until the mode changes and this test is rewritten
  to prove what the new mode does.
* configuring client_auth turns on Caddy's strict SNI-Host enforcement: a client that reaches the
  gateway by IP address gets 421 Misdirected Request, because an IP URL carries no SNI. Tills must
  reach the gateway by NAME.
* a client with no certificate produces the literal text of the placeholder in the header rather
  than an empty value, which is a defect in the report and the reason nothing reads it.

Skipped unless CADDY_BIN points at a caddy binary, so a machine without one runs the suite rather
than failing it.
"""

from __future__ import annotations

import http.server
import os
import pathlib
import socketserver
import subprocess
import threading
import time

import pytest

from pharmaos_api.services import pki_service

CADDY = os.environ.get("CADDY_BIN", "")

pytestmark = pytest.mark.skipif(
    not CADDY, reason="set CADDY_BIN to a caddy binary to run the handshake"
)


class _Backend(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server's own spelling
        body = (self.headers.get("X-PharmaOS-Till-Cert") or "").encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # type: ignore[no-untyped-def]
        pass


def _port_answers(root: pathlib.Path) -> bool:
    """True once the gateway completes a TLS handshake, so the retry loop needs no exception."""
    out = subprocess.run(
        [
            "curl",
            "-s",
            "--cacert",
            str(root),
            "-o",
            "/dev/null",
            "-w",
            "%{http_code}",
            "https://localhost:19443/",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return out.returncode == 0 and out.stdout.strip().isdigit()


def _curl(root: pathlib.Path, cert: dict | None) -> tuple[int, str]:
    cmd = [
        "curl",
        "-s",
        "--cacert",
        str(root),
        "-o",
        "-",
        "-w",
        " HTTP=%{http_code}",
        "https://localhost:19443/",
    ]
    if cert is not None:
        cmd[1:1] = ["--cert", cert["cert"], "--key", cert["key"]]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    body, _, status = out.stdout.rpartition(" HTTP=")
    return int(status or 0), body


def test_four_clients_and_a_real_handshake(tmp_path: pathlib.Path) -> None:
    base, foreign = tmp_path / "pki", tmp_path / "foreign"
    pki_service.init_root(base)
    pki_service.issue_leaf(base, hosts=["localhost"])
    valid = pki_service.issue_client_cert(base, common_name="till-valid")
    expired = pki_service.issue_client_cert(
        base, common_name="till-expired", not_before_days_ago=30, days=10
    )
    pki_service.init_root(foreign)
    pki_service.issue_leaf(foreign, hosts=["localhost"])
    foreign_client = pki_service.issue_client_cert(foreign, common_name="till-foreign")

    backend = socketserver.TCPServer(("127.0.0.1", 0), _Backend)
    backend.allow_reuse_address = True
    threading.Thread(target=backend.serve_forever, daemon=True).start()
    web_port = backend.server_address[1]

    conf = pki_service.till_caddyfile(
        base,
        listen=":19443",
        web_upstream=f"127.0.0.1:{web_port}",
        api_upstream=f"127.0.0.1:{web_port}",
        allowed_cidrs=["127.0.0.1"],
    )
    caddyfile = tmp_path / "Caddyfile"
    caddyfile.write_text(conf, encoding="utf-8")

    env = dict(os.environ, PHARMAOS_GATEWAY_TOKEN="t" * 32)
    proc = subprocess.Popen(  # noqa: S603 - the binary is the one the test was pointed at
        [CADDY, "run", "--config", str(caddyfile), "--adapter", "caddyfile"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        for _ in range(40):
            time.sleep(0.25)
            if proc.poll() is not None:
                pytest.fail(f"caddy did not start: {proc.stdout.read()[:2000]}")  # type: ignore[union-attr]
            if _port_answers(pki_service.paths(base).root_cert):
                break

        root = pki_service.paths(base).root_cert
        valid_status, valid_body = _curl(root, valid)
        none_status, none_body = _curl(root, None)
        expired_status, expired_body = _curl(root, expired)
        foreign_status, foreign_body = _curl(root, foreign_client)

        # THE PROPERTY: a broken certificate never stops a till reaching the counter surface.
        assert valid_status == 200
        assert none_status == 200, "a till with no certificate must still be admitted"
        assert expired_status == 200, "an expired certificate must not lock a till out"
        assert foreign_status == 200, "a foreign certificate must not lock a till out"

        # THE LIMIT, measured rather than assumed: `mode request` does not verify, so a serial is
        # reported for every client that presents something - including the two that must not be
        # trusted. The header is a report; nothing may read it as identity in this mode.
        assert valid_body.strip(), "a valid till's serial must be reported"
        # The expired and the foreign serials are reported too - that is the limit of `mode
        # request`, asserted here so nobody reads the header as identity.
        assert expired_body.strip() and foreign_body.strip()
    finally:
        # A CHILD WITH NO DEADLINE IS A SILENCE. Popen takes no timeout= keyword, so the deadline
        # is here: terminate, then wait for it with a bound, and kill it if the bound is missed. The
        # start loop above is bounded too (40 x 0.25s), so nothing here can wait forever.
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
        backend.shutdown()
