# Hillclimb config: the settings screen and its tamper-recovery block

Two climbs, not one. The screen and the block have different criteria and different evidence, and a
score for one is not a score for the other.

## Council

**No council is available on this machine.** `node scripts/council.mjs judges` answers: "delegate-skills
is not installed, so this machine has no judges to call." There are no external model CLIs here, so
there is no panel of three and no strict-majority rule to apply.

What runs instead, and every report says it in these words: **one independent agent scoring against
this skill's rubric.** Not a council, not three models agreeing, and this lane never scores its own
work. The structural parts of the climb that survive one judge are kept: criteria written before
evidence, a double baseline, identical evidence with a neutral manifest, a comparison, and
keep-or-revert decided on evidence.

## Coverage

- Product: PharmaOS, a pharmacy management system. Arabic, right-to-left, MSA on back-office
  surfaces. Windows desktop and a 390-wide tablet.
- Climb A - the settings screen (`apps/web/src/app/(app)/settings`): themes light and dark,
  viewports 1440x1000 and 390x844, states resting / cleared-fields / read-only / loading / error.
  **Blocked**: its evidence is stale by sixteen commits, and the union tip that would refresh it is
  still being folded. Not started.
- Climb B - the tamper-recovery block (the licence screen's recovery panel): themes light and dark,
  viewports 1440x1000 and 390x844, state "licence flagged, clock condition met, signed-in manager".
  Evidence: `.hillclimb/evidence/tamper-0/`, from the production build `F_YPKj_9EbB0iRuuaWMqu` on
  commit `18c4c3e0`, four frames, blind names.


## Climb A criteria, written before its evidence exists

The settings screen has not been captured for this climb yet - it waits on the merged tip. Its
criteria are written now, for the reason round 1 of climb B made plain: a rubric that does not ask
about a class of defect will miss it, and a screen-level climb that cannot catch a screen-level
violation is not self-sufficient.

1. **The task first.** A manager opening settings meets the thing they came for - the branch's own
   settings - in the first viewport, ahead of diagnostics, security and system panels.
2. **One save, one truth.** The form says what a save will change, sends only what changed, and the
   state it shows after saving is the state the server has. A save that quietly rewrites untouched
   fields is a defect even when nothing visibly breaks.
3. **The licence card is honest.** It states the licence's state and the next action in one place,
   never offers an act the route refuses, and never prints the same reason twice.
4. **Fields say what they are.** Labels, hints, errors, and the read-only states (grace, read_only,
   expired) are distinguishable from editable fields at a glance, in both themes.
5. **Targets.** Every control a person presses meets 44x44 at both widths, without type being shrunk
   to fit. Measure the pressed area, not the label.
6. **Values render as the product's own.** Numbers, dates and copyable names use the product's
   formats and direction - no ISO instants, no inside-out file names, no LTR digits in an Arabic
   sentence - and long Arabic values wrap without clipping or overflowing.

Criterion 6 is the one climb B's first rubric lacked, in the form the settings screen needs it.

## Rules held from the skill

- Criteria are written before evidence and frozen for the climb.
- Double baseline (0 and 0b) on identical evidence; noise is the largest absolute score movement,
  minimum 1.
- Judges are blind to other votes, to this lane's reasoning, and to which capture is newer.
- Keep only on a strict majority with no drop beyond noise; a tie fails. With one judge, the
  skill's majority rule cannot be applied as written - so a candidate is kept only when the judge's
  overall score rises and no criterion drops beyond noise, and the report says the majority test was
  not available.
- Two consecutive rounds with nothing kept pauses the climb and asks, even under standing
  instructions to continue.

## Delivery rule

Anything offered as the state of the screen for delivery is a production build, full screen,
uncropped. Harness and dev-server frames are round evidence and are labelled as such.
