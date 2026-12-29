# `@fontsource-variable/cairo@5.2.7` ships Arabic faces that cannot draw «بين»

Found 19 Dec by the inventory lane's probe and confirmed independently on the render harness.

## The defect

With `Cairo Variable` applied, an **isolated waw (و) paints as a Latin `g`** and an **initial beh
(ب) paints as nothing**:

- «بين 1 و30 يومًا» renders as «ين 1 30g يومًا»
- «و — ب — بين» renders as «g — ـب — ين»

The DOM string, the CSS and the box metrics are all correct. Only the glyphs are wrong.

## The file, not the pipeline

Two measurements, both on `licence/recovery-screen`:

1. **Byte equality.** The bundle inlines its fonts as base64 in `app.css`. Decoding all ten
   `@font-face` payloads and hashing them against the package gives:

   | bundled family | sha256 (first 16)  | package file                        |
   | -------------- | ------------------ | ----------------------------------- |
   | Cairo Variable | `748022f50c427456` | `cairo-arabic-wght-normal.woff2`    |
   | Cairo Variable | `da6ada83c3a87c2f` | `cairo-latin-ext-wght-normal.woff2` |
   | Cairo Variable | `82c13cbd1352d76e` | `cairo-latin-wght-normal.woff2`     |

   The shipped Arabic face is byte-identical to the package's. Nothing in the build rewrote it.

2. **A raw render with no bundler in the path.** A standalone HTML with one `@font-face` pointing at
   the file by relative path, no app CSS, no hashing, no minification, reproduces both failures at
   48px and 16px. `document.fonts` reports `CairoRaw: loaded` and the Latin subset **unloaded** —
   so the `g` is drawn from the Arabic subset's own cmap, not from a fallback.

## The other Arabic face is broken too

`cairo-arabic-standard-normal.woff2` — the `standard.css` variant — shows the **same two failures**,
rendered side by side with the `wght` face and with `system-ui`. Only `system-ui` is correct.

So the fix is not "import `standard.css` instead", and it is not a reinstall or a version bump within
this package. The family, as packaged, cannot render the product's language.

## What a font gate must report

`document.fonts` telling us which faces **loaded** is what separated "wrong glyph from the right
font" from "right glyph from the wrong font". They look identical on screen and are fixed in
different places, so a coverage gate reports both: the faces that loaded, and the ink.

## The decision: the system stack, named

**Taken 19 Dec on the evidence above: Cairo is removed, not switched.** Both Arabic subsets in 5.2.7
carry the same bad cmap (`cairo-arabic-wght-normal.woff2` sha256 `748022f50c427456…`,
`cairo-arabic-standard-normal.woff2` sha256 `95b94141d6960707…`), so there is no face in the package to
switch to and no version in it to trust. The product's language is not tradeable for a typeface.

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
