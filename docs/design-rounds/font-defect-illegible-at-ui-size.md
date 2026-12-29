# `@fontsource-variable/cairo@5.2.7` is illegible at UI size: a waw reads as `g` and a beh loses its tooth

Found 19 Dec by the inventory lane's probe and confirmed independently on the render harness.
**Diagnosis corrected the same day** — see "What it is not" below. The first reading was a corrupt
cmap; the file's cmap is correct, and the defect is that these outlines cannot be read at 12 and 13px.

## The defect

With `Cairo Variable` applied at the product's UI sizes, **an isolated waw (و) reads as a Latin `g`**
and **an initial beh (ب) is not there**:

- «بين 1 و30 يومًا» reads as «ين 1 30g يومًا»
- «و — ب — بين» reads as «g — ـب — ين»

The DOM string, the CSS and the box metrics are all correct. The glyphs are the right glyphs.

## What it is not: the cmap is correct

Measured on the file itself (`fontTools` over `cairo-arabic-wght-normal.woff2`), and independently by
the release queue:

| property                 | measured                                                     |
| ------------------------ | ------------------------------------------------------------ |
| U+0648 (و)               | `uni0648` — present, mapped, correct                         |
| U+0628 (ب)               | `uni0628` — present, a composite of `uni066E` + `dotabovear` |
| U+0067 (`g`) in the cmap | **absent**                                                   |
| a glyph named `g`        | **none** — 393 glyphs, none of them `g`                      |
| units per em             | 1000                                                         |

So the `g` cannot come from a bad map. **It is the outline of `uni0648` itself**: one contour, bbox
(40, −221, 470, 500) — a bowl with a descender, which a Latin reader reads as a `g`. Cairo draws it
that way on purpose and at display sizes it is a waw.

And the beh has ink: `uni0628` resolves to `uni066E` + dot, and the word-initial body `uni066E.init`
is 206 units wide at 1000 upem — **0.206em, which at 13px is about 2.7px of tooth carrying a hairline
stem. It renders as roughly one pixel and disappears, while its dot survives.** That is what "paints
as nothing" looks like in a frame, and it is a size problem, not a missing glyph.

## The file, not the pipeline

Two measurements, both on `licence/recovery-screen`, and both still valid — they are what made the
corrupt-file hypothesis falsifiable, and they falsified it:

1. **Byte equality.** The bundle inlines its fonts as base64 in `app.css`. Decoding all ten
   `@font-face` payloads and hashing them against the package gives:

   | bundled family | sha256 (first 16)  | package file                        |
   | -------------- | ------------------ | ----------------------------------- |
   | Cairo Variable | `748022f50c427456` | `cairo-arabic-wght-normal.woff2`    |
   | Cairo Variable | `da6ada83c3a87c2f` | `cairo-latin-ext-wght-normal.woff2` |
   | Cairo Variable | `82c13cbd1352d76e` | `cairo-latin-wght-normal.woff2`     |

   The shipped Arabic face is byte-identical to the package's. Nothing in the build rewrote it, so
   the defect is in the file the publisher ships and no rebuild will change it.

2. **A raw render with no bundler in the path.** A standalone HTML with one `@font-face` pointing at
   the file by relative path, no app CSS, no hashing, no minification, reproduces both failures at
   48px and 16px. `document.fonts` reports `CairoRaw: loaded` and the Latin subset **unloaded**.

   **The unloaded Latin subset is not evidence of a bad map, and this document said it was.** It
   means the Latin face never entered the cascade, so the shapes on screen are the Arabic face's own
   outlines. The observation was right; the inference drawn from it was wrong, and the inference is
   what a reader would have carried into the next font.

## The other Arabic face fails the same way

`cairo-arabic-standard-normal.woff2` — the `standard.css` variant — shows the **same two failures**,
rendered side by side with the `wght` face and with `system-ui`. Only `system-ui` is correct.

So the fix is not "import `standard.css` instead", and it is not a reinstall or a version bump within
this package. Two subsets of one package, same illegibility.

## What a font gate must report

**Not which faces loaded, and not whether the ink is "correct".** Both pass on Cairo: every face
loads, and the ink is the ink the file contains. Both answer a question that is not the one that bit
us.

What catches this class is **a size-stated legibility measurement**:

1. **At 12 and 13px, does the beh's tooth survive?** Measure the ink of the word-initial beh (beh
   joined to a tatweel, minus the tatweel alone) at 12, 13 and 24px, normalised by area. A face whose
   tooth collapses loses most of that difference between 13 and 24px.
2. **At the same size, does the waw read distinctly from a Latin `g`?** Rasterise both, normalise
   each to its bounding box, and compare the masks. A waw whose outline _is_ a `g` shape lands close.

The loaded-face report stays as a **precondition** — a face that did not load cannot be judged — but
it is never the check. The probe lives in `apps/web/harness/render.mjs` and runs on every capture, so
a set cannot be shot in a face that fails it.

## The decision: the system stack, named

**Taken 19 Dec on the evidence above: Cairo is removed, not switched.** Both Arabic subsets in 5.2.7
fail the same way (`cairo-arabic-wght-normal.woff2` sha256 `748022f50c427456…`,
`cairo-arabic-standard-normal.woff2` sha256 `95b94141d6960707…`), so there is no face in the package to
switch to and no version in it to trust. **The product's language is not tradeable for a typeface.**

`--font-arabic` is now a named stack rather than `system-ui`, because `system-ui` resolves to a
different face on Windows, macOS and Linux, and a set shot on one machine would then not match the same
set shot on another - the hash-comparison discipline would silently stop meaning anything:

```css
--font-arabic: 'Segoe UI', Tahoma, 'Noto Naskh Arabic', Arial, sans-serif;
```

Segoe UI first (Windows 10/11 Arabic, the target platform), Tahoma second (present on every Windows
since XP), Noto Naskh for the Linux boxes lanes run on, Arial as a floor. **A named stack is a font a
manifest can record; `system-ui` is a font a manifest can only describe.**

Two consequences, both recorded here rather than discovered later:

1. **Frames are comparable only within one resolved face.** This box resolves the stack to Noto Naskh
   Arabic (`Segoe UI` and `Tahoma` are absent, `fc-match 'Noto Naskh Arabic'` returns
   `NotoNaskhArabic-Regular.ttf`); a Windows box resolves it to Segoe UI. A frame shot here proves the
   Arabic draws and the layout holds, and it is not pixel-identical to the Windows target. Every
   manifest records the **resolved** family per frame (`document.fonts` / computed style), not the
   declared stack, and a cross-machine comparison names both.
2. **`@fontsource-variable/cairo` is removed from `apps/web/package.json`** in the same commit, so the
   broken bytes cannot come back by an import someone adds later. `@fontsource-variable/inter` stays:
   it is the numerals face and was never in this defect.

The font-coverage gate - the one that would have caught this before six screens shipped on it - is
deliberately not built tonight; it is the first item when the launch push ends, and until then this
document is the guard.
