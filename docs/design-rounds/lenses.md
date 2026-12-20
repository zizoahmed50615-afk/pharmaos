# Design review lenses

Source of the eight lenses: the user's mandatory charter, message of 16 Dec 2026 12:34:58 EET, section "د) جولات المراجعة الثمانية", sub-heading "اجعل الجولات الثماني تغطي على الأقل". The eight headings below are quoted verbatim. The English text after each heading is a working label, not a translation of authority.

Citation, so the source can be followed: chat_events 2026-12-16 12:34:58, kind `inbound_agent_chat`, 4533 characters, external id `agent_chat/2026-12-16/12-34-57.847809960--ingressevent-01M9Z6PSXSR3F8D48NCBDJYWNZ.txt`. The timestamp, the kind and the character count were checked against the record; the external id is carried as supplied.

Every page runs the same eight lenses in the same order, so that page can be compared against page. Check IDs are stable. A check that a reviewer cannot run is recorded as unverified, never as pass.

## L0. Evidence precondition (recorded at the top of every round log)

Every round log opens with these five lines. A round whose evidence fails L0 cannot be marked pass, whatever the captures look like.

- L0.1 Capture set. 1440 and 390 at minimum, from the real application shell (top bar and sidebar present), from one named commit. Pass: both widths present, shell visible in both, commit named. Fail: shell-less, single width, or unnamed commit, recorded as a finding about the evidence.
- L0.2 What the capture includes. One line per capture: route, commit, viewport w×h, theme, and the data state captured. The reviewer repeats this line in the result, so a reader knows what was and was not in front of the reviewer.
- L0.3 Measurement pack. Each capture ships with a JSON dump so that measured checks can be run instead of eyeballed. Without it every check marked Measure below is recorded as unverified. Minimum fields per capture: viewport w/h, document scrollWidth, clientWidth, scrollHeight; and per element or text node a stable path, tag, text (first 120 chars), rect x/y/w/h, and computed color, background, fontFamily, fontSize, fontWeight, lineHeight, padding, margin, gap, borderWidth, borderColor, borderRadius, boxShadow, overflow, opacity, plus the container chain; plus the focus order as a list, and the list of running animations with their durations.
  Already emitted as of 16 Dec 2026: the per-character text-width measurements and the computed font metrics built for the POS rounds are the beginning of this pack, not a side quest. `harness/measure-pack.mjs` writes the dump for one page at one width beside its capture, and the pack is now a deliverable of every round rather than an extra. Fields it does not yet emit are recorded as unverified in the round log, not filled in.
- L0.4 State matrix. Each page defines its states once, and each round declares which it captured: S1 resting/empty, S2 active input with results open, S3 populated (3 items), S4 heavy (20 items, one name of 60+ characters), S5 blocked/out-of-stock, S6 record attached (customer or patient), S7 overlay open (drawer, popover, dialog), S8 error/validation, S9 loading/pending. A lens that needs a state the round did not capture records that check as unverified.
- L0.5 Reviewer independence. Name the reviewer and whether it is a separate agent from the builder. A local pass is recorded as "independent review unverified", in those words.

## L1. المراجعة البصرية الأساسية (basic visual review)

