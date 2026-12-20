# POS — the eight rounds, and round one's criteria (FROZEN)

**Status: FROZEN before the build, with the three product decisions recorded below.** Per the rule the programme adopted at Drawer: criteria written, settled with the owner,
frozen when the build starts, and a frozen criterion is never edited - if one is wrong it is
superseded with the commit and the reason, and a new id carries the corrected text.

## What this page is, and what the eight rounds have to answer

`apps/web/src/app/(app)/pos/page.tsx` is the till: a scan field, a results list, a cart, a customer
slot, a totals panel, a payment path, stock notices, and a fullscreen mode. It is the one screen a
pharmacist uses with a customer in front of them, so a lost keystroke, an unreadable total or a
control that moves under a thumb is a real cost rather than an inconvenience.

The rounds:

| #   | Round                 | The question                                                                                                  |
| --- | --------------------- | ------------------------------------------------------------------------------------------------------------- |
| 1   | Static contract       | Does the screen render what it claims, at 1440 and 390, both themes, both directions?                         |
| 2   | The scan path         | Can a barcode be scanned and a product found without touching the mouse?                                      |
| 3   | The cart              | Does a line read correctly - name, dose, quantity, price - and can a quantity be changed without ambiguity?   |
| 4   | Money                 | Are totals, discounts and change unambiguous, and does the money stay a string on the wire?                   |
| 5   | Errors and stock      | What does the screen say when a product is short, expired or unknown, and can it be dismissed?                |
| 6   | Keyboard              | The whole flow from scan to payment without a pointer, including the fullscreen toggle                        |
| 7   | Bidi and long content | Arabic product names, mixed Latin doses, and a cart longer than the panel                                     |
| 8   | Real-page evidence    | The real route, not the design stage: full-screen captures at 390 and 1440 in both themes, from a clean build |

## Round one — draft criteria

**P1.1 The scan field takes focus on arrival.** Opening the screen puts the caret in the scan field
without a click, and the caret returns there after an item is added. [B]

**P1.2 A scan finds a product and says which.** A barcode typed into the field and submitted produces
exactly one result, named, and the result is reachable by keyboard. [B + capture]

**P1.3 An unknown barcode says so, in the field's own place.** The message appears where the scan
happened, names what was scanned, and is a live region so a screen reader hears it. [DOM + capture]

**P1.4 The cart line reads as one fact per column.** Name, dose, quantity and line total each in their
own column, aligned, with the quantity in a control rather than as text. [capture + DOM]

**P1.5 The totals are unambiguous.** Subtotal, discount, tax and total are labelled in the reading
order the layout promises, the total is the visually dominant number, and no two totals can be
confused for each other at a glance. [capture]

**P1.6 Money is a string, end to end.** No total is computed in a float on the client; the wire carries
strings and the page formats at render. [source + gate]

**P1.7 A line above recorded stock keeps the typed quantity, is flagged, and goes through.** The
quantity the cashier typed is never clamped and never blocked: the system's stock number is often
stale, and a till that refuses a sale because its own record is wrong stops a pharmacist serving a
patient. The row carries a visible warning that it exceeds recorded stock, the warning stays on the row
until the sale is done (it cannot be dismissed and forgotten), the sale completes, and the variance is
recorded so inventory can be corrected from it. A recorded stock of zero on an item that has never had
a purchase line is a data problem covered by the same warning, not a second state. [B + capture]

**P1.8 The empty cart is a state, not a blank.** With nothing in the cart the panel says what to do
next rather than showing an empty box. [capture]

**P1.9 At 390 the totals may be a sticky bar, and the last row is fully visible with the cart at its
end.** A phone till has to show the running total while scanning, so the totals are sticky there; the
cart takes bottom padding equal to the bar's height so nothing ever sits underneath it. The criterion
is the testable form: scrolled to its end, the cart's last row is fully visible above the bar. Above
390 the totals stay in flow - a desktop till has the width for both. [DOM measure + capture]

**P1.10 Fullscreen is hardware-agnostic and touch-first.** Every action in fullscreen is reachable by
pointer or touch alone; any field that takes text raises an on-screen entry a finger can drive,
including quantity and price; nothing depends on hover to be discoverable; keyboard shortcuts may exist
as accelerators but are never the only route to anything. It hides the browser chrome and keeps the
app's own way out visible - not a key combination - in the same place in both modes. The expensive
mistake is assuming a keyboard: a touchscreen till with none makes every keyboard-only path
unreachable, while a machine with a keyboard is never harmed by touch-first design. [B + capture]

**P1.11 Every control is reachable and operable by keyboard**, with a visible focus ring, in an order
that follows the screen. [B]

**P1.12 The page's own margins and gaps come from tokens**, not literals, and a test fails if a literal
returns. [source + gate]

**P2.0 Reading order.** At 1440 the page reads scan, results, cart, totals in the order the eye
travels; at 390 the order the thumb travels. [image]

## The evidence set, decided here and kept for all six pages

1. The real route at 390 and 1440, light and dark - four full-screen captures per round, no crops. A
   state that needs a scroll is a second full-screen frame, not a crop.
2. From a clean build of a named commit, never a dev server; the frame's commit goes in the brief.
3. The design stage stays the instrument for measuring a primitive inside the page, never for the
   page's own evidence.
4. A named not-ready list travels with the final set: a screen that is broken and unmentioned is worse
   than a screen that is missing and explained.

## What round one will not cover

- Payment capture and printing: they leave the screen and belong to their own rounds.
- Offline behaviour and sync conflicts: a page-level state machine, not a layout question.
- The till's own hardware (a scanner, a cash drawer): named as unverified rather than assumed.
