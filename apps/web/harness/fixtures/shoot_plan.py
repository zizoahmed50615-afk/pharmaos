#!/usr/bin/env python3
"""Shoot: the buying plan, from a pharmacy with nothing to a plan with lines.

THE PLAN CANNOT BE TYPED. GET /api/v1/purchases/plan answers the newest recorded run of the
buying rule, and POST /api/v1/purchases/plan/runs records one - its own docstring says the engine
writes there and nothing there buys anything. So a fixture for the plan tab has to be the engine's
answer, recorded through the product's own path, with the inputs that produced it beside it.

What this script does, in the order a new pharmacy does it:

  1. start the API against one database and one device data directory
  2. read the device hwid from GET /api/v1/license/status - the only route that answers unlicensed
  3. mint a licence with tools/license-cli and activate it (POST /api/v1/license/activate, the raw
     container in the body) - on a fresh database every other route answers E-LIC-001 until this
  4. log in
  5. seed tracked stock with a reorder point that produces a shortfall
  6. ask the engine: GET /api/v1/purchases/replenishment
  7. record that run: POST /api/v1/purchases/plan/runs
  8. read the plan back: GET /api/v1/purchases/plan
  9. write harness/fixtures/plan-shoot.json: the captured answer AND the inputs, so a reviewer can
     see the engine answered rather than that we wrote the answer down

IT FAILS LOUDLY ON AN EMPTY PLAN. A captured empty plan that becomes a fixture would make four
dialog rows pass on a screen with nothing in it, which is the opposite of the point.

Run it twice, against two databases and two device directories, before believing it: a shoot that
only works because of state left on one machine is not a fixture.

WHEN YOU RUN PYTEST IN THIS TREE, SET PYTHONPATH. Without PYTHONPATH=<this tree>/apps/api/src the
sandbox python resolves pharmaos_api to /tmp/verify/apps/api/src - a different checkout - and reports
a pass or a failure about code that is not here (measured 2026-12-28, a fix that looked broken).

    PHARMAOS_LICENSE_KEY_FILE=... python3 apps/web/harness/fixtures/shoot_plan.py \
        --dsn postgresql://postgres@localhost:55455/pharmaos_qa_fresh \
        --data-dir /tmp/shoot-a --port 8020
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[4]
API = ROOT / "apps" / "api"
LICENSE_CLI = ROOT / "tools" / "license-cli"
OUT = pathlib.Path(__file__).with_name("plan-shoot.json")


def say(step, detail=""):
    print(f"[shoot] {step}{': ' + detail if detail else ''}", flush=True)


class Api:
    def __init__(self, base):
        self.base = base
        self.token = ""
        self.csrf = ""
        self.cookies = ""

    def call(self, method, path, body=None, raw=None, headers=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if raw is not None:
            req.add_header("Content-Type", "application/octet-stream")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        if self.csrf:
            req.add_header("X-CSRF-Token", self.csrf)
        if self.cookies:
            req.add_header("Cookie", self.cookies)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                jar = r.headers.get_all("Set-Cookie") or []
                self._remember(jar)
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def _remember(self, jar):
        parts = []
        for line in jar:
            pair = line.split(";", 1)[0]
            name, _, value = pair.partition("=")
            parts.append(pair)
            if name.strip() == "pharmaos_csrf":
                self.csrf = value.strip()
        if parts:
            self.cookies = "; ".join(parts)


def start_api(dsn, data_dir, port):
    data_dir = pathlib.Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(
        {
            "PYTHONPATH": "src",
            "PHARMAOS_ENV": "test",
            "PHARMAOS_DATA_DIR": str(data_dir),
            "DATABASE_URL": dsn,
            # THE TRUST IS A PROPERTY OF THE PROCESS. A licence signed by a key we hold is refused as
            # unknown_kid by a process that trusts only the vendor key - measured 2026-12-28, E-LIC-003
            # for kid 2b5c2c97 on a build whose trust set carries 35a6ff5e alone. scripts/dev_server.py
            # merges the dev keys into the trust map before the app is imported, and demands this second
            # lock out loud so no process inherits a key it never asked for.
            "PHARMAOS_LICENSE_ALLOW_REHEARSAL_KEY": "1",
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "scripts/dev_server.py", "--port", str(port)],
        cwd=API,
        env=env,
    )
    api = Api(f"http://127.0.0.1:{port}/api/v1")
    for _ in range(60):
        try:
            code, _ = api.call("GET", "/health")
            if code == 200:
                say("api up", f"port {port}")
                return proc, api
        except Exception:
            pass
        time.sleep(0.5)
    proc.kill()
    raise SystemExit("shoot: the API did not answer /health within 30s")


def activate(api, key_file, customer):
    code, status = api.call("GET", "/license/status")
    if code != 200:
        raise SystemExit(f"shoot: /license/status answered {code}: {status}")
    hwid = (status.get("data") or {}).get("hwid") or ""
    if not hwid:
        raise SystemExit(f"shoot: the device reported no hwid: {status}")
    say("device", hwid)
    # THE VENDOR KEY IN THE VAULT IS THE PLKEY1 FILE, BASE64-ENCODED. Written out raw it is refused as
    # "not a PLKEY1 key file"; decoded it issues. Measured 2026-12-28, and the decode is here rather
    # than in a step a person does.
    key_path = pathlib.Path(key_file)
    raw = key_path.read_bytes().strip()
    if not raw.startswith(b"PLKEY1"):
        import base64

        decoded = base64.b64decode(raw + b"=" * (-len(raw) % 4))
        if not decoded.startswith(b"PLKEY1"):
            raise SystemExit(f"shoot: {key_path} is neither a PLKEY1 key file nor base64 of one")
        key_path = pathlib.Path("/tmp") / f"shoot-issuer-{hwid}.plkey"
        key_path.write_bytes(decoded)
        key_path.chmod(0o600)
        say("issuer key", f"decoded from base64 to {key_path}")
    out = pathlib.Path("/tmp") / f"shoot-{hwid}.license"
    issued = subprocess.run(
        [
            sys.executable, "-m", "pharmaos_license_cli", "--key-file", str(key_path),
            "issue", "--customer", customer, "--hwid", hwid, "--preset", "annual",
            "--out", str(out),
        ],
        cwd=LICENSE_CLI,
        env={**os.environ, "PYTHONPATH": "src"},
        check=True,
        capture_output=True,
        text=True,
    )
    # THE LICENCE ID COMES FROM THE ISSUER'S OWN OUTPUT - the CLI prints it when it mints the file, and the
    # activate response does not carry it. A capture taken under a dev-key capture licence has to name the
    # licence where a reviewer reads it.
    import re as _re
    found = _re.search(r"LIC-\d{4}-\d{6}", (issued.stdout or "") + (issued.stderr or ""))
    licence_id = found.group(0) if found else ""
    say("licence minted", str(out))
    code, body = api.call("POST", "/license/activate", raw=out.read_bytes())
    if code != 200:
        raise SystemExit(f"shoot: activation answered {code}: {body}")
    say("activated", (body.get("data") or {}).get("status", "?"))
    # THE LICENCE ID GOES IN THE FIXTURE. A capture taken under a dev-key capture licence has to say so
    # where a reviewer reads it, and the activate response does not carry the id, so it is read back.
    say("licence id", licence_id or "(the issuer printed no LIC- id)")
    return hwid, licence_id


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--port", type=int, default=8020)
    ap.add_argument("--customer", default="Instinct capture sandbox")
    ap.add_argument("--admin-password", default=os.environ.get("SHOOT_ADMIN_PASSWORD", ""))
    args = ap.parse_args()

    key_file = os.environ.get("PHARMAOS_LICENSE_KEY_FILE", "")
    if not key_file:
        raise SystemExit("shoot: set PHARMAOS_LICENSE_KEY_FILE to the vendor key file")

    admin_password = args.admin_password
    if not admin_password:
        raise SystemExit("shoot: set SHOOT_ADMIN_PASSWORD (a throwaway password for the shoot's own owner)")
    proc, api = start_api(args.dsn, args.data_dir, args.port)
    try:
        # THE SEAM THE SUITE CANNOT PROVE. The refusal test injects the state and the activation test
        # calls the service; nothing does what a pharmacy does - be refused, activate for real, then be
        # served. Same request, same device, no state injected.
        before_code, before_body = api.call("GET", "/auth/me")
        before_err = ((before_body.get("error") or {}).get("code")) or ""
        say("before activation", f"{before_code} {before_err}")
        # WHICH LICENCE CODE DEPENDS ON THE DEVICE, NOT ON THE POINT. A fresh data directory with no
        # key at all answers E-LIC-008 (the licence key is missing from the device) and a device that
        # has a key it has not activated answers E-LIC-001; both are the gate refusing. Measured on
        # 2026-12-28: /auth/me answered 423 E-LIC-008 on an empty device directory.
        if not (before_code in (403, 423) and before_err.startswith("E-LIC-")):
            raise SystemExit(
                f"shoot: a protected request was not refused for a licence before activation "
                f"(got {before_code} {before_err}); this database is not fresh, so the seam would "
                "not be proven here"
            )

        hwid, licence_id = activate(api, key_file, args.customer)

        after_code, after_body = api.call("GET", "/auth/me")
        after_err = ((after_body.get("error") or {}).get("code")) or ""
        say("after activation", f"{after_code} {after_err}")
        if after_err == "E-LIC-001":
            raise SystemExit("shoot: the same request is still refused for a licence after activation")
        if after_code == before_code and after_err == before_err:
            raise SystemExit(
                "shoot: the request answers exactly as it did before activation, so this proves nothing"
            )
        # THE FIRST OWNER IS THE INSTALLER'S OWN STEP, run the way the installer runs it:
        # installer/launch-rehearsal.ps1 invokes the API with bootstrap-admin then bootstrap-branch.
        # Nothing in the routers creates a user, and /setup/finish needs one already - so this is the
        # only path, and using it here means the shoot exercises what a real install does.
        cli_env = dict(os.environ)
        cli_env.update(
            {
                "PYTHONPATH": "src",
                "PHARMAOS_ENV": "test",
                "PHARMAOS_DATA_DIR": str(args.data_dir),
                "DATABASE_URL": args.dsn,
                "PHARMAOS_ADMIN_PASSWORD": admin_password,
            }
        )
        for argv in (
            ["bootstrap-admin", "--username", "shoot", "--full-name", "Shoot Owner"],
            ["bootstrap-branch", "--name", "Shoot Pharmacy"],
        ):
            done = subprocess.run(
                [sys.executable, "-m", "pharmaos_api.cli", *argv],
                cwd=API, env=cli_env, capture_output=True, text=True,
            )
            say(argv[0], (done.stdout or done.stderr).strip().splitlines()[-1] if (done.stdout or done.stderr).strip() else f"exit {done.returncode}")
            if done.returncode not in (0, 1):
                raise SystemExit(f"shoot: {argv[0]} failed with {done.returncode}")

        code, login = api.call("POST", "/auth/login", body={"username": "shoot", "password": admin_password})
        if code != 200:
            raise SystemExit(f"shoot: login answered {code}: {login}")
        api.token = (login.get("data") or {}).get("access_token", "")
        api.csrf = (login.get("data") or {}).get("csrf_token", api.csrf)
        say("logged in", "shoot")

        # THE FIRST LOGIN IS A PASSWORD CHANGE, because bootstrap-admin now sets
        # password_change_required and the API refuses every other route until it is replaced
        # (E-AUTH-007). A shoot that skipped this would be measuring a state no pharmacy can be in.
        changed_pw = admin_password + "-changed"
        cc, ch = api.call(
            "POST",
            "/auth/password/change",
            body={"current_password": admin_password, "new_password": changed_pw},
        )
        if cc != 200:
            raise SystemExit(f"shoot: the first password change answered {cc}: {ch}")
        admin_password = changed_pw
        code, login = api.call("POST", "/auth/login", body={"username": "shoot", "password": admin_password})
        if code != 200:
            raise SystemExit(f"shoot: login after the change answered {code}: {login}")
        api.token = (login.get("data") or {}).get("access_token", "")
        api.csrf = (login.get("data") or {}).get("csrf_token", api.csrf)
        say("password changed", "and signed in again")
        # THE SHORTFALL, THROUGH THE API. A medication the catalogue did not have, stock received
        # against it, and a reorder point above that stock - so the engine has a reason to want more.
        branches = api.call("GET", "/inventory/branches")
        payload = branches[1].get("data") if isinstance(branches[1], dict) else branches[1]
        if isinstance(payload, dict):
            payload = payload.get("items") or payload.get("branches") or []
        branch = payload[0] if isinstance(payload, list) and payload else None
        branch_id = branch.get("id") if isinstance(branch, dict) else None
        if not branch_id:
            raise SystemExit(f"shoot: no branch id from /inventory/branches: {branches[1]}")
        say("branch", branch_id)

        # A MEDICATION WITH A PACKAGING LEVEL, because a plan line is priced per purchase level and the
        # record endpoint refuses a line without one (measured: 422 packaging_id uuid_type on a medication
        # created without packaging).
        uc, units = api.call("GET", "/catalog/units")
        unit_list = (units.get("data") or []) if isinstance(units, dict) else []
        if isinstance(unit_list, dict):
            unit_list = unit_list.get("items") or []
        unit_id = unit_list[0].get("id") if unit_list else None
        if not unit_id:
            raise SystemExit(f"shoot: no unit to build a packaging level from: {units}")
        say("unit", unit_id)

        med_code, med = api.call(
            "POST",
            "/medications",
            body={
                "trade_name": "Shoot Paracetamol 500",
                "trade_name_ar": "شوت باراسيتامول 500",
                "scientific_name": "Paracetamol",
                "strength": "500",
                "dosage_form": "tablet",
                "packaging": {
                    "level": 1,
                    "unit_id": unit_id,
                    "name_ar": "شريط",
                    "selling_price": "12.00",
                },
            },
        )
        med_id = ((med.get("data") or {}) if isinstance(med.get("data"), dict) else {}).get("id")
        if med_code not in (200, 201) or not med_id:
            raise SystemExit(f"shoot: creating the medication answered {med_code}: {med}")
        say("medication", med_id)

        rc, rec = api.call(
            "POST",
            "/inventory/receive",
            body={
                "branch_id": branch_id,
                "medication_id": med_id,
                "batch_number": "SHOOT-1",
                "expiry_date": "2027-12-31",
                "quantity": "5",
                "purchase_price": "10",
            },
        )
        if rc not in (200, 201):
            raise SystemExit(f"shoot: receiving stock answered {rc}: {rec}")
        say("received", "5 units at 10.00")

        sc, st = api.call(
            "PATCH",
            "/inventory/settings",
            body={"branch_id": branch_id, "medication_id": med_id, "reorder_point": "50", "min_stock_level": "20"},
        )
        if sc not in (200, 201):
            raise SystemExit(f"shoot: setting the reorder point answered {sc}: {st}")
        say("reorder point", "50, min 20, on hand 5")

        ec, plan = api.call("GET", f"/purchases/replenishment?branch_id={branch_id}")
        if ec != 200:
            raise SystemExit(f"shoot: the engine answered {ec}: {plan}")
        rows = (plan.get("data") or [])
        say("engine", f"{len(rows)} row(s)")
        if not rows:
            raise SystemExit(
                "shoot: the engine returned NO LINES for a branch with 5 on hand and a reorder point of 50. "
                "That is a finding about the engine, not a fixture problem - the fixture is not written."
            )
        # THE RUN IS RECORDED THROUGH THE PRODUCT'S OWN ENDPOINT. The engine's answer above is what it
        # produced; this writes it down the way the engine writes it down, so the plan the screen reads
        # is the recorded run rather than a shape we invented.
        import datetime as _dt
        import uuid as _uuid

        lines = []
        for row in rows:
            lines.append(
                {
                    "medication_id": row.get("medication_id"),
                    "packaging_id": row.get("purchase_packaging_id"),
                    "on_hand_qty": row.get("sellable_quantity"),
                    "on_order_qty": row.get("on_order_quantity"),
                    "sold_qty_window": row.get("sold_units"),
                    "demand_window_days": row.get("demand_window_days"),
                    "suggested_qty": row.get("units_to_reorder_point") or row.get("position_quantity"),
                    "reason_code": (row.get("reasons") or ["below_reorder_point"])[0],
                    "days_of_cover": row.get("days_of_cover"),
                    "reorder_point": row.get("reorder_point"),
                    "min_stock_level": row.get("min_stock_level"),
                    "inputs": {"captured_by": "shoot_plan.py", "reasons": row.get("reasons") or []},
                }
            )
        run_id = str(_uuid.uuid4())
        body = {
            "branch_id": branch_id,
            "rule_name": "replenishment",
            "rule_version": "capture-1",
            "as_of": _dt.date.today().isoformat(),
            "run_id": run_id,
            "lines": lines,
        }
        rc2, recorded = api.call("POST", "/purchases/plan/runs", body=body)
        if rc2 not in (200, 201):
            raise SystemExit(f"shoot: recording the run answered {rc2}: {recorded}")
        say("run recorded", run_id)

        pc, plan_now = api.call("GET", f"/purchases/plan?branch_id={branch_id}")
        if pc != 200:
            raise SystemExit(f"shoot: reading the plan answered {pc}: {plan_now}")
        plan_rows = (plan_now.get("data") or {}).get("lines") or []
        say("plan", f"{len(plan_rows)} line(s)")
        if not plan_rows:
            raise SystemExit("shoot: the recorded plan reads back with no lines - not writing a fixture")

        OUT.write_text(
            json.dumps(
                {
                    "captured_from": "a live API: engine answer recorded through POST /purchases/plan/runs",
                    "licence_id": licence_id,
                    "licence_trust_set": "capture-trust build (dev keys merged by scripts/dev_server.py)",
                    "run_id": run_id,
                    "run_inputs": {
                        "medication": "Shoot Paracetamol 500 (created by the shoot)",
                        "received": "5 units at purchase price 10.00, batch SHOOT-1, expiry 2027-12-31",
                        "reorder_point": "50",
                        "min_stock_level": "20",
                    },
                    "engine_rows": rows,
                    "recorded_plan": plan_rows,
                },
                indent=1,
                ensure_ascii=False,
            )
            + "\n"
        )
        say("fixture written", str(OUT))
        say("next", "the four purchases rows judge against these lines")
        json.dumps({"hwid": hwid, "dsn": args.dsn})
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
