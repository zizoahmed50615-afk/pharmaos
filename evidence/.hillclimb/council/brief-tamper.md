# The tamper-recovery block: independent judge brief

You are the only judge of the tamper-recovery block of PharmaOS. No other reader will score this
evidence, and there is no panel to agree with or defer to. Your score is one opinion, and it will be
reported as one opinion rather than as a consensus. Judge only what the evidence shows, and judge it
as the person who will read your verdict: someone deciding whether this screen can be shipped.

This is a review, not an implementation task. Do not create, edit, or delete any file. Do not run
builds or tests. Read files only.

## Product

PharmaOS is a pharmacy management system used in Egypt, in Arabic, right to left. This block appears
on the licence screen, which is the only screen a device can reach while its licence is flagged for
tampering. It is met by a branch manager who has just been told the pharmacy's software is stopped,
usually at opening time, and who needs to know what the situation is and what they can do about it.
Clearing the flag is a deliberate, audited act: it needs the manager's own password, a written reason,
and a device clock that has passed the last time the licence recorded.

The complaint that produced this block, in the words of the person reviewing it: it must read as
three kinds of requirement, not as one form with three fields.

## Evidence

- `manifest.json` lists every image with its state, language, theme, window size, and what it shows.
  Read it first.
- Eight frames, `frame-a.png` through `frame-h.png`: two states of the same block, four frames each, at
  1440 and 390 in light and dark. Which frames are which state is deliberately not disclosed, here or
  in the manifest - whether the screen makes its own state clear is one of the criteria, so you should
  be able to tell it from the image. Open every one of the eight before scoring.

The frames are from a production build served to a browser, with a real session and a real licence
state. Nothing is a mockup.

## Rubric

Use whole numbers from 0 to 10 for each criterion and overall. Apply these anchors.

- **10**: you cannot name a concrete defect for this criterion that the evidence shows.
- **8-9**: only minor polish defects.
- **5-7**: noticeable defects a careful person would hit in normal use.
- **2-4**: defects that defeat the criterion's purpose in common cases.
- **0-1**: the criterion fails broadly.

Any score below 10 must be justified by at least one finding.

1. **Three kinds, not three fields.** The block makes it plain that the password and the reason are
   things the person writes in the confirmation, while the clock is a state of the device they cannot
   type. Each of the three is visibly distinguishable in kind, and the person can tell before pressing
   anything whether all three currently hold.
2. **The control tells the truth.** The control that starts the act is present, enabled or disabled
   exactly as the conditions allow, and when it cannot act it says why, in words a manager can act on,
   next to the control rather than in a clause further down.
3. **The alternative does not compete with the cure.** The vendor-file path is legible as an
   alternative and never reads as the main action; a person in a hurry must not be able to mistake it
   for the thing they should do first.
4. **Names and codes are usable.** The device code and the two file names can be read and copied
   without ambiguity: nothing reorders, nothing wraps inside itself, and each has its own control.
5. **It holds at 390.** At the narrow width nothing is clipped, overlapped or half visible, chips stay
   with the words they judge, and the reading order survives the reflow.
6. **Targets.** Every control a person presses meets the 44x44 minimum this product holds itself to,
   at both widths, without the control's type size being shrunk to fit it. Measure the pressed area,
   not the label. This criterion exists because a 36px copy control on the control a manager uses most
   was found by reading the pixels while no criterion asked about it - a rubric that does not ask will
   miss the same class twice.

Then give an **overall** score from 0 to 10 for the block as the person using it would experience it,
and a one-sentence **verdict** in plain words.

## Settled decisions

These are deliberate. Do not deduct for them and do not propose reversing them. If the evidence shows
one implemented incorrectly, that is a defect.

- **Three conditions, of three different kinds, are listed as three.** The password and the reason are
  written in the confirmation dialog; the clock is a state of the device. This is the decision the
  block exists for.
- **Clearing needs a session, a password and a written reason**, and the act is recorded under the
  manager's name in an audit log. It is not a single acknowledgement.
- **The device code is shown and copyable**, because the vendor needs it to issue a licence file.
- **The two file names are constants shown on their own lines**, each with a copy control, rather than
  sitting inside a sentence: a name inside an Arabic sentence reorders and wraps.
- **The alternative path exists** - upload a newer licence file, or run the activation tool - and it is
  secondary to the cure.
- **The block is on the licence screen, not in the settings page.** The shell gates every route while
  the flag is up, so the settings card could never have rendered it.

Anything not listed is open, including whether an element should exist at all.

## Output

End your reply with exactly one fenced `json` block and nothing after it:

```json
{
  "verdict": "one sentence: what you think of this block",
  "scores": { "kinds": 0, "truth": 0, "alternative": 0, "names": 0, "narrow": 0, "targets": 0, "overall": 0 },
  "findings": [
    {
      "criterion": "one of the criterion keys",
      "severity": "high | medium | low",
      "evidence": "file path(s) and where in the image",
      "defect": "what is wrong, concretely",
      "fix": "a concrete design change that would remove it"
    }
  ]
}
```
