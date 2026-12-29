# Home screen - round notes

## Round 2 (19 Dec, 12:20)

Thirteen frames from commit `d688086`, tree `749b364`, build `1OlEMSkx_YgV46h84cb66`, painted in
the system Arabic stack. Round 1's set is superseded: it was shot with the bundled Cairo Variable,
whose cmap drops an initial beh's tooth at UI sizes and draws an isolated waw as a bowl with a
descender. Round 1 was not wrong about layout or counters; it was wrong about the typeface, and a
frame that does not say what it was painted with cannot be compared to the next one.

## Two failures worth carrying to the next lane

**A manifest regenerated into the repo is not a manifest delivered.** The round-2 manifest was
generated from the probe files and committed to `.hillclimb/home/manifest.json`, but the copy at
`/downloads/home-manifest.json` was left at the 11:49 version, so the frames went out with a record
one build behind them. Nothing in the pack looked incomplete: thirteen frames, a manifest, a
plausible build id. The same shape as a shim answering from a generic handler - the artefact looks
finished and describes something else. Whatever consumes the pack should hash the manifest against
a published value before it believes a word of it.

**A rig that captures regardless is a rig that produces a home-shaped filename over a login
screen.** The first version polled ten seconds for the home marker and then captured whether or not
it appeared. The access token expires in about twenty minutes, so a long shoot crosses that line
silently. The guard in `capture/shoot.mjs` refuses to write a frame whose path is not the page it
asked for, and it has now been made to fail in both directions: asked for `/inventory` with valid
cookies it throws and writes nothing; asked for `/` with no cookies it lands on `/login` and throws
and writes nothing; asked for `/` with valid cookies it writes the frame. Zero PNGs in the two
failure cases, one in the pass case.

**The rig was order-dependent, and the delivered set escaped it by luck of ordering.** Preferences
injected with `addScriptToEvaluateOnNewDocument` stay live for the rest of the browser session, and
`localStorage` survives navigation, so one spec storing the counters off rendered every later spec
with them hidden - frames that still carried their own names. It showed up when a control frame
shot after the round-2 run came out at 90,734 bytes, the counts-off size, instead of 91,902. The
rig now clears the key at document start and removes the previous spec's injected script, and a
batch that shoots `off` first and `on` second now produces an off frame with no badges and an on
frame reading 9/6/12 at the same byte size as the round-2 on frame. **Round 2's own frames are
unaffected: every counts-on frame in its probe records reads 9, 6, 12, which is what an
uncontaminated frame reads.**

## Where the screen stands

Four fixes from round 1 are in code with tests: the counters switch, an expired badge that can now
be non-zero (the boot sweep flips past-date active lots to `expired`, so a counter reading only
`active` reports 0), tile rows that grow with a wrapped label instead of clipping it, and an alert
subject that wraps to two lines.

Not yet photographed: hover, pressed, focus rings and the switch's keyboard path; loading and the
two error states; long-label truncation past what four widths show; and the opening float as an
amount, because no cash shift was open, so the hero renders its sentence. That last one is the
first thing to shoot next - a home that shows the money as a sentence has not photographed the
money.
