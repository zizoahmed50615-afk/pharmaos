# LANDING.md - the second containment direction, and lookups keyed on rendered copy

Base: `feat/enterprise-transformation` at `042f222` (`git apply --check` also clean on `729cbec`). Nothing
committed or pushed; `integration` and `main` untouched. This is the check work that followed the audit-block
patch; it touches one gate, three state files and the gate's record.

## The two changes, in the order they were made

### 1. The gate reads containment both ways

`tools/design-rules/check-state-copy-literals.mjs` asked one question: is this literal inside a dictionary
value? A state pinning a whole sentence was caught, one pinning a fragment was caught, and the most common real
leak fell between them: a dictionary sentence plus what the screen composes around it.
`«إجمالي المبيعات (شامل الضريبة) (ج.م)»` is `reports.gross_sales` plus the unit `moneyLabel` appends, and it
breaks on a copy change exactly as the sentence does.

A literal that CONTAINS a dictionary value is now a pin on that entry plus the composed part, and the finding
names both:

```
✖ apps/web/harness/states/misc.mjs:540 pins "إجمالي المبيعات (شامل الضريبة) (ج.م)" - the dictionary's reports.gross_sales plus "(ج.م)"
```

**The guard is a property, not a field list.** Containment alone fired on ten English `reason:` strings the
moment it was measured - prose that happens to contain a dictionary word ("...mobile, notifications"). A field
list would grow and a `note:` or a bare label would slip past it, so the rule is the property underneath: a
literal that is never compared to the DOM and never passed to a matcher is documentation, whatever it is called.
With that property and the gate's own Arabic population, the direction reads 15 pins and no prose.

**Two tests, and the first one looked finished.** Read off the literal's own line, the property found 8 composed
pins. The truth was 15: a state builds its sentence on one line (`const tiles = ['...']`) and filters by it on
the next, so seven of the fifteen the rule exists for were invisible - on a gate that printed a clean number.
The property now also reads the assert body the harness evaluates, which is the comparison those literals are
part of. That sentence is in the file beside the rule.

### 2. A lookup keyed on rendered copy is a pin whatever its syntax

`/بعد إغلاق هذا الدرج/.test(body)` breaks when that sentence improves exactly as a pinned literal does. The
rule is about the object of the lookup, not its shape, so regexes carrying Arabic and tested against
`textContent`/`innerText`/`body` are their own finding, and the header says so in those words.

## What the measurement turned up

At the tip, before conversion: 1533 literals of 8+ characters = 131 whole-value pins + 65 fragments + 15
composed + 57 regexes on rendered copy + 64 unowned Arabic sentences + 1256 neither.

**The 51 regexes that remain, classified** (the parent asked for the split before they were recorded):

- 38 distinct `(file, pattern)` pairs; 8 patterns are written more than once, so 13 rows are repeats.
- 31 match a sentence or a phrase; 20 match a single word.
- 0 match a class name, an attribute or an English token. The detector requires Arabic in the pattern and a
  line that reads rendered text, so structure is not in the population at all.
- Of the 20 single-word rows, 4 are unit or numeral shapes (`/ج\.م/` four times, `/[0-9]+[.][0-9]{3,}\s*س/`,
  `/\d[\d,.]*\s*ج\.م/`) - formatting assertions on rendered figures. They are rendered copy by the same rule
  and they are recorded, not exempted.

So the rule is not over-firing on structure; it is firing on copy of two sizes, and the distinct debt is 38
entries rather than 51.

## What was converted

- `misc.mjs` R1, R3, R12: the six reports tile labels now read `window.say('reports.gross_sales')` and the rest
  from the dictionary, instead of pinning the sentence plus the unit. Composed pins 15 -> 8.
- `cashier.mjs`: `/بعد إغلاق هذا الدرج/` and `/لا حركة بعد الإغلاق، حتى/` are gone. Each matched a dictionary
  sentence that OPENS with a placeholder, so the state now takes the longest literal run between placeholders
  (`cashier.post_close_alert`, `cashier.post_close_none`) - derived from the dictionary, not typed. This also
  removed the duplicate occurrences in the element-finding filters. Regexes 57 -> 51.

## What is recorded as debt, with an owner on every entry

