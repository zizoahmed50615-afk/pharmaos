"""Fetch the RxNorm ingredient vocabulary (tty=IN) from the public RxNav API.

RxNorm normalised names and RxCUIs are U.S. government work, public domain and
freely redistributable; NLM asks that products using them carry the
acknowledgement shown on the About page. No UMLS licence is needed for this
subset (the full monthly release does need one, and is not used here).
"""

from __future__ import annotations

import argparse
import json
import urllib.request

URL = "https://rxnav.nlm.nih.gov/REST/allconcepts.json?tty=IN"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="rx_in.json")
    args = parser.parse_args()
    # Checked, not assumed: the ruff config carries a documented S310 exemption for
    # this file because the URL is a constant rather than a literal at the call.
    if not URL.startswith("https://"):
        raise SystemExit(f"refusing a non-https URL: {URL}")
    with urllib.request.urlopen(URL, timeout=120) as response:
        payload = response.read()
    data = json.loads(payload)
    concepts = data["minConceptGroup"]["minConcept"]
    with open(args.out, "wb") as handle:
        handle.write(payload)
    print(f"{len(concepts)} RxNorm ingredient concepts written to {args.out}")


if __name__ == "__main__":
    main()
