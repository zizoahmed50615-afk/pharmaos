#!/usr/bin/env python3
"""Turn the rig's token file into shell exports for real-route.mjs.

`apps/api/scripts/dev_seed_stores_rig.py` writes /tmp/rig-tokens.json as
{role: {"access": <cookie value>, "csrf": <cookie value>}} for owner, cashier,
pharmacist and branch_manager. `harness/real-route.mjs` reads the session from the
environment (REAL_ACCESS_TOKEN / REAL_CSRF), which is the only way a cookie should
reach it: never on a command line, where it lands in the process table and in the
shell's history.

    eval "$(tools/rig/tokens_to_env.py --tokens /tmp/rig-tokens.json --role owner)"

It prints exports and nothing else, so it composes with eval and with `set -e`.
A missing role is an error rather than an empty session, because an empty session
produces a frame of the login page that looks like a captured screen.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tokens", default="/tmp/rig-tokens.json")
    ap.add_argument("--role", default="owner")
    args = ap.parse_args()

    try:
        with open(args.tokens, encoding="utf-8") as fh:
            sessions = json.load(fh)
    except OSError as exc:
        print(f"tokens_to_env: cannot read {args.tokens}: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"tokens_to_env: {args.tokens} is not JSON: {exc}", file=sys.stderr)
        return 1

    session = sessions.get(args.role)
    if not isinstance(session, dict) or not session.get("access"):
        print(
            f"tokens_to_env: no usable session for role {args.role!r} "
            f"(have {sorted(sessions)}); the seeder did not log that role in",
            file=sys.stderr,
        )
        return 1

    print(f"export REAL_ACCESS_TOKEN={shlex.quote(str(session['access']))}")
    print(f"export REAL_CSRF={shlex.quote(str(session.get('csrf', '')))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
