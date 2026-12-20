# Shelf import design review: independent judge brief

You are the ONLY reader of this evidence. No other reader will score it, no council exists in
this environment, and your score is one opinion - it will be reported as one opinion, not as
three models agreeing. Judge only what the evidence shows.

This is a review, not an implementation task. Do not create, edit or delete files. Read only.

## Product

PharmaOS is a pharmacy point-of-sale and inventory system for Egyptian pharmacies, Arabic and
RTL first. This screen assigns shelf locations to thousands of medicines in bulk from the
"physical stocktake sheet" an owner keeps in Excel, because placing them one at a time is a
switchover nobody finishes. The person using it is the pharmacy owner or manager, mid-move,
with a spreadsheet of barcodes and shelves.

## Evidence

- `manifest.json` lists every image with its state, language, theme, window size and what it
  shows. Read it first.
- `shots/v0/` holds the whole baseline, four frames, and `manifest.json` lists exactly these four:
  `preview-1440.png`, `executed-1440.png`, `preview-390.png`, `executed-390.png`. A 101-row sheet
  (1 resolvable, 100 refused) is loaded in all of them.
- Open every image. The two states are different screens for a reason: one writes nothing.

## Rubric

Whole numbers 0-10 per criterion and overall. 10 = you cannot name a concrete defect the
evidence shows; 8-9 minor polish; 5-7 noticeable defects a careful person hits in normal use;
2-4 the criterion's purpose is defeated in common cases; 0-1 it fails broadly. Any score below
10 needs at least one finding.

1. **nothing_written** - A person can tell, from the preview state alone and without prior
   knowledge, that no stock has been changed yet. Success: the state says so in words near the
   numbers, and no element of it reads as a completed write.
2. **recover_refused** - The refused rows can be taken away and worked on. Success: the count
   is stated, a route to the whole set as a file is visible in the same block, and the person
   can tell that the file contains all of them and not only what is on screen.
3. **numbers_are_fact** - The numbers after a write are the ones the write produced, and any
   difference from the preview is stated. Success: a person can point at a number and say
   whether it is a promise or a result.
4. **file_order** - Rows read in the order the person will fix them, in both states. Success:
   row numbers ascend numerically (3, 4, 5 ... 10, 11 ... 100), never as text (10, 100, 101,
   11), and the same order holds in the preview and after the write.
5. **scale** - At a hundred refusals the screen stays legible and honest. Success: the list is
   capped, the relationship between shown and total is stated, and nothing suggests the screen
   is showing everything.

Then an **overall** score 0-10 as the person would experience it, and a one-sentence verdict.

## Observed, and deliberately not scored by the author

- At 390 the dialog is taller than the phone screen, so the footer - «إلغاء / معاينة / تنفيذ
  الاستيراد» - sits below the fold in both states. Judge whether that defeats a criterion; it was
  left in the baseline on purpose rather than fixed before scoring.

## Settled decisions

Deliberate. Do not deduct, do not propose reversing. If one is implemented incorrectly, that is
a defect.

- The preview and the execute are separate presses, and the writing button appears only after a
  preview of the same file. A preview that looks like an import is how somebody confirms a
  stocktake they never read.
- After a write, closing is the primary action and the write button is gone.
- The download of refused rows stays beside the refused count, not in the footer.
- Shelves are shown as the server returns them ("A-3" in the sheet arrives as "A3").
- Matching is barcode-exact, else exact name, else the row is refused. Never a guess.

## Output

End with exactly one fenced json block and nothing after it:

```json
{
  "verdict": "one sentence",
  "scores": {
    "nothing_written": 0,
    "recover_refused": 0,
    "numbers_are_fact": 0,
    "file_order": 0,
    "scale": 0,
    "overall": 0
  },
  "findings": [
    {
      "criterion": "file_order",
      "severity": "high | medium | low",
      "evidence": "file path and where in the image",
      "defect": "what is wrong, concretely",
      "fix": "a concrete change that removes it"
    }
  ],
  "strengths": ["up to three things that work and must be kept"]
}
```
