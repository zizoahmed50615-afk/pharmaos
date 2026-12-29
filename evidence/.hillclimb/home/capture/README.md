# Home capture rig

The rig that produced the round-2 frames, committed so the set can be re-shot by anyone and
compared frame for frame. Scratch copies live in `/tmp`; this is the record.

## Run

    node .hillclimb/home/capture/shoot.mjs \
      .hillclimb/home/capture/spec-round2.json /tmp/shots/round2 /tmp/shots-cookies.json

It needs the stack up: PostgreSQL, the API on :8000, the web app on :3100, and headless Chrome
with the debugging port on :9222 (`--force-device-scale-factor=1`).

**Start the web app with `serve.mjs`, never with `npx next start`** (r19b). On one run `npx`
pulled next@16.5.3 although `apps/web/node_modules` held 16.4.5 and its `.bin/next` was present and
executable; the server died on a missing react module. The frames were safe only because the
failure was noticed and the server restarted - a lane that can change the framework version by
starting a server can photograph a build nobody chose and still write a commit and a build id.

    node .hillclimb/home/capture/serve.mjs 3100

It reads the `next` pin in `apps/web/package.json` and the version in `apps/web/node_modules/next`,
refuses to serve unless they are the same string, refuses without a `.next/BUILD_ID` (so a frame
always names a build), and runs the local binary through this same node - no npx, no PATH lookup,
no resolution at start time. It prints the version and build it is serving. It drives Chrome over CDP
directly, grows the viewport until the page's inner scroller shows everything, then captures at
scale 1. Output is one PNG per spec plus `probe.json` (the DOM read for every frame) and
`events.txt`.

`/tmp/shots-cookies.json` is a session cookie jar and is deliberately not in the tree. Refresh it
before a run, and note the access token expires in about twenty minutes.

## The guard

Before writing a PNG the rig reads `location.pathname` and looks for `[data-home-pharmacy]`, and
throws if the path is not `/` or the marker is absent. Without it an expired session renders
`/login` and the rig still writes a home-shaped filename over a login screen - a frame that
certifies nothing and looks exactly like one that does.

## The spec

`spec-round2.json` is the thirteen states: five widths (1440, 1024, 768, 390, 320) in light and
dark with the counters on, and three with the preference stored off. `storage` is injected before
navigation, which is the only way the off state is honest - setting it after load leaves the
counts rendered.

## What a frame must be checked for

The filename is not evidence. Each record in `probe.json` carries the badges the DOM actually
read, the clipped strings, the tile heights and the page height; the manifest is generated from
those records, never typed.

## Why the guard lives in the rig and not in the habit

An instrument outside the rig is an instrument with no guard, and every number it produces is a number
nobody can check.

On 19 Dec a throwaway script measured two control boxes at 390 and 320 without the guard. The session
had expired, the page had landed on `/login`, and every selector came back `null` - which the script
reported as measurements. Nothing in its output said "this is a login screen". The rig refuses that
frame; the scratch script did not, and the only reason the numbers were not believed is that a `null`
looks wrong where a plausible `44x44` would not.

The same shape, earlier the same night: a patch that was supposed to wire failure injection anchored on
a block that had already been rewritten, `str.replace` did nothing, and three frames came back showing a
healthy page. They were withheld because the event log carried no 4xx - not because the rig said so.
Both are the same defect: an instrument that cannot report its own failure.

## Reaching a failure state: interception, not a proxy

The rig produces failure frames with CDP request interception (`Fetch.enable` + a 500 for a matching URL),
which acts inside the browser. That matters because of a deployment fact: `next.config.ts` compiles
`PHARMAOS_API_INTERNAL_URL` into `.next/routes-manifest.json` **at build time**, so pointing the *server* at a
fault proxy does nothing - the rewrite was baked when the build ran. A page that keeps talking to a healthy
API looks exactly like "the error state does not render".

So: interception for a failure frame, and if a proxy is ever needed instead, **rebuild** with the variable
set and check `routes-manifest.json` before concluding anything about the client.

## The font chunk is unmeasured until it is measured (19 Dec 2026)

`label.mjs` writes `Font=` into every frame. The first wiring of it passed
`Font=IBM-Plex-Sans-Arabic` — **from a literal in the generator, not from the page.** The app
declares no such face: `apps/web/src/app/globals.css:167` sets
`--font-arabic: 'Segoe UI', Tahoma, 'Noto Naskh Arabic', Arial, sans-serif`, and no font package
is in `apps/web/package.json`.

That is the same defect as a manifest naming a commit its frames do not come from, and it is
worse in one way: a font chunk is the field a reader trusts most, because it looks like the
answer to "which Arabic face does this product ship". The generator now writes
`Font=unmeasured`, and it stays that way until the rig evaluates
`getComputedStyle(document.body).fontFamily` on the rendered page and passes the result in.
Do not hardcode it again.
