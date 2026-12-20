# Home screen design review: independent judge brief

You are the ONLY reader of this evidence. No council exists in this environment and your score is one
opinion, reported as one opinion. Judge only what the evidence shows.

This is a review, not an implementation task. Do not create, edit or delete files. Read only.

## Product

PharmaOS is a pharmacy point-of-sale and inventory system for Egyptian pharmacies, Arabic and RTL
first. This screen is the home page a pharmacist lands on when the app opens: a dashboard of six
blocks of buttons that go to the day's work, with a count on the three buttons whose number the API
can answer.

## The six criteria, re-anchored for a dashboard

The programme scores every screen against the same six criteria so that a 9 on one screen means
what a 9 means on another. Home is not a till, so three are kept as written, two are re-anchored,
and one is narrowed. Nothing is dropped silently.

1. **speed_of_the_sale -> speed_to_the_section (RE-ANCHORED).** From the home page, a pharmacist
   reaches the thing they came to do without hunting: the blocks and their buttons are where the
   eye lands, the primary action of each block is distinguishable from its siblings, and the
   destination is named in words a pharmacist uses. Name any element on this page that does not
   help someone get to work, even if it works and is well made.
2. **numbers_are_fact (KEPT).** Every number on the page is one the system can actually answer.
   Grouping and a consistent relationship between a number and the thing it counts; no figure
   without its unit where a unit applies; no two places disagreeing about the same sum. A count
   that cannot be trusted must be absent rather than invented, and a zero is a real answer.
3. **recovery (RE-ANCHORED).** When something on this page cannot be read - the branch list, the
   alert summary, a count - the page says so or degrades in a way that does not leave the reader
   believing something false. A number that silently disappears and a page that silently empties
   are both failures of this criterion.
4. **small_screen (KEPT).** At 390 and 320 the page still shows what a pharmacist needs: every
   block and button legible, nothing clipped, nothing painted outside its own box, no label cut to
   a fragment that cannot be read.
5. **targets (KEPT).** The controls a person presses in a hurry are large enough to hit and their
   state - enabled, disabled, on, off - is legible at a glance.
6. **keyboard_first (NARROWED).** A pharmacist can reach any section from this page without a
   mouse, and the search field is the keyboard's entry point. This is not the till: a scanner is
   irrelevant here. Name any destination that requires a mouse.

HOVER, PRESSED, FOCUS RINGS AND ANY INTERACTION NOT IN A FRAME ARE NOT MEASURED. Where a criterion
depends on them, answer NOT MEASURED and do not award or deduct. The manifest's `measured` block
carries DOM reads taken on the same build and data as the frames; treat those as evidence.

## Rubric

Whole numbers 0-10 per criterion and overall.
- **10**: you cannot name a concrete defect for this criterion that the evidence shows.
- **8-9**: only minor polish defects.
- **5-7**: noticeable defects a careful person would hit in normal use.
- **2-4**: defects that defeat the criterion's purpose in common cases.
- **0-1**: the criterion fails broadly.

Any score below 10 must be justified by at least one finding. Then give an **overall** score and a
one-sentence verdict in plain words.

## Settled decisions

These are deliberate. Do not deduct for them and do not propose reversing them. If the evidence
shows one implemented incorrectly, that is a defect.

- Arabic and RTL first; Latin text (numbers, Ctrl K) keeps its own direction inside it.
- The home page is the section dashboard the owner drew on 16 Dec: six blocks of grouped buttons,
  in his order - المبيعات، المشتريات، الحسابات، المخازن، العملاء والموردون، السجلات - arranged as
  three rows of two, المبيعات above المشتريات and so on.
- A button opens a screen only where that screen exists. Buttons whose destination does not exist
  yet were removed on 18 Dec rather than drawn disabled; the blocks keep the buttons that do exist.
  An absent button is honest, and it is not this screen's defect.
- Counters are ON by default and a switch hides them (owner's decision, 14 Dec). The switch is the
  control above the blocks; it is not a settings page and it is not expected inside a block.
- A count above 99 reads 99+. Zero is shown, not hidden: a blank where the count is zero cannot be
  told apart from a page that failed to load.
- Blocks are as tall as their contents, so a block with one button is short and the rows are
  uneven. That is deliberate; do not deduct for the empty space inside a block.
- The alert strip at the top is the live critical/danger alert band, not a decorative header.

Anything not listed is open, including whether an element should exist at all.

## Output

End your reply with exactly one fenced `json` block and nothing after it:

```json
{
  "verdict": "one sentence: what you think of this screen",
  "scores": { "speed_to_the_section": 0, "numbers_are_fact": 0, "recovery": 0, "small_screen": 0, "targets": 0, "keyboard_first": 0, "overall": 0 },
  "findings": [
    { "criterion": "one of the criterion keys", "severity": "high | medium | low", "evidence": "file path(s) and where in the image", "defect": "what is wrong, concretely", "fix": "a concrete design change that would remove it" }
  ],
  "strengths": ["up to three things that already work well and must be kept"]
}
```