- L1.1 One first thing. Rank the visible elements by visual weight using a stated rule (text: font-size × weight; filled controls: saturated fill area; images: area). The top-ranked element must be the control that starts the state's primary task. Measure: the ranking with its basis. Pass: the log names the top element and it is the primary control. Fail: an inert, zero-state or secondary control ranks first.
- L1.2 No sliced text. Every text node's ink box lies fully inside its container's padding box, and no ancestor clips it. Measure: rect comparison plus scrollHeight vs clientHeight per container. Pass: zero clipped text nodes. Fail: list each clipped string, its container, and the pixel row where the cut falls.
- L1.3 Text contrast. Every text run reaches 4.5:1 against its actual background, or 3:1 at 24px and above, or 18.66px bold and above. Measure: computed color against the nearest opaque ancestor background, ratio computed per run. Pass: zero failures. Fail: list ratio, element, string.
- L1.4 Field alignment in lists and tables. The same field occupies the same x-range in every row, plus or minus 1px. Measure: rect left and right per field per row. Pass: identical x-ranges, or the field absent in a row and its absence rendered in the same slot. Fail: any field that shifts with the length of neighbouring content.
- L1.5 Block grid. All top-level blocks share one start edge and one end edge, plus or minus 1px, and the gaps between them come from one spacing value. Measure: block rects and gaps. Pass: one distinct start edge, one distinct end edge, gaps from the token scale only.
- L1.6 Surfaces are separable. Any two surfaces that are not the same surface are distinguishable by border, elevation, or a gap of at least one spacing step, and an overlay is distinguishable from the content beneath it by more than a shadow under 8% alpha. Measure: the boundary pixel row and the colour delta across it. Pass: every boundary identifiable at 100% zoom without hunting.
- L1.7 No unexplained void. Any contentless region of 25% or more of the viewport area is named in the log as intended, or logged as a defect. Measure: region area against viewport area.

## L2. تجربة المستخدم وتدفق الاستخدام (UX and usage flow)

Needs S1, S2, S3, S5, S6 and S8 at both widths. A flow cannot be reviewed from one resting state.

- L2.1 Entry in the first viewport. The control that starts the most frequent task sits above the fold at both widths. Measure: rect top against viewport height.
- L2.2 Reading order equals use order. The visual RTL order, the DOM order and the tab order of interactive elements agree, and all three match the task sequence. Measure: three lists side by side. Pass: identical. Fail: the first divergence, named.
- L2.3 State distinctness. Every state a cashier must tell apart has a named treatment that differs by more than a number: empty, in stock, out of stock, no shelf location, record attached or not, pending. Measure: the delta between two renderings of the same row or field (colour, icon, text, border). Fail: a state that differs only in a numeral.
- L2.4 Effect in sight. The result of each primary action appears in the same viewport region as the control that caused it. Measure: the action, and the region where the change appears. Fail: a change the user must scroll or hunt for.
- L2.5 Irreversible actions are guarded. Every action with an irreversible effect has a visible confirmation or undo, and its label states the effect. Measure: the list of such actions and their affordance.
- L2.6 One verb, one meaning. No verb is used for two different effects on one screen. Measure: list of repeated verbs with their objects. Fail: a verb used for opposite effects.
- L2.7 Honest availability. A control that cannot act in the current state differs from an enabled one by a measurable property (fill, text colour, opacity, cursor), not by implication. Measure: the two renderings and the delta.
- L2.8 Reach at the counter. At 390 the primary action sits in the lower 40% of the viewport, or the log records why it does not. Measure: rect against viewport height.

## L3. RTL والعربية وTheming

- L3.1 Direction. The document declares dir=rtl; every element positioned by physical inset is either logical in intent or matches the RTL expectation. Measure: for each absolutely or fixed positioned element, its inset properties and the expected side. Fail: list of physical insets that should be logical.
- L3.2 Mixed runs. Digits, currency, Latin codes and Latin words render in the correct visual order, with no detached colon, no currency symbol on the wrong side, and no reordered runs. Measure: for each mixed-direction string, the rendered run order against the expected bidi order. Record at least one string of each kind per page.
- L3.3 Arabic type. The resolved font family supports Arabic (record the resolved family, not the requested stack); body line-height is at least 1.5; glyph ink stays inside the line box with at least 1px top and bottom clearance, so diacritics and descenders are never cut. Measure: ink box against line box per sample.
- L3.4 A diacritic or a tight letter pair may not change which letter a word reads as, at any size the product renders. Found on the home screen's urgent-alert badge on 18 Dec 2026: the dictionary value is correct - حرِج, with a kasra - but at text-xs the kasra sits close enough to the ح's baseline that the pair reads as a dotted letter, so the badge says جرج to anyone looking at it. Two occurrences of the same class in that one strip, the first being the ت of تنبيهات read as a clipped letter at 1280. Measure: for every string at text-xs or below, a zoomed capture at 3x with the rendered word read back as letters; pass means the letters read as the word. A one-word label does not carry a diacritic it does not need.
- L3.4 Icon direction. Directional icons point the logical direction; non-directional icons are not mirrored. Measure: every icon, its role, its rotation.
- L3.5 Theme parity. Every check in L1 and L4 passes in both themes. Measure: run L1.3 and L1.5 in dark as well as light. Fail: a check passing in one theme only.
- L3.6 No literal colours. Every colour resolves to a token, and the token is recorded. Measure: list of colour sources. Fail: each literal colour with its value and element.
- L3.7 State colours keep meaning in both themes. Success, warning, danger and info are distinguishable from neutral and from each other at 3:1 or better, and remain distinguishable under deuteranopia simulation. Measure: pairwise ratios plus a simulated sample of each pair.

