#!/usr/bin/env python
"""F-07b — sign an update package with the vendor's update key.

Run this on the release machine, next to the built installer, with the private
half of the update key. It writes `<setup>.manifest.json` beside the package; the
installer and `pharmaos-api update verify` read that file and refuse anything
they cannot prove.

The private key never ships and never enters the repository. On the device the
matching public key is baked into `licensing/vendor_key.py`
(`UPDATE_PUBLIC_KEY_PEM` + `UPDATE_ACCEPTED_KIDS`), which is the only change
needed when the owner's real key arrives.

Usage:
  python scripts/sign_update_manifest.py \\
      --key-file C:\\keys\\pharmaos-update-key.pem --kid 3f9a1c2d \\
      --version 1.2.0 --build 20261212000000 --channel stable \\
      --min-from-version 1.1.0 --schema-version 20261212001500 \\
      --package-dir dist --file PharmaOS-Setup-1.2.0.exe
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pharmaos_api.licensing.update_manifest import build_manifest_body, sign_update_manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="sign a PharmaOS update package")
    parser.add_argument("--key-file", required=True, help="Ed25519 private key (PEM)")
    parser.add_argument("--kid", required=True, help="key id the device must accept")
    parser.add_argument("--version", required=True)
    parser.add_argument("--build", required=True, help="build stamp, e.g. 20261212000000")
    parser.add_argument("--channel", default="stable", choices=["stable", "beta"])
    parser.add_argument("--min-from-version", required=True, help="oldest version that may upgrade")
    parser.add_argument("--schema-version", required=True, help="schema this package migrates to")
    parser.add_argument("--package-dir", required=True, help="directory holding the files")
    parser.add_argument(
        "--file",
        action="append",
        required=True,
        help="file inside --package-dir to list and hash (repeatable)",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="manifest path (default: <package-dir>/<version>.manifest.json)",
    )
    args = parser.parse_args(argv)

    key = serialization.load_pem_private_key(Path(args.key_file).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        print("the update key must be Ed25519", file=sys.stderr)
        return 2

    body = build_manifest_body(
        version=args.version,
        build=args.build,
        channel=args.channel,
        kid=args.kid,
        min_from_version=args.min_from_version,
        schema_version=args.schema_version,
        package_dir=Path(args.package_dir),
        files=list(args.file),
    )
    signed = sign_update_manifest(body, private_key=key, kid=args.kid)
    out = Path(args.out) if args.out else Path(args.package_dir) / f"{args.version}.manifest.json"
    out.write_text(json.dumps(json.loads(signed), indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {out} for {len(body['files'])} file(s), kid {args.kid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
