"""Stage 2: resolve locally-unmatched Egyptian ingredient tokens through the public
RxNav API (approximateTerm -> concept properties -> IN). Only exact or whole-word
containment matches are accepted; a fuzzy-only candidate is rejected.

Progress is cached in remote_cache.json so the run can be resumed in chunks.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from identity import norm

BASE = "https://rxnav.nlm.nih.gov/REST"
LOCK = threading.Lock()


def get_json(url: str, tries: int = 3):
    # Checked, not assumed: the ruff config carries a documented S310 exemption for
    # this file because the URL is assembled from BASE plus a REST path.
    if not url.startswith("https://"):
        raise SystemExit(f"refusing a non-https URL: {url}")
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                return json.load(r)
        except (OSError, ValueError):
            # Narrow on purpose: URLError is an OSError and a bad payload raises
            # JSONDecodeError, a ValueError. Anything else is a bug in this script
            # and must not be retried into silence.
            time.sleep(0.6 * (attempt + 1))
    return None


def tty_of(rxcui: str):
    d = get_json(f"{BASE}/rxcui/{rxcui}/properties.json")
    if not d:
        return None, None
    p = d.get("properties") or {}
    return p.get("tty"), p.get("name")


def in_parent(rxcui: str):
    d = get_json(f"{BASE}/rxcui/{rxcui}/related.json?tty=IN")
    if not d:
        return None
    for grp in d.get("relatedGroup", {}).get("conceptGroup", []):
        if grp.get("tty") == "IN":
            for c in grp.get("conceptProperties", []):
                return c["rxcui"], c["name"]
    return None


def resolve(token: str):
    url = f"{BASE}/approximateTerm.json?term={urllib.parse.quote(token)}&maxEntries=5"
    d = get_json(url)
    if not d:
        return None
    cands = (d.get("approximateGroup") or {}).get("candidate") or []
    words = set(token.split())
    best = None
    for c in cands:
        name = (c.get("name") or "").strip()
        if not name:
            continue
        n = norm(name)
        if n == token:
            best = (c["rxcui"], name, 0.90, "rxnav_exact")
            break
        if words and words <= set(n.split()):
            best = best or (c["rxcui"], name, 0.85, "rxnav_contained")
    if not best:
        return None
    rxcui, name, conf, method = best
    tty, props_name = tty_of(rxcui)
    if tty == "IN":
        return {
            "rxcui": rxcui,
            "name": props_name or name,
            "confidence": conf,
            "method": method,
        }
    if tty in ("PIN", "MIN"):
        parent = in_parent(rxcui)
        if parent:
            return {
                "rxcui": parent[0],
                "name": parent[1],
                "confidence": 0.85,
                "method": method + "_via_" + tty.lower(),
            }
    return None


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokens", required=True, help="unmatched token list from identity.py")
    parser.add_argument("--token-matches", default="token_matches.json")
    parser.add_argument("--cache", default="remote_cache.json")
    parser.add_argument("--min-products", type=int, default=3)
    parser.add_argument("--limit", type=int, default=400, help="tokens per run (resumable)")
    args = parser.parse_args()

    if os.path.exists(args.cache):
        with open(args.cache, encoding="utf-8") as handle:
            cache = json.load(handle)
    else:
        cache = {}
    if os.path.exists(args.token_matches):
        with open(args.token_matches, encoding="utf-8") as handle:
            done_local = json.load(handle)
    else:
        done_local = {}
    with open(args.tokens, encoding="utf-8") as handle:
        token_rows = json.load(handle)
    counts: Counter[str] = Counter({item["token"]: item["products"] for item in token_rows})
    todo = [
        (t, c)
        for t, c in counts.most_common()
        if t not in done_local and t not in cache and c >= args.min_products
    ]
    print(f"todo tokens (>=3 products, unresolved): {len(todo)}")
    todo = todo[: args.limit]
    print(f"this chunk: {len(todo)}")
    t0 = time.time()
    results = {}

    def work(item):
        t, _c = item
        return t, resolve(t)

    with ThreadPoolExecutor(max_workers=8) as ex:
        for t, res in ex.map(work, todo):
            cache[t] = res
            results[t] = res
    with open(args.cache, "w", encoding="utf-8") as handle:
        json.dump(cache, handle, indent=0)
    hits = {k: v for k, v in results.items() if v}
    print(f"resolved {len(hits)}/{len(todo)} in {time.time()-t0:.0f}s")
    for k, v in list(hits.items())[:25]:
        print(f"  {k!r} -> {v['name']!r} ({v['method']}, {v['confidence']})")


if __name__ == "__main__":
    main()
