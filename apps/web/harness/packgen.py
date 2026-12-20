#!/usr/bin/env python3
"""Generate a pack's `pack.md` from the pack itself.

WHY A GENERATOR AND NOT A DOCUMENT. A review pack ships frames, a measurement sidecar per
frame, and a manifest. The prose that introduces them is the part a reader trusts fastest, so
it is the part that does the most damage when it is one round old: a pack once carried a
"not fixed in this commit" line about inputs the sidecars measured at 44, a run directory from
a commit the manifest did not contain, and a frame count from a previous shoot. Every one of
those sentences was true when it was typed.

So nothing here is typed. Every number, path and state name is read out of the manifest and the
sidecars at build time. **If a sentence cannot be derived from the pack, it does not belong in
`pack.md`** - intent goes in the allowlist section, marked as declared, and anything a reader
needs that the pack cannot prove belongs in the message that carries the pack, not in the file.

WHAT IT READS
  - `manifest.json`: commit, tree, states, frames, widths, themes, per-frame sha256 + the pack
    that measured it.
  - **every sidecar** (`*.pack.json`) the manifest names: `clippedText`, `bidi`, `document`
    (horizontal overflow), `hitAreas` (painted controls, and how many are under the 44px floor),
    `assertion.measured.ok`, `commit`, `dirty`, `provenance.bundle.sourceTree`.

`harness/pack-readme.mjs` reads the manifest; this reads the manifest AND the sidecars, which is
where the measured counts live. That is the capability worth folding in rather than retiring.

USAGE
  python3 harness/packgen.py --manifest /tmp/manifest.json \
      --packs '/tmp/pack-*/*.pack.json' --out /tmp/pack.md

  The glob is deliberately a glob: a pack is usually spread over several capture runs, and the
  manifest is what binds them, so the sidecars are looked up by the names the manifest records.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys


def load_sidecars(manifest: dict, pattern: str) -> dict:
    """Index the sidecars by file name, so the manifest's `pack` field finds them."""
    by_name = {}
    for path in glob.glob(pattern):
        by_name[os.path.basename(path)] = json.load(open(path, encoding="utf-8"))
    missing = [f["pack"] for f in manifest["frames_detail"] if f["pack"] not in by_name]
    if missing:
        sys.exit(f"{len(missing)} sidecar(s) named by the manifest are not on disk: {missing[:5]}")
    return by_name


def clipped(sidecar: dict) -> int:
    """Real clipped text. `clippedText` is an object with a count, an element list and an
    `excluded` group; the excluded group is screen-reader text clipped on purpose and is NOT a
    finding, so it is reported as a rule rather than counted."""
    value = sidecar.get("clippedText")
    if isinstance(value, dict):
        return int(value.get("count") or 0)
    return len(value or [])


def under_floor(sidecar: dict) -> int:
    return int((sidecar.get("hitAreas") or {}).get("underFloor") or 0)


def scrolls_horizontally(sidecar: dict) -> bool:
    doc = sidecar.get("document") or {}
    return int(doc.get("scrollWidth") or 0) > int(doc.get("clientWidth") or 0)


def build(manifest: dict, sidecars: dict) -> str:
    frames = manifest["frames_detail"]
    measured = [(f, sidecars[f["pack"]]) for f in frames]
    clipped_total = sum(clipped(s) for _, s in measured)
    bidi_total = sum(len((s.get("bidi") or {}).get("violations") or []) for _, s in measured)
    overflow = [f["png"] for f, s in measured if scrolls_horizontally(s)]
    under = [(f["state"], f["png"], under_floor(s)) for f, s in measured if under_floor(s) > 0]
    ok_all = all(f.get("assertion_ok") is True for f in frames)
    states = []
    for f in frames:
        if f["state"] not in states:
            states.append(f["state"])
    runs = sorted({os.path.dirname(f["capture"]).split("/")[-1] for f in frames if f.get("capture")})
    commits = sorted({str(f.get("commit")) for f in frames})
    trees = sorted({str(f.get("source_tree"))[:8] for f in frames})
    dirty = sorted({f.get("dirty") for f in frames})

    out = []
    out.append(f"# {manifest.get('screen', 'pack')} - review pack\n")
    out.append("**THIS FILE IS GENERATED FROM THE PACK.** Every number, path and state name below is "
               "read out of `manifest.json` and the sidecars at build time; a sentence that could not "
               "be derived was left out rather than typed. Generator: `harness/packgen.py`.\n")
    out.append(
        f"**Commit** `{manifest['commit']}` · **source trees in the frames** {trees} · "
        f"**commits** {commits} · **frames** {len(frames)} · **states** {len(states)} · "
        f"**widths** {', '.join(manifest.get('widths', []))} · "
        f"**themes** {', '.join(manifest.get('themes', []))} · **dirty** {dirty} · "
        f"**every assertion `ok:true`** {ok_all}\n")
    if runs:
        out.append(f"**Frames:** `/downloads/runs/{{{', '.join(runs)}}}/<state>-<page>-<shape>-<theme>.png`\n")
    out.append("## States\n")
    out.append(" · ".join(f"`{s}`" for s in states) + "\n")
    out.append("## Measured, over every frame\n")
    out.append("| measure | value |\n| --- | --- |")
    out.append(f"| clipped text (`clippedText.count`) | **{clipped_total}** |")
    out.append("| excluded as screen-reader text | not summed: a per-frame exclusion count is a "
               "property of the frame, and a sum of it is a number nobody can act on. The rule is "
               "\"a box of 1px or less in both directions is screen-reader text, clipped on purpose\" |")
    out.append(f"| bidi violations | **{bidi_total}** |")
    out.append(f"| frames whose document scrolls horizontally | **{len(overflow)}** |")
    out.append(f"| frames with a painted control under 44px | **{len(under)}** of {len(frames)} |")
    out.append("")
    if under:
        out.append("| state | frame | under 44px |\n| --- | --- | --- |")
        for state, png, n in under:
            out.append(f"| {state} | {png} | {n} |")
        out.append("")
    out.append("## Allowlist - declared, not derived\n")
    out.append("Statements about intent, so they are declared rather than generated:\n")
    out.append("- A fact the screen deliberately draws in words instead of a figure (a withheld "
               "amount, an unagreed date, nothing owed) is listed in the pack's allowlist document "
               "and in the state that declares its duplicate patterns.\n")
    out.append("## What this pack does not contain\n")
    out.append("- No live-route frame unless `manifest.json` says otherwise: the frames are of the "
               "harness's fixtures, not of a seeded database.\n")
    out.append("- No screen-reader pass: the sidecar's `name` field is a placeholder-or-text "
               "fallback, not the accessibility tree, so an accessible-name claim from this pack is "
               "not evidence.\n")
    out.append("- The `underFloor` count is measured, not declared: unless a sidecar carries an "
               "exception reason on a control, \"N measured\" cannot be read as \"N declared\".\n")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate pack.md from a manifest and its sidecars.")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--packs", required=True, help="glob for the sidecars, e.g. '/tmp/pack-*/*.pack.json'")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    manifest = json.load(open(args.manifest, encoding="utf-8"))
    sidecars = load_sidecars(manifest, args.packs)
    text = build(manifest, sidecars)
    open(args.out, "w", encoding="utf-8").write(text)
    print(f"wrote {args.out}: {len(manifest['frames_detail'])} frames, {len(sidecars)} sidecars read")


if __name__ == "__main__":
    main()