## L4. المسافات والحواف والـ Padding والـ Typography

- L4.1 Spacing from the scale. Every padding, margin and gap value belongs to the spacing scale. Measure: the set of distinct computed values against the token scale. Fail: each off-scale value with its elements.
- L4.2 Radius from the scale, and concentric nesting. Inner radius is not larger than outer radius minus the gap between them. Measure: each nested pair.
- L4.3 Optical alignment. In every card, the first and last text ink sit the same distance from the card edge, plus or minus 1px; icon and text pairs share a baseline within 1px. Measure: ink box to container box on all four sides.
- L4.4 Bounded type scale. The page uses at most 7 distinct font sizes and at most 3 weights, and the hierarchy is monotone from title down to meta. Measure: the distinct sizes and weights.
- L4.5 Wrapping quality. Body text measures 45 to 90 characters per line at 1440; no block of two lines or more ends with a single word. Measure: characters per line and the last line of each block.
- L4.6 Nothing touches an edge. Every text ink sits at least the declared padding away from its container edge, minus 1px. Measure: minimum ink-to-edge distance per block.
- L4.7 Border discipline. One border width across the page, and at most two border colours, one for dividers and one for containers. Measure: the distinct values.
- L4.8 Shadow discipline. At most two distinct shadows, and an overlay's shadow differs from a resting card's. Measure: the distinct computed box-shadow values.

## L5. الاستجابة والتجاوب والأجهزة المختلفة

- L5.1 No horizontal overflow. Document scrollWidth equals clientWidth at 320, 390, 768, 1024 and 1440, and in every overflow container. Measure: scrollWidth minus clientWidth per width.
- L5.2 Breakpoints are intentional. Column count and block order per width are the intended ones, and the 390 order equals the RTL reading order at 1440. Measure: the block sequence per width.
- L5.3 Nothing collapses. Every meaningful element has non-zero width and height at every width, and no control's label is truncated. Measure: rect against scrollWidth per element.
- L5.4 Tap targets at 390. Every interactive element is at least 44×44, or at least 24×24 with 8px of spacing to its neighbours. Measure: rect sizes and neighbour distances. Fail: each target under the bar.
- L5.5 Fills the viewport, or says why. Document height is at most the viewport height, or the page is intentionally scrollable and the log says why; a resting state leaving more than 25% of the viewport empty while its main panel is shorter than the space available is a defect. Measure: scrollHeight against viewport height, and the empty region area.
- L5.6 Same content at both widths. The set of rendered fields at 1440 and at 390 is identical apart from documented hides. Measure: the two field sets and their difference.
- L5.7 No hover-only meaning. With the pointer parked away, nothing loses its affordance or its label. Measure: capture with the pointer at 0,0, and the list of hover-dependent elements.

## L6. الوصولية والأداء

