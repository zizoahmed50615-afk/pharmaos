# Rig notes: what bit the instrument, so the next lane does not pay for it twice

Each entry is a way a capture produced a plausible frame that was not the state it claimed, how it was
found, and the rule that replaces it. The rule is the part worth copying; the story is why it exists.

## 1. Two buttons reading the same word on one page

`/settings` has two buttons whose text is exactly «حفظ»: the branch card's submit and the tax profile's
submit. The first is disabled whenever that form is untouched, so a rig that finds a button by its label
clicks a disabled control, records "clicked while disabled", and reports the page as refusing a click
nobody made.

**Rule.** Find a form control through its form, not through its label:
`document.querySelector('input.numeric[required]').closest('form').querySelector('button[type=submit]')`.
Read `disabled` at the moment of the click and put it in the frame's state, so "clicked" is a measurement
and not an assumption. When a page has a control that is disabled by default, the enabled/disabled pair is
itself worth recording: it is how the page says "nothing to save yet".

## 2. `DOM.setFileInputFiles` does not run React's `onChange`

Setting files on an `<input type=file>` through CDP sets the element's files and nothing else: React's
handler never runs, no request is made, and the frame shows the page as though nothing was chosen. The
first attempt read `[role="alert"]` as empty and nearly filed "the upload error renders nowhere".

**Rule.** After `DOM.setFileInputFiles`, dispatch the event on the same element:
`el.dispatchEvent(new Event('change', { bubbles: true }))`, then assert something observable followed (a
toast row, an alert paragraph, a network request). And select the input by what it accepts, not by
position: `/settings` has two file inputs, and `input[type=file]` is the backup-restore one. The licence
input is `input[type=file][accept=".license"]`.

## 3. A plain toast lives three seconds

`lib/toast-store.ts` gives a toast without an action a 3000ms life. A rig that waits 3.5s for the page to
settle photographs the page after the message has left, and the frame then proves the opposite of what it
is labelled.

**Rule.** Wait inside the life (1.5s is enough for a mutation to settle) and assert the row exists at the
moment of capture: `document.querySelectorAll('.fixed.bottom-4 [role="presentation"]').length`. Put that
count in the frame's state. If the state is supposed to persist, take a second frame after the life has
expired and show that it did.

## 4. Measure the edge, do not eyeball it

A toast looked flush to the viewport edge in the upload frame, which reads as clipping. The rect said
left 61, right 374 in a 390 viewport, `scrollWidth == clientWidth`: 16px inside the edge, no clipping, no
defect. The picture was wrong and the numbers were right.

**Rule.** Any claim about an edge, an overflow, a target size or an alignment comes from a rect, a computed
style, or a range around the glyphs - never from looking harder at the image. Record the numbers in the
frame's state so the next reader can check the claim without re-shooting.

## 5. A full-page device-metrics override makes `scrollIntoView` a no-op

To capture a long page in one frame the rig sets the viewport height to the document height. Every later
`scrollIntoView` in that session then does nothing (there is nowhere to scroll), `window.scrollY` reads 0,
and the frame is a 390x4994 strip the reader downscales into unreadability.

**Rule.** Reset the metrics to the real viewport before shooting a state that is _about_ one card, and
record the scroll offset. A frame whose subject is one control should be one screen tall.

## 6. The stored licence status does not recompute per request

Grace is not a state a licence is _uploaded_ into; it is what the device becomes once `valid_until` has
passed. The stored row keeps the status it was activated with, so a rig that uploads a short licence and
then polls `/license/status` keeps being told `active` even after the expiry instant. Uploading a licence
that is _already_ expired is refused at activation instead, and the card then shows «ينتهي الترخيص قريبًا»

- a different state with a different sentence, which is easy to photograph and call grace.

**Rule.** Upload a licence valid for 60-90 seconds, wait past `valid_until`, **reload the page** so the row is
recomputed, then read the state before shooting - and shoot in a call of its own, because the wait plus four
captures does not fit one call.

## 7. The database the API is on is part of the capture, and it is not the shell's to say

A restart that dropped `DATABASE_URL` brought the API up on another database. Every screen answered with
plausible data, the licence card showed a state, and the frames looked exactly like settings frames. Nothing
in the picture could have said which database it came from; it was caught only because the status body was
read and said `status: "error"`.

**Rule.** `GET /api/v1/health` now returns the database **name** the process is connected to (name only,
never the URL). The capture records it in the pack as `api: {database, status}` together with the database
the run _declared_, and `frames-stamp.mjs` refuses a pack that names no database, an API whose status is not
`ok`, or a declared database that does not match the API's answer. The name goes into every frame's
provenance chunks beside the identity, so a frame separated from its pack still says which database it is a
picture of.

## 8. A capture-time field filled by a later reading is a claim the frame never earned

The database gate was added after nine frames had already been shot. The gate refused them, correctly, and the
first thing that happened next was a re-stamp with the database name read from the API _at re-stamp time_ -
a value that was true when it was read and was not a fact about the capture. In the same run the API had come
up on a different database once already, so the field could have been false.

**Rule.** A field that means "this was true at capture" may only be written at capture. When a gate is added
later, the honest outcomes are: leave the field absent and let the gate refuse the pack until it is re-shot,
or mark it explicitly back-filled (`readAt: "re-stamp"`, `capturedAt: null`). Never let a later reading fill it
silently - a pack that claims provenance it did not have is the exact failure the gate exists to prevent. The
nine frames were left refused, and the `Database:` chunk that had been written into them was removed with
`/tmp/strip-database.mjs` so the files say nothing rather than something untrue.

## 9. A stale `.next` reports type errors about a tree it was not built from

The same working tree was used to build another lane's branch (an audit-screen sha) and then switched
back to this lane's branch. `tsc --noEmit` immediately failed twice, both inside `.next/types/validator.ts`,
both about `src/app/(app)/audit/page.js` - a route that does not exist on this branch. Next writes the
route manifest and the typed-route validator during `next build`, and `tsconfig` includes them, so the
compiler was reading the _other_ branch's generated files and reporting them as this branch's errors.

It reads exactly like a real regression: two errors, a plausible file, a route name that sounds like it
belongs to the product. The tell is only that the named file is not in the tree.

**Rule.** A tree that has been built on another branch is not a clean tree, but only one command is
misled by it. A bare `tsc --noEmit` regenerates nothing and reads whatever the last build left, which is
where the phantom errors come from. `next build` writes the route manifest and the typed-route validator
_before_ it type-checks, so a build cannot report another branch's routes - narrowing the rule to the
command that actually fails, rather than one that pays a minute per run for a failure it cannot have.

So: `rm -rf .next` before a bare `tsc --noEmit` after a branch switch, or give each branch its own
worktree so the generated directory belongs to one branch only. And when a type error names a path you
cannot find, look for the path before you look at the type: a generated artefact describing another tree
is the third variant tonight of the same failure - a stale artefact reporting on a tree it was not built
from, after the `-dirty` build id and the re-stamped database field.
