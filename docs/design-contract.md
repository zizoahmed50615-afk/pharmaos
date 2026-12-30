# PharmaOS design contract

The decisions below are settled. They hold for every PharmaOS screen, they are not open to reversal inside a round, and a screen that departs from one is a defect in that screen, not a proposal.

Every line cites where it came from. Three kinds of provenance appear:

- **Owner, quoted** — Mostafa's own words, with the date.
- **Owner, dated** — a decision he made in a dated exchange, paraphrased.
- **Settled ruling** — agreed and applied since the first UI rounds, but with no owner message located. These are the weakest lines: they are correct to build against, and any lane that finds one wrong should say so rather than quietly diverge.

Three of the settled rulings have been sharpened by measurement rather than by preference since this file was written — the touch floor's width scope (6), the date order (9) and the chrome type (5a). That is the pattern to expect: **the settled rulings are the lines without an owner message, and they are also the lines that keep needing a measurement to become true.** A measurement that contradicts one of them changes the line; it does not get charged to the screens.

New lines take a letter suffix (5a, 6a) so that every line number already cited in a review keeps its meaning.

## Structure

**1. The structure comes from Pharma Sync: top menus, tabs with a `+`, a right-hand icon column, and a section-dashboard home page.**
_Owner, quoted (Dec 14, 22:01):_ «اريد نفس واجهة تطبيق pharma sync بنسبة 90 ٪». At 22:05 he clarified that colours, icons and identity differ: same idea and organisation, PharmaOS's own visual identity and logo. `knowledge/decisions/pharmaos-ui-pharma-sync-structure.md`

**2. Tabs behave like a browser.**
The active tab merges into the page with no divider under it. `+` opens a new tab named **الرئيسية**, and the tab you are on becomes whatever screen you pick. Close `×` sits on the active tab always, on inactive tabs on hover, and on all tabs when they shrink to minimum width. Tabs shrink with the available width down to a readable minimum, then the strip scrolls with the active tab kept in view. Limit 15 tabs with a warning; `+` stays visible and is **disabled**, not hidden, at the limit.
_Owner, dated (Dec 17, 00:08–01:12):_ «في التابات المفروض تكون شبه المتصفح كفكرة», «المتصفح بيحل مشكلة التابات الكتيرة، اعملها زيه». `knowledge/decisions/pharmaos-ui-tab-bar-and-header.md`

**2a. The strip is a desktop control, and the phone must still carry the model it gives.**
The strip is hidden below 768 (`hidden ... md:flex`, `components/tab-bar.tsx:737`). That is a decision, not an
omission: fifteen browser-style tabs at 390 would fail the touch floor and the contrast line this project
measures on rendered pixels, and line 2's "shrink to a readable minimum, then scroll" describes the widths
where the strip exists rather than claiming it must exist everywhere.
_Decided by the owner on 26 Dec 2026 (01:55), conditionally._

**THE CONDITION, MEASURED.** Hiding the strip is defensible only if the phone does not lose what the strip
provides - the list of open screens, switching between them, closing one, and the `+`. Measured on the
harness bundle at 390x844, 26 Dec 2026, by driving the rendered shell: the phone's only navigation control is
a `كل القوائم` button (`aria-expanded="false"`); opening it lists ROUTE LINKS (الرئيسية، كتالوج الأدوية، ثقة
الكتالوج، نقطة البيع، المرتجعات، الوصفات الطبية، المخزون، الجرد ...), and it contains no visible `[data-tab]`,
no close control of its own beyond its dismiss, and no `+`. `[data-tab]` elements visible at 390: 0.

**So the phone has lost the multi-tab model, and that is an OPEN DEFECT, not an adaptation.** It is recorded
here rather than fixed by widening this line: the product can reach every screen from the phone, but it cannot
show which screens are open, switch between two of them, or close one, which is exactly the problem the tab
strip exists to solve («المتصفح بيحل مشكلة التابات الكتيرة»). Until a phone surface carries the same model -
a sheet listing the open screens with close and `+` - line 2 holds only at md and above, and this file says so
instead of leaving the phone silent.
_Measured, not decided: the instrument is the rendered bundle, and the numbers above are its output._

**3. Arabic first, RTL.** Arabic labels and a mirrored layout, not an English layout with translated words dropped in.
_Owner, quoted (standing charter, first pasted Dec 16, 12:34, restated through Dec 17):_ "full Arabic theming & RTL". `knowledge/preferences/instinct/ui-work-method.md`

