# Home screen: what is above the fold, per fact per width

A frame is a viewport, so a fact below it looks the same as a fact that is missing. Every fact
this screen exists for therefore carries a declared answer, from a closed set:

- `never` - inside the first screen at that width;
- `scroll` - reached by scrolling, on purpose;
- `secondary` - not a first-screen fact.

Measured on the built app, not inherited. Widths in CSS pixels; phone viewport heights 740 at
320 and 844 at 390.

| fact                                        | 320    | 390    | 768       | 1024      | 1440      | why                                                                                                                                                                                                                                           |
| ------------------------------------------- | ------ | ------ | --------- | --------- | --------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| the three counts (short, expired, expiring) | never  | never  | never     | never     | never     | moved out of the third block into a page-level status row directly under the alert strip, because they are the reason the screen exists; after the move at 390 the tiles start at y=339 on an 844 viewport, at 320 at y=384 on a 740 viewport |
| the unread count (the bell)                 | never  | never  | never     | never     | never     | the phone header draws the bell below 768 and the rail draws it above; both are in the first screen at every width, and both carry the count in the accessible name                                                                           |
| the drawer notifications row                | scroll | scroll | secondary | secondary | secondary | a drawer is a scrolling surface and that row is a destination, not a state; below 768 the count is already on the header bell, so nothing is learned by reaching the row                                                                      |

## The principle behind the first row

A count is state; a destination is navigation. State belongs where it is read, not at the bottom
of the card that happens to own the screen behind it. Before the move the whole counting row sat
below the fold at both phone widths (390: y=810-926; 320: y=854-1024), which meant the screen a
pharmacist opens to find out what is short showed a header, a branch, an alert strip, a setup
notice, a search field and two navigation cards.

## Correction, 20 Dec

This table first said "the four counts (short, expired, expiring, money)". The screen carries three
counted tiles - «نواقص الأصناف»، «منتهية الصلاحية»، «تنتهي خلال 3 أشهر» - and the money position
(«الوضع المالي الحالي») is a destination with no counter behind it, so there is no fourth count to
place above or below the fold. The table was wrong, not the screen: three tiles, three counts, and
the row that holds them is the first content under the alert strip.
