# Inventory screen design review: independent judge brief

You are one judge on a design review. Score the inventory screen of PharmaOS from the evidence in this directory. Other judges score the same evidence independently; you will never see their scores and they will never see yours. Judge only what the evidence shows.

This is a review, not an implementation task. Do not create, edit or delete any file. Do not run builds or tests. Read files only.

## Product

PharmaOS is a pharmacy management system for Egyptian community pharmacies. The interface is Arabic and right-to-left by design. The inventory screen (المخزون) is where the pharmacist checks what the branch has on hand, which batches are usable, what needs reordering, and where each drug sits on the shelf. The person using it is standing at a counter or walking a shelf with a phone, not sitting at a desk.

The owner's instruction, in his words: «اشتغل بكل طاقتك ووكلائك ليكون system design أفضل ما يكون» and «كمل نظام التصميم بالكامل ولا تتوقف». No complaint specific to this screen has been given; the standing standard is that every round closes with each problem either fixed or deferred with a written reason.

## Evidence

- `manifest.json` lists every image with its label, state, language, theme, window size and what it shows. Read it first.
- Open every image. Every frame is the same commit, same build, same seeded branch, in Arabic, RTL.

## Rubric

Use whole numbers 0 to 10 for each criterion and overall.

- **10**: you cannot name a concrete defect for this criterion that the evidence shows.
- **8–9**: only minor polish defects.
- **5–7**: noticeable defects a careful person would hit in normal use.
- **2–4**: defects that defeat the criterion's purpose in common cases.
- **0–1**: the criterion fails broadly.

Any score below 10 must be justified by at least one finding.

1. **numbers** - Truthfulness of figures. Every number can be reconciled: a total with what it sums, a threshold with the field it names, a quantity with its unit. Success: a careful reader can check any figure against another figure on the same screen and find no contradiction, and no figure carries more precision than the thing it measures.
2. **states** - Every row and batch says what state it is in, and the state agrees with the numbers beside it. Success: depleted, low, expired, quarantined and active are distinguishable at a glance and never contradict the quantity shown.
3. **absence** - Emptiness and unset data are stated once, in words, with the act that resolves them where a person can reach it. Success: no control is drawn that can only find nothing, and no blank cell stands where a fact is missing.
4. **fit390** - The narrow layout holds. Success: no value breaks inside itself, no label wraps into its control, nothing is clipped or hidden behind another surface, and the actions for a row are reachable.
5. **themes** - Legibility in both light and dark. Success: text, borders, badges and surfaces stay distinguishable in both, with no surface losing its edge and no state losing its colour meaning.

Then give an **overall** score from 0 to 10 for the screen as the whole, as the person using it would experience it, and a one-sentence **verdict** in plain words.

## Settled decisions

These are deliberate. Do not deduct for them and do not propose reversing them. If the evidence shows one implemented incorrectly, that is a defect.

- Arabic RTL primary. Numbers inside Arabic text run left-to-right on purpose.
- The screen is three tabs: on hand, expiry, batches. A tab strip rather than three pages.
- Two stock fields exist and mean different things: the reorder point is when you order, the minimum level is the floor you never go below. The threshold the screen shows is the reorder point when set, else the minimum level, and the row names which one produced it.
- The low-stock filter is drawn only when at least one row has a threshold; on a branch where nothing has one it would match nothing.
- The batch drawer drops the cost columns on a phone: the person opening it there is asking which batch, until when, how many, and is it usable.
- «نفدت» (depleted) is a separate state from «مخزون منخفض» (low): zero is not low.
- Seeded fixture data is deliberate: two rows read low and one batch is expired so the states are visible.

## Output

End your reply with exactly one fenced `json` block and nothing after it:

```json
{
  "verdict": "one sentence: what you think of this screen",
  "scores": { "numbers": 0, "states": 0, "absence": 0, "fit390": 0, "themes": 0, "overall": 0 },
  "findings": [
    {
      "criterion": "numbers",
      "severity": "high | medium | low",
      "evidence": "file path(s) and where in the image",
      "defect": "what is wrong, concretely",
      "fix": "a concrete design change that would remove it"
    }
  ],
  "strengths": ["up to three things that already work well and must be kept"]
}
```

Use these keys for the criteria, spelled exactly: numbers, states, absence, fit390, themes. Findings describe what the evidence shows, not guesses about code. One defect per finding.