**4. Light and dark are both first-class.** Neither is an afterthought: every screen is built and reviewed in both.
_Owner, dated (Dec 14):_ dark mode accepted as part of the UI baseline; the charter's round 3 is "RTL/Arabic/both themes" (Dec 16, 22:07). `knowledge/decisions/pharmaos-ui-pharma-sync-structure.md`

## Craft rules

**4a. The accent colour is one of ten named sets, and no other colour can be chosen.**
Each set is a complete token set - the fill, the fill a primary button darkens to on hover, the ink that reads on the fill, the tint a badge sits on and the ink that reads on the tint - measured in both themes before it is offered. There is no wheel and no free picker: a picker lets a person paint white-on-pale in the drawer and a danger red that reads as a brand, and a set is measured once and then can only be chosen.
_Owner, quoted (25 Dec, 17:24), after reversing his own 17:21 suggestion of a colour wheel:_ «الفكرة سيئة، ارجع في اقتراحي، اعمل مجموعة الوان، اعمل قائمة من 10 مجموعات الوان بدل ما المستخدم يختار الوان تخلي تجربة المستخدم سيئة.» `todo-01MAPWGVRF7PGKX47YF06JZ784`

**THE TEN, AND WHAT HOLDS THEM.** `app/globals.css` carries ten `[data-accent='x']` blocks and ten `[data-theme='dark'][data-accent='x']` blocks; `lib/accent-sets.ts` names them; `lib/accent-sets.test.ts` reads the STYLESHEET back and measures it - 4.5:1 for the ink on all three fills and on the tint, 3:1 for the fill against the page it sits on, ten sets exactly, a block in both themes for each, and no block in the CSS that no screen can choose. The preference is stored per user (`user_preferences.accent`, constrained to the same ten) and the vocabulary is compared across the API's type, the database's constraint and the stylesheet, because a list in three places drifts in two of them. `check-settings-scope` counts the ten swatches and fails on any `input[type=color]`, so the wheel cannot come back as a control nobody notices.

**5. At most three content weights.** One body weight, one emphasis, one display. A fourth weight is a defect, not a refinement.
_Settled ruling._

**5a. Chrome type is 11px at the floor, and 11px is a size for identification, not for reading.**

- **11px is the floor.** Nothing renders below it.
- **Its use is chrome:** labels, badges and counts. A noun or a number, never a sentence, never body copy.
- **Contrast floor 4.5:1** against the effective background, measured on rendered pixels rather than read from a token pair. The danger badge measures 4.83:1 at weight 700 and has no room to lose a step, so darkening `--danger-soft` re-runs the measurement.
- **A count drawn at this size also exists in the accessible name.**
- Measured on home at 390 on 20 December 2026: every 11px text node carrying a number passes 4.5:1 — the unread badge at 4.83:1 weight 700, the counter chips at 6.84, 7.60 and 7.60 weight 600.
- It retires a raw value the day it lands: that lane's Enter keycap is `text-[10px]`, under the floor.

_Settled ruling, measured 20 December 2026._ `--text-2xs` already existed at 11px with line-height 1.6 in `globals.css:339`. The scale was never missing a chrome step; what it lacked was a stated use, a floor and a contrast rule, which is why 32 uses read as fourteen lanes' exceptions rather than as one step. The measurement is what turned a gate failure into a rule.

**6. Touch targets are 44px or more wherever a finger is the input.** That is the phone and the tablet at minimum: 320, 390 and 768 are all finger widths, and 768 is the counter tablet. Measured on the interactive element's own box with both edges inside the viewport, not on the row that contains it. A smaller floor is allowed only where the width is genuinely pointer-driven and the control is not on a counter, so a back-office screen at 1024 or 1440 qualifies only when the pack declares that context, and a counter screen never does.
_Settled ruling._ The 44px floor is the settled part. The width scope was sharpened on Dec 20, 2026, after a home pack measured 243 controls at 36px at 768, 1024 and 1440: the old line scoped the floor to phone frames, so all 243 went uncharged on a screen a pharmacist uses with a finger on a counter tablet. There is no owner message behind the width scope. It is a ruling, and it is the part of this line that most needs his confirmation.

**7. Colour never carries a state alone.** Every state that is coloured is also written, iconified or shaped. This covers expiry, stock, payment status and errors.
_Settled ruling._