The record (`tools/design-rules/state-copy-literals.ratchet.json`) is a map, and it now carries `composed` and
`regexOnCopy` beside `whole` and `fragments`, plus an `owners` map. A recorded entry with no owner is a FAIL,
so the list cannot degrade into numbers:

- 8 composed rows / 4 keys, each naming the lane and what the conversion needs, e.g.
  `misc.mjs|لا يمكن إتمام البيع` - "POS lane - `pos.insufficient_stock_banner` carries {lines} and {items}, so
  the state matches its head; the banner needs a data attribute and the state should read the sentence with
  `say()`".
- 51 regex rows / 38 keys, each naming its lane and the same instruction: read the wording with `say(key)`, or
  match a stable attribute.

`--inventory` prints every entry with its owner; a passing run prints the population and one `debt` line, not
63 crosses.

## The dictionary key is no longer part of a pin's identity

The record used to be keyed by `file|dictionary-key|literal`. When several entries carry one value the detector
kept the LAST one in the file, so a lane adding `analytics.gross_sales` beside `cashier.total_sales` (812b14c,
the employees lane) re-attributed every recorded `«إجمالي المبيعات»` pin without changing a word of the state -
and the gate went red on a tree where nothing it judges had moved. Alphabetical order would survive that one
commit and break on the next key that sorts earlier. A pin is now identified by **the file and the sentence on
disk**, and which entries supplied the value is printed in the finding - `the dictionary's
cashier.total_sales or analytics.gross_sales`. The record's diff is large for that reason: every key lost its
dictionary key and nothing else changed.

## What is still a named gap, not a pass

- **64 Arabic literals the dictionary does not own as one value** - `«غيّر الفترة من الحقلين»`,
  `«آخر ختم عند القيد 1,188»`. They cannot be translated, because there is nothing for a translator to find.
  They are a class (`unowned`, listed with `--inventory`), not a category of acceptable, and converting them is
  a copy-ownership job of its own.
- **The recorded debt** (8 composed, 51 regex rows). Recorded is not fixed; the owners map is the work list.
- **A literal built outside an assert and compared later** is still documentation to this gate: the property
  reads the assert span and the line, not the data flow. No such literal is in the tree today.

## Proofs

`--plant` writes one fixture per direction into a temporary directory and requires each to be caught:

```
caught  a state pinning a dictionary sentence (audit.meta.invoice_number or pos.invoice_no or returns.invoice_number or pos.invoices_search)
caught  a literal composed around one: audit.title plus "(ج.م)"
caught  a regex finding an element by rendered copy (سجل التدقيق)
SELF-TEST PASS  all three directions fire and name what they caught
```

The gate on the patched tree:

```
state copy: 23 state file(s), 1535 literal(s) of 8+ characters: 131 whole sentence(s) the product owns (131 recorded),
65 fragment(s) of one (65 recorded), 8 composed pin(s) (8 recorded), 51 regex(es) on rendered copy (51 recorded),
64 unowned Arabic sentence(s), 1267 neither
debt  8 composed pin(s) and 51 regex(es) on copy are recorded, each with an owner (list them with --inventory). Recorded is not fixed.
PASS  no new state pins a sentence the product owns
```

The converted states, run through the real harness:

| state | page | result |
| --- | --- | --- |
| R1 | reports | exit 0, 10 arms, `tiles: 6` |
| R3 | reports | exit 0, 10 arms, `tiles: 2` |
| ACCcPostClose | cashier | exit 0, 10 arms, `moved: true, inView: true` |

Two states are red on this branch and are red on the base commit too, verified in a detached worktree at
`042f222` with the same assertion values - they are not caused by this change and are not touched by it:

- `R12` (reports): fails at mid/light, `fits: false, scrollW 107 vs clientW 92`. A seven-figure tile overflows
  its box at 1024.
- `ACCcPostCloseZero` (cashier): fails at mid/light, `inView: false, top 934, vp 768`. The post-close line sits
  below the fold at 1024x768.

## Re-running

```
cd apps/web
node ../../tools/design-rules/check-state-copy-literals.mjs             # green, with the debt line
node ../../tools/design-rules/check-state-copy-literals.mjs --inventory # every pin with its owner
node ../../tools/design-rules/check-state-copy-literals.mjs --plant     # three directions, all caught
```
