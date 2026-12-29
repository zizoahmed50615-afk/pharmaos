# Frame provenance, and the duplicate check that cannot fire

Two rules for every capture rig in this programme, learned the expensive way on 19 Dec.

## 1. A frame carries its own provenance, and the manifest reads it back

Write the facts into the PNG as `tEXt` chunks at capture time — `Tree` (commit), `Page`,
`Viewport`, `Font` (from `getComputedStyle`), `CapturedAt`, `Branch`, `Theme`, `State` — and
generate the manifest by **parsing those chunks out of the file**, never from what the shooter
reports. A manifest built from the shooter's own values is a claim; one built from the bytes is
evidence. `make-manifest.py` refuses a frame with no chunks, a frame whose `Tree` disagrees with
its pack, and a frame whose `State` disagrees with its filename.

A pack was withdrawn tonight because its frames could not prove which commit or state they came
from. A filename is not proof.

## 2. The duplicate check must hash the PIXELS, not the file

Identical bytes cannot be two states — so the check is right in spirit and wrong in
implementation if it hashes the whole file.

**Writing a different `State` chunk into a copied PNG changes its bytes.** So a whole-file
`sha256` can only catch a file copied _without_ its chunks, and once provenance is embedded in
the frames, the provenance itself defeats the duplicate check. The fix for one defect disables
the guard against another, and neither shows it.

Hash the concatenated `IDAT` payload instead: that is the image and nothing else. Two frames
with different states, themes or viewports that share an `IDAT` hash are the same picture, and
the check must refuse the set and print both badges.

Both were verified by planting the failure and watching the check fire. A check that has not
been made to fail has not been shown to work.