**8. Money always carries its unit, and thousands are grouped.** `12,500 ج.م`, never `12500`. The digit set follows the app's numeral setting; the grouping and the unit do not vary. Applies to totals, unit prices, balances, reports and exports.
_Settled ruling._

**9. Dates are day first, and unambiguous without context.** «16 ديسمبر 2026، 5:05 ص» passes. «16/12/2026» passes in Egypt and would fail in the United States. «12/16/2026» fails everywhere that is not the United States. Never month-first, and never a bare numeric date where the reader's locale is not fixed: the month name is not a stylistic choice, it is the thing that makes the day-first order safe to read.
_Settled ruling, sharpened 20 December 2026._ The original wording said dates are numeric, and taken literally it failed every screen in the programme — the notification centre's rows all read «16 ديسمبر 2026، 5:05 ص», day first, month named, unambiguous. The line described a narrower rule than the product follows, so the line changed, not the screens. There is still no owner message behind it: the rule is a settled ruling, and the reason it was sharpened is that the numeric wording would have failed the programme on a format no screen uses.

**9a. A date, a time, a number, an invoice number or a code inside Arabic text carries its own direction.** Wrap it: `<span dir="ltr" className="whitespace-nowrap">…</span>`. Without a direction of its own the run is ordered by the Arabic paragraph around it, so its parts can paint in the wrong order and it can break across lines mid-token.
_Settled ruling, 20 December 2026._ Two screens paid for it in one night. The receipt card at 390 broke a since-date into «2026-» and «12-16» across two line boxes, and it was fixed by giving the date its own `dir="ltr"` `nowrap` span; the bidi sweep's tokenizer, widened the same night to measure every Latin run rather than only file names, flagged a date inside an Arabic sentence on the compliance card as reading inside-out. The fix is the span and never a gate exemption: a check that learns to ignore an unordered run is a check that has stopped doing the one thing it exists for.

## Product facts that constrain the screens

**10. The product is offline-first.** It is a desktop app that keeps working with no connection: local data, local writes, sync when it returns. A screen that needs the network to render its facts is wrong.
_Owner, dated (project definition):_ "Offline-first desktop app", `entities/projects/pharmaos.md`.

**11. It is a paid, closed product for pharmacies.** Not open source, not a hosted live demo, and there is no demo mode to design around.
_Owner, dated (Dec 2, 2026, WhatsApp):_ paid, for pharmacies; the alternatives he rejected were open source on GitHub and a live web version. `knowledge/decisions/pharmaos-paid-product.md`

**12. A viewer who can see cost price or value-at-cost is a HIGH finding.**
_Settled scoring ruling._ The exact condition — which viewer, on which screen — is not recorded where this contract was written, so it is stated here in the form it was given. It should be sharpened in this file before a lane relies on it.

**13. A screen does not decorate to look designed.** No decorative rules or dividers, no invented marks, no routine arrows, no repeated giant headings, no accent italics, no `01/02` numbering used as ornament, no eyebrow labels, no uppercase monospace labels, no trio of identical cards, no badges, no glow, and no preset purple or neon. Icons are one colour. Nothing on a screen may claim a fact, a command, a feature or a success the product does not have.
_Adopted, not owner-voiced (30 Dec 2026)._ The owner asked for the twelve agent skills he sent to be used and not merely downloaded, and these are the anti-patterns from the Taste Skill (`docs/agent-skills-review.md` §3). They are another product's aesthetic written as prohibitions, not his own words, so a lane that finds one wrong on a real screen says so with the screen and the reason, and the line changes here - the same path every settled ruling takes. The photographic and cream-surface lines of that skill are not here: they describe a marketing page, and this product's screens are dense Arabic data.

## How these are enforced

**This file is the authority, and the scorer's rubric derives from it, not the other way round. A rubric that disagrees with the contract is a rubric bug.**

Every round runs the Hill Climb (`design-hillclimb`), mandatory, not optional — «كل راوند بيشغّل الـ Hill Climb ده مش خيار ده إلزامي» (Dec 16, 22:25). A screen is accepted at 9 or more out of 10 from every independent judge, and it must carry the skill.

A lane that believes a line above is wrong does not build around it. It says so, with the screen and the reason, and the line changes here with provenance or it does not change.

_This file is authored by the scoring seat and landed by the queue. Adopted from the landed revision on 20 December 2026: the authority paragraph above, which the queue added at landing because the revision it received did not carry it. The author's master carries everything that is in the repo, including what the lander added — a landed edit that does not flow back is a fork with a delay on it._