- L6.1 Focus. Every interactive element is reachable by Tab, in the visual order, with a visible indicator of at least 3:1 against both the control and the page. Measure: the tab sequence and the indicator's colour and width per element.
- L6.2 Name and role. Every control has an accessible name and a role. Measure: the name and role list. Fail: each unnamed control.
- L6.3 Headings and landmarks. One h1, no skipped levels, page regions declared. Measure: the heading outline.
- L6.4 Non-text contrast. Input borders, icons and focus rings reach 3:1 against their adjacent colours. Measure: each against its neighbour.
- L6.5 Motion. No animation longer than 5s, none that cannot be stopped, and prefers-reduced-motion is honoured. Measure: the animation list with durations.
- L6.6 Reflow. At 200% text zoom, or the 320px equivalent, no content is lost and no overflow appears. Measure: the same test as L5.1 at that setting.
- L6.7 Measured performance. Record LCP element and value, CLS, and long tasks for the route on the harness build at 1440, plus the route's transferred JS. Pass: within the project's budget if one exists, otherwise the numbers are recorded and compared with the previous round. A number that was not measured is not a result.
- L6.8 Tree sanity. No aria-hidden element contains a focusable child; no duplicate ids; no focusable element with a zero-size rect. Measure: from the dump.

## L7. الاتساق مع نظام التصميم (consistency with the design system)

- L7.1 Reuse. Every control on the page is an instance of a documented primitive. Measure: control → primitive name. Fail: each hand-rolled control.
- L7.2 Same values as the rest of the app. Colour, radius, spacing, type and shadow on this page match the same tokens used on the reference pages, not merely some token. Measure: token names per property against the system's list.
- L7.3 Same component, same look. A primitive renders identically here and on the /design specimen: height, padding, radius, font size. Measure: the deltas.
- L7.4 Variant discipline. The number of variants of each primitive on this page does not exceed the number the system defines. Measure: the variant list. Fail: each one-off.
- L7.5 One vocabulary. The same action carries the same word as everywhere else in the app. Measure: the page's vocabulary against the app glossary, with the differences listed.
- L7.6 One icon set. All icons from one set, one stroke width, one size scale. Measure: stroke width and box size per icon.
- L7.7 System states. Empty, loading and error states use the system's state components, not ad-hoc text. Measure: each state and its component.

## L8. الصقل النهائي والجودة العالمية (final polish and world-class quality)

- L8.1 The 1px sweep. At 200% zoom, in four crops (header, main, summary, footer), record every misalignment of 1px or more between elements that should share an edge. Pass: zero.
- L8.2 Optical centring. Text in pills and buttons is centred within 1px in both axes, and a badge aligns to the baseline of the text it annotates. Measure: ink box against container box.
- L8.3 Detail states. Capture and check nine: hover, focus, active, disabled, loading, empty, error, 20 items, and a 60-character name. Measure: each state with pass or fail.
- L8.4 Number format. One format for the whole page: grouping, decimals, symbol position, and a zero. Measure: every number on screen against one rule. Include 0.00 and a seven-figure value.
- L8.5 Nothing provisional. No placeholder copy, no TODO, no raw id, no untranslated Latin where Arabic is expected. Measure: the list of offenders.
- L8.6 Round closure. Every problem from L1 to L7 is fixed or has a written reason, an owner and a date. Measure: the deferral list. Pass: empty, or every entry complete.

## Result vocabulary

Every check returns exactly one of: pass, fail, not-applicable, unverified.

- not-applicable needs a written reason. A lens with more than two not-applicable checks is flagged in the log, because it means the lens is not really being run on that page.
- unverified means the evidence to judge it was missing. Unverified is not pass and does not close a round.
- A round closes when no check in its lens is fail or unverified, or when every remaining fail has a deferral entry with a reason. This is the charter's own rule: "لا تنتقل للجولة التالية قبل إغلاق مشاكل الجولة الحالية أو توثيق سبب تأجيلها."

## Round log shape (per the charter's output item 5)

Round number; lens heading verbatim from the charter; commit; the five L0 lines; the table of checks with result and the measurement behind it; problems found; proposed solutions; what was applied; before and after evidence paths; deferrals with reason.
