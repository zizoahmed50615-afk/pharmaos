# A colour is a token, never a value

Written 2026-12-18, after the design lane spent a week removing literals it had already paid for.

## The incident

413 fixed palette utilities made three screens unreadable in the dark theme. The same defect has
arrived three more ways since: a `#f8fafc` band that is a visible step off a white page and nothing
at all on a dark one; the lockup's wordmark drawn in `#0F172A`, black on a dark sidebar; a popover
surface that sat at `#ffffff` on `#ffffff` in one theme and carried its separation on a 1.11:1 ring.
None of these looked wrong in the file. Each one was correct in exactly one theme, and the person
who found it was a pharmacist opening the app at night.

A literal is the same value in both themes by construction. That is the whole defect: the theme
cannot reach it, so nothing can be fixed by changing the theme.

## The rule

Every colour in shipped source is a token. Four files define tokens, and they are the only files
where a literal belongs:

- **`apps/web/src/app/globals.css`** - the app's palette, in `:root` and its `[data-theme='dark']`
  block, plus the `@media print` override that keeps a receipt readable on paper.
- **`apps/desktop/resources/splash.html`**, **`setup.html`**, **`recovery.html`** - the three
  Electron pages that render before the app exists, or when it will not start. Each carries its own
  token block with a `prefers-color-scheme: dark` value for every colour, and reads `var(--token)`
  everywhere below it.

Everywhere else reads `var(--token)`, or a utility the token scale builds. When a screen needs a
colour that has no token, the token is missing and adding it is the work. A colour chosen at the
call site is a second palette, and the second palette is always the one that does not get a dark
value.

## What counts as a literal

Five spellings, one defect:

- **hex** - `#abc`, `#abcd`, `#aabbcc`, `#aabbccdd`
- **functions** - `rgb(…)`, `rgba(…)`, `hsl(…)`, `hsla(…)`, in either syntax
- **named keywords used as a value** - `white`, `black`, `silver` in a CSS declaration, a style
  object, a `fill` / `stroke` / `color` attribute, or a Tailwind arbitrary value
- **palette utilities** - `bg-white`, `text-black`, `bg-slate-500`: a fixed palette value wearing a
  utility's name
- **arbitrary values** - `bg-[#fff]`, `text-[rgb(0,0,0)]`, `border-[1px_solid_red]`

`bg-white` and `bg-[#fff]` are in the list on purpose. They are the two spellings of "I picked this
colour here", and a rule that caught only the second one would be satisfied by rewriting the first.

## What does not count, and why each one was decided

- **A hex in a comment.** A note about a colour is not a colour. This file and the rest of the
  design lane explain themselves with the old values in prose ("was `#0f172a`"), and a guard that
  reads those is a guard people switch off.
- **`currentColor` and `transparent`.** The two keywords that already follow the theme.
- **A reference.** `url(#gradient)`, `href="#main"`, `&#8217;`: an id, not a colour.
- **A three-digit hex in prose.** In a sentence `#108` is an issue number. The short form counts only
  where it sits in a colour slot: the whole of a quoted value, inside a CSS-in-JS string, or after
  `:` or `=`.
- **The four theme files' own declarations.** `--page-bg: #ffffff;` is the one place a literal
  belongs. A hex anywhere else in those files is a violation like any other.
- **Brand artwork.** `brand/*.svg` and `apps/web/public/brand/*.svg`: the logo's colours are the
  brand mark, not theme values, and the files leave the app as files. Where the app draws the lockup
  itself it uses `currentColor` (`apps/web/src/components/brand.tsx`), which is the version that has
  to follow the theme. The exemption is a pattern, not a growing list, and a pattern that stops
  matching anything fails the run - an exemption cannot outlive the fact that justified it.
- **Tests, the render harness, scripts and docs.** They do not render a screen. They are counted in
  the inventory and never fail the run, because a number that includes them is a number that has to
  be explained every time it is read.

## The three pages that load before the app

`apps/desktop/resources/splash.html`, `setup.html` and `recovery.html` are separate documents. The
splash and the setup wizard are on screen before the Next app has started; the recovery page is what
a person gets when it will not start at all. None of them can read `globals.css`, so there is no
token to reach for - and the answer is not to leave them white, because a white flash on a dark
machine is the first thing a pharmacist sees and it reads as a fault.

So each page carries its own token block, at the top of its `<style>`, with a dark value for every
colour. The values are the app's own where they overlap: page `#0b1220`, panel `#111827`, text
`#e5e7eb`, muted `#b6c2d1`, border `#334155`. Below that block the page reads `var(--token)` and
nowhere else, which means the same rule applies to it as to the app, at a smaller scale.

Two details that are easy to get wrong in a static page:

- **A native field keeps the platform's white box** unless it is told otherwise, so the `input`
  rules set `background: var(--panel)` and `color: var(--text)`. A white field on a dark card is
  the one part of the form that still looks like the light theme.
- **Print is its own theme.** `setup.html` re-declares the tokens to their light values inside
  `@media print`, because a form printed from a dark screen still goes on white paper.

## Mobile is deferred by decision, not by neglect

`apps/mobile` carries 24 literals and they are staying there for now. The plan is single-pharmacy
desktop first and mobile is explicitly later, so the 24 sit in the ratchet as tracked, deferred
work: nobody should spend an evening on them, and no one should be surprised by them either. When
mobile becomes real, the fix is a theme module - React Native has no CSS variables, so the colours
belong in one module the screens import, which is where a dark palette would live too.

The 24 are 16 distinct values, and a theme module fixes the literals without touching the copying,
so the duplicates are part of that work rather than a follow-up: `#d1d5db` appears in three files
and `#d0d5dd` in a fourth, one character apart; `#fff`, `#b00020`, `#92400e` and `#111827` each
appear twice; and `#2563eb` and `#1d4ed8` are the app's `--primary-500` and `--primary-600`, which
is the pair the web palette already named.

## The guard

```
node tools/design-rules/check-hardcoded-colour.mjs               # the rule: fails on any literal
node tools/design-rules/check-hardcoded-colour.mjs --inventory    # the survey, grouped by area
node tools/design-rules/check-hardcoded-colour.mjs --self-test    # prove the detector
npm run check:colour                                              # what the release gate runs
```

`npm run check:colour` is the ratcheted form, `--ratchet tools/design-rules/hardcoded-colour.ratchet.json`,
and it is in the runner (`apps/web/scripts/gate.mjs`). It fails on an addition, not on a total: a
file that gains a literal fails even when another file loses one, and the message names the file,
how many it gained, its new count against its ratchet, every literal in that file with its line, and
the new total against the ceiling. The ratchet may only fall, and it is regenerated with
`--write-ratchet` in the commit that removes a literal. When it reaches zero, delete the file and
drop the flag from the script.

The check that used to live in `check-design-system.mjs` as a ceiling of 94 is gone; this guard is
that rule, and the 94 is history rather than a second number to reconcile.

## Why the false positives are the design problem

A colour guard is one regex away from reporting every commit sha, ULID, phone number, fixture id and
`url(#id)` in the tree, and a guard that cries wolf on a sha is a guard somebody turns off in a week.
So the detector strips comments while respecting strings and regex literals, reads a hex only at a
colour boundary (3, 4, 6 or 8 digits and nothing longer), accepts an `rgb()` only when its arguments
are numbers rather than computed values, and reads a colour keyword only where a value is expected.
`--self-test` holds the cases in both directions, and the tree itself is the proof: the app's own
source carries twelve hexes, every one of them inside a comment, and the guard reports none of them.
