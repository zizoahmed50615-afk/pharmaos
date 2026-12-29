# Home screen design review: independent judge brief

You are one judge on a design council. Score the home screen of PharmaOS from the evidence in this directory. Other judges score the same evidence independently; you will never see their scores and they will never see yours. Judge only what the evidence shows.

This is a review, not an implementation task. Do not create, edit, or delete any file. Do not run builds or tests. Read files only.

## Product

PharmaOS is a pharmacy management system for Egyptian pharmacies, in Arabic, used by the pharmacist and the staff behind the counter. It runs the point of sale, the stock, the purchasing, the tills and the reports, branch by branch, on the pharmacy's own machine.

The home screen is the dashboard the pharmacist opens at the start of a shift and returns to between customers. They come to it to find out the state of the pharmacy right now - what is short, what has expired, what is about to, what is owed - and to get into the section that answers the question they actually have.

The owner's own words about what this screen is for are recorded as decisions rather than as a complaint, and they are in Settled decisions below.

## Evidence

- `manifest.json` lists every image with its state, language, theme, window size, and what it shows. Read it first.
- `frames/` holds twenty-four screenshots: five widths (1440, 1024, 768, 390, 320) in light and dark with the counts shown (ten), three with the counts hidden by preference, six failure states - counters unable to be read at 1440 in light and dark and at 390 in light, alerts unable to be read at 1440 in light and dark, unread notifications unable to be read at 1440 - the phone drawer open over the dashboard with a sale in progress at 390 and 320, and **three frames of a second branch that holds no stock at all, where the three counted buttons read «0» at 1440 light, 390 light and 1440 dark** (the counters are reading real data from a branch created through the app's own API, not a stubbed query). Open every image.

**States not photographed, so not judged:** a hover, pressed or focus state (the frames are resting states); a counter whose read has not answered yet; the keyboard path through the screen, which is measured by operating the built app rather than from a still image and is not part of this score. **Nothing on this screen dismisses an alert: the strip is one route to the alerts screen, where each alert carries its own actions.**

## Rubric

Use whole numbers from 0 to 10 for each criterion and overall. Apply these anchors.

- **10**: you cannot name a concrete defect for this criterion that the evidence shows.
- **8-9**: only minor polish defects.
- **5-7**: noticeable defects a careful person would hit in normal use.
- **2-4**: defects that defeat the criterion's purpose in common cases.
- **0-1**: the criterion fails broadly.

Any score below 10 must be justified by at least one finding.

1. **speed_to_the_section.** The screen's job is to get a pharmacist from "what is the state of my pharmacy" to the section that answers it in as few decisions as possible. Look at whether the routes to the work are visible and named, whether the most urgent thing on the page is the most prominent, and whether anything on the page competes with getting there. Every element must earn its place: name any element that does not help the person get to their answer, even if it works and is well made.

2. **numbers_are_fact.** Every number on the page is one the reader can act on, and the page never lets an unread number pass as a fact. Look at the counted buttons: a real count, a zero, a read that has not answered, and a read that failed must be four distinguishable things, and the reader must be able to tell from the screen alone which one they are looking at. A number that is stale, invented, or silently missing is a defect.

3. **recovery.** When a read fails, the screen says what it does not know and offers the way back. Look at what happens to a surface whose data could not be loaded: whether it disappears, whether it lies, or whether it says so. A page that looks calm because a read failed is the defect this criterion exists for. Also judge the dead ends: a control that leads nowhere, or a state with no way out, counts here.

4. **small_screen.** At phone widths the screen carries the same facts as at 1440, not fewer. Look at whether any fact is dropped rather than rearranged, whether a label is orphaned from the unit it belongs to, whether anything is clipped or cut mid-word, and whether the order of what a person sees still puts the urgent thing first.

5. **targets.** The size and legibility of the thing you press. Look at whether every control clears a 44px touch target on the phone frames, whether a label sits close enough to its control to belong to it rather than to its neighbour, and whether a control that looks pressable does something. A control drawn as an action that is only a label, or a label drawn as a button, is a defect here.

Then give an **overall** score from 0 to 10 for the screen as a whole, as the person using it would experience it, and a one-sentence **verdict** in plain words.

## Settled decisions

These are deliberate. Do not deduct for them and do not propose reversing them. If the evidence shows one implemented incorrectly, that is a defect.

- **The counters are on, always. There is no switch.** He removed it on 19 December in his own words: «الزر اللي تحت شريط البحث الشامل لا أريده (ليس له داعي). اجعلها كما كانت (اسم المستخدم (بشكل ظاهر) والرصيد الافتتاحي للوردية (والسعر ظاهر))». The row under the search carries the signed-in name and the shift's opening float with its amount, which is his decision of 17 December restored. A frame cannot show the hidden-counts state because the control that produced it no longer exists.
- **Each counter is one indexed query.** Anything above 99 reads `99+`. A real zero is shown as zero.
- **A counter whose read failed shows a mark meaning "unknown" with words and a retry, never a blank and never a zero.** The same rule as a real zero being shown: the reader must be able to tell "there are none" from "nobody read this".
- **The urgent-alert strip shows live critical and danger alerts for the selected branch only**, and stays off the screen when there are none.
- **The recovery-key notice occupies a full row on every frame.** It is a security notice about a key that has never been saved off this device.
- **The notice's «إخفاء 7 أيام» hides it for a week and it returns while the key is still unexported.** A notice that never returns is a notice deleted with extra steps.
- **The strip routes to the alerts screen. Nothing on this screen clears an alert.** Every alert carries its own actions on the alerts screen, which is where the strip goes. The notice's «إخفاء 7 أيام» hides a notice for a week and is the only thing on this screen that hides anything; it is time-boxed, not a per-device preference, and it is not an alert action.
- **«طلب جديد» opens on the Enter key**, the same key the point-of-sale screen already uses, and the tile prints it.
- **A label that cannot be pressed must not be drawn like one, and a count that measures something else must say what it measures.**
  This rule came from what judges got wrong rather than from what they measured: the severity tag was read as a dismiss
  control by three independent judges, the notification badge as a stale alerts count by two, and a repeated drawer entry
  as an error by one. A judge has no habit to fall back on and a pharmacist has several, so a judge's misreading is the
  user's misreading reported early. Any finding may cite this rule.

Anything not listed is open, including whether an element should exist at all.

## Output

End your reply with exactly one fenced `json` block and nothing after it:

```json
{
  "verdict": "one sentence: what you think of this screen",
  "scores": { "speed_to_the_section": 0, "numbers_are_fact": 0, "recovery": 0, "small_screen": 0, "targets": 0, "overall": 0 },
  "findings": [
    {
      "criterion": "speed_to_the_section | numbers_are_fact | recovery | small_screen | targets",
      "severity": "high | medium | low",
      "evidence": "file path(s) and where in the image",
      "defect": "what is wrong, concretely",
      "fix": "a concrete design change that would remove it"
    }
  ],
  "strengths": ["up to three things that already work well and must be kept"]
}
```

Use these keys for the criteria, spelled exactly: `speed_to_the_section`, `numbers_are_fact`, `recovery`, `small_screen`, `targets`. Findings describe what the evidence shows, not guesses about code. One defect per finding.
