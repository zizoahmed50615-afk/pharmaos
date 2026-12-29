# Ingredient identity: decisions, corrections and what is still open

Kept as a record because three claims made in messages during the catalogue work
were wrong, and the next person will otherwise repeat them from the messages.

## 1. Spelling repair: what the resolver already refused, and what it did not

An earlier claim said a spelling-repair rung would have invented a wrong
ingredient for dapoxetine. That was overstated. dapoxetine scores 0.80 against
paroxetine and 0.80 against duloxetine, below the 0.92 cutoff, so the resolver
already refused both.

The real defect was the opposite one: the head-noun guard was applied to
single-word names, where the "head noun" is the whole word, so single-word
spelling repair never fired. cyanocobalamine could never reach cyanocobalamin,
nor dexapanthenol reach dexpanthenol.

## 2. Containment: a live wrong-ingredient bug

The containment rung was fed a stem with its qualifier stripped, so "snake oil"
minus the qualifier "oil" became "snake", which contained-matched "snake
antivenin". On a pharmacy screen that is a wrong active ingredient shown to
someone dispensing. Fixed: the containment rung no longer receives
qualifier-stripped stems and requires the head nouns to agree. Pinned by
`tools/catalog-egypt/tests/test_resolver_guard.py`.

## 3. The spine diagnosis was wrong

The ingredient vocabulary is the RxNorm ingredient concept set (14,732 concepts),
not "only what some product already mapped". The build's own reason codes show
dapoxetine on 48 token instances and tiemonium on 16 carrying
`no_rxnorm_concept`: RxNorm has no ingredient concept for them, so widening the
spine to "any RxNorm concept" reaches none of those rows. What actually blocks
unmapped substance tokens is three separate things: spelling variants (see 1),
INN names whose US name differs (norethisterone is norethindrone in RxNorm), and
drugs with no RxNorm concept at all. Only the last is a source question.

## 4. Category-only rows are not failed matches

A row whose tokens all name a category ("sun protection formula",
"multivitamins", "milk formula stage 1") states no active ingredient. The build
now gives it status `no_ingredient_stated` instead of `unmapped`. The correct
count is 580 rows, not the 245 first reported (a narrower regex) and not the 916
first computed (which wrongly included rows that already had some ingredients).
coverage.json reads: `no_ingredient_stated` 580, `unmapped_products` 1,517,
`no_ingredient_text` 2,928, `without_stated_ingredient` 3,508.

## 5. THE RULE: similarity may propose, a rule may not resolve, the table may

Three clauses, and the second one was added on 16 December 2026 after trying to
resolve a spelling variant with a rule:

- **Fuzzy similarity may propose, never resolve.** Similarity may put a candidate in
  front of a person; it may not be the reason a token resolves.
- **Deterministic morphology may not resolve either.** A rule requiring one name to be
  a prefix of the other, sharing its digits and 85% of its length, resolves
  cyanocobalamine to cyanocobalamin - and also resolves **silicone to silicon**, which
  is a different substance on a dispensing screen. There is no orthographic difference
  between those two pairs: both are a stem plus a trailing e. Orthography cannot
  separate them, so no rung may resolve a spelling variant at all.
- **A spelling variant resolves only from the approved table, with a source.**
  cyanocobalamine resolves because the licensed market data carries the spelling on a
  product row (egmed_016986, `cyanocobalamine 1000 mcg inj`), recorded in
  catalog/review/synonym-proposals.jsonl. A market name for the same ingredient is
  ground; a suffix rule is a guess.
  This is the same principle as exact-or-written-synonym, and the measurement below
  is why it is a rule and not a preference.

Measured on the catalogue's 7,986 distinct ingredient tokens, same vocabulary
(RxNav IN concepts, 14,732), old resolver against the rule as implemented:

| state                                             | exact | normalized | synonym | contained | fuzzy | unmatched |
| ------------------------------------------------- | ----- | ---------- | ------- | --------- | ----- | --------- |
| before                                            | 1,724 | 227        | 67      | 266       | 163   | 5,539     |
| containment fix only (approved variant)           | 1,724 | 227        | 67      | 123       | 169   | 5,676     |
| containment fix + single-word repair (patch 0009) | 1,724 | 227        | 67      | 123       | 244   | 5,601     |
| the rule: no similarity resolution                | 1,724 | 229        | 67      | 78        | 0     | 5,888     |

Note that the approved "containment fix only" variant still resolves "bearberry
extract" to "barberry extract" and "nicotinic acid" to "nicotinuric acid": the
containment fix removes the correct match and the similarity rung then picks a
neighbour. Only removing similarity resolution removes those.

Why the worse number is the right one, measured at product level rather than
token level. Of the 395 tokens that lose their match, 161 had an old target with
a different head noun, which is the signature of a different substance, and those
cover 827 products:

- "ivy leaves" resolved to "poison ivy extract" (53 products)
- "aqua" resolved to "aqua regia" (44 products): water resolved to a corrosive
- "thioctic acid" resolved to "thioctic acid amide" (49 products)
- "carbamide" resolved to "carbamide peroxide" (18 products)
- "whey protein" resolved to "whey protein hydrolysate" (54 products)

The cost, stated plainly: 1,756 products lose at least one ingredient link, and
305 products that had ingredients now have none. The 234 lost tokens whose old
target kept the same head noun are probably right and are the first things to
approve in the queue.

## 6. The queue, worked on 16 December 2026

All 395 lines now carry a decision, and the rule for deciding is mechanical so it
can be checked: a line is APPROVED only when the token and the old target have the
same words after normalising punctuation, plurals, word order and a short list of
spelling variants (aluminium/aluminum, sulphate/sulfate). If any word is added or
dropped the line is REFUSED, because a word added to a plant name is a different
plant, a different part, or a different preparation.

- 28 approved, covering 133 products: vitamins a to vitamin A, aluminium hydroxide
  to aluminum hydroxide, chloride sodium to sodium chloride, oleoresin capsicum to
  Capsicum oleoresin, and the like. They are written into APPROVED_VARIANTS in
  identity.py, which extends SYNONYMS. They are identity mappings only, not a
  clinical review.
- 367 refused, covering 1,879 products, each with the differing word named:
  "target adds poison", "target adds hydrogenated", "target adds wild", "target
  adds amide". These stay refused permanently. Adding a synonym that recreates one
  of them recreates the hazard.

Effect of the 28 approvals, measured on the same token set: unmatched falls from
5,888 to 5,860 and synonym matches rise from 67 to 95. Final token classes:
exact 1,724, normalized 229, synonym 95, contained 78, fuzzy 0, unmatched 5,860.
At product level: 1,654 products lose at least one ingredient link and 289
products that had ingredients now have none, down from 1,756 and 305 before the
approvals.

## 7. The synonym queue

`catalog/review/synonym-proposals.jsonl` holds one line per lost token: the token,
how many products carry it, what the old resolver did, and a proposed candidate
where similarity finds one. 395 lines, 177 with a proposal. State `proposed`,
`reviewed` false. Approving a line means writing it into `SYNONYMS`, where it
holds forever; that is the only route by which an irregular spelling resolves.

## 8. Superseded: whether to enable single-word spelling repair

Measured on the 7,986 distinct ingredient tokens of the catalogue, same
vocabulary, old resolver against new:

| state                                | exact | normalized | synonym | contained | fuzzy | unmatched |
| ------------------------------------ | ----- | ---------- | ------- | --------- | ----- | --------- |
| before                               | 1,724 | 227        | 67      | 266       | 163   | 5,539     |
| containment fix only                 | 1,724 | 227        | 67      | 123       | 169   | 5,676     |
| containment fix + single-word repair | 1,724 | 227        | 67      | 123       | 244   | 5,601     |

The containment fix costs 137 matches, and they are mostly botanical part and
extract variants that were arguably right ("anise seed" to "anise seed extract").
Enabling single-word repair gains 75 spelling repairs but also lets "bearberry
extract" reach "barberry extract" and "nicotinic acid" reach "nicotinuric acid",
which are different substances. No similarity threshold separates the good pairs
from the bad ones: bearberry/barberry scores 0.970 and ginko/ginkgo 0.976, while
nicotinic/nicotinuric scores 0.933, the same as anethol/anethole.

So the open question is not "is repair useful" but "which rung may carry an
irregular spelling". The proposal is that similarity may never be the only
reason a token resolves: legitimate spelling variants go into the written
SYNONYMS table, where a person sees each one, and the containment rung keeps
legitimate botanical part names by allowing a candidate that is the query plus
qualifier words only, which is narrower than today's stem containment and wider
than what shipped in patch 0009.

Until that is measured, patch 0009's resolver change is not recommended as is.

## 9. The drug-variant queue, worked on 16 December 2026

678 tokens were classified drug-like. 85 are approved and written into
APPROVED_DRUG_VARIANTS: the same letters after spacing and hyphenation, a plural,
or a documented pharmacopoeial name pair (mesalazine/mesalamine,
drotaverine/drotaverin, liquorice/licorice, d-panthenol/dexpanthenol). 593 are
refused, each with the nearest RxNorm ingredient and the distance recorded, so a
person has the candidate in front of them.

Why the refusals are the majority: one letter from a drug name is not evidence.
"vitamine" is not vitamin E, "proteins" is not protein S, "dapoxetine" is not
duloxetine, "calcipotriol" is not calcitriol, "flucloxacillin" is not finafloxacin.
A rule that squashes spacing cannot tell those apart, so the rule requires a
documented pair and everything else waits for a person.

Yield, measured: products with at least one ingredient link 20,972 to 21,052,
products with a complete identity 15,020 to 15,175, products with text and no link
3,717 to 3,637. 155 complete identities for no money and no permission.

## 10. How much of the unmatched set is debris

Of the 2,490 unclassified tokens, 309 (12.4 percent) name nothing at all: "1 dose
contains", "000 cfu", "1cap", "19 vitamins and minerals". That is far short of the
95 percent guess, and the rest are mostly phrases that carry a substance word
somewhere. At product level the effect is larger than at token level: of the 2,097
products whose text mapped to nothing, 1,022 name no substance at all.

The split of the 5,025 products with no ingredient id, which is what coverage now
records: 2,928 no composition text, 1,022 name no substance, 451 botanical, 242
drug, 381 unclassified. The number to read is 1,074 substances not resolved, and
242 of those are drugs.

## Spelling variants: one rule, and the three it rejected

The catalogue spells many drugs the way the Egyptian market spells them:
terazocin, biperidene, digoxine, pramipexol, melatonine. Similarity may not
resolve them (see above), so each one is a written line. A line is only added
when the two names are provably the same name:

- the first six characters are identical;
- the lengths differ by at most two;
- the numbers are the same;
- the pair is not on the element-against-compound list.

118 variants met the rule and were added; 203 in total now carry a written
variant, and 475 remain refused with their nearest candidate and distance on the
line. The rule unblocks 66 of the 218 products that were blocked only by a
drug-shaped token. The other 152 are not spelling problems; most name real drugs
the index does not hold.

Three rules were written, tested against the catalogue and rejected, because each
one approved a pair that is not the same substance:

- **a shared five-character prefix.** It approved dapoxetine as duloxetine. Both
  are real drugs and they are not interchangeable.
- **a shared stem, numbers ignored.** It approved benzophenone-3 as
  benzophenone-2, and polyquaternium-67 as polyquaternium-37. A number in a
  chemical name is part of the name.
- **a shared stem, element against compound.** It approved silicone as silicon
  and fluoride as fluorine. An element, its ion and its polymer are three
  different substances.

`tools/catalog-egypt/tests/test_stem_variants.py` pins all four refusals and
checks the shipped table against its own rule, so a line added without meeting it
fails before it reaches a screen.

## What the three leftover buckets turned out to be

The split reported on 16 December (2,928 no composition text, 1,022 names no
substance, 451 botanical, 242 drug, 381 unclassified) was counted at an earlier
resolver state. Re-counted after the variant approvals it reads 2,928, 1,022, 383,
218, 374. Two of the labels are wrong, and saying so is the useful part:

- **The 383 "botanical" products are mostly not botanical.** Of the 60 commonest
  tokens in that bucket, GBIF recognises 8 as taxon names. The rest are ordinary
  drug and excipient phrases: mefenamic acid, strontium ranelate, sodium
  picosulphate, flupentixol decanoate, dimetindene maleate, purified water,
  haemodialysis solution. A botanical vocabulary would address about an eighth of
  the bucket, so it is not the fix and it was not bought.
- **The 374 "unclassified" products are abbreviated composition phrases.** "1 dose
  contains", "6 strains of probiotic 5 billion cfu", "cmc 0.5%+sh 0.1%+glycerol
  0.9%". Breaking those tokens into words and matching each word recovers 33 of
  the 374, and several of those are partial identities: "citrate" out of
  "mg citrate" is magnesium citrate minus its cation. A partial identity on a
  dispensing screen is worse than a blank, so the word pass was measured and not
  shipped.
- **The 218 drug products are blocked by 69 distinct tokens**, and 51 of those
  tokens name real drugs the index does not hold: dapoxetine, mirogabalin,
  favipiravir, tiemonium, tirazepatide.

## The cause the three share

The ingredient index is RxNorm ingredient concepts, which are American names. The
catalogue is Egyptian: it says paracetamol where the index says acetaminophen, and
it carries drugs the American market never approved (dapoxetine, mirogabalin) or
sells under another name (mefenamic acid, flupentixol, strontium ranelate). No
spelling rule can resolve a name the index does not contain, and widening the
index is a sourcing decision, not a code change. That is why the 2,928 with no
composition text and the 51 unindexed drug tokens are left where they are until
the source route is settled.

## The index was too narrow, and the committed coverage.json is not comparable

Measured on 16 December 2026, after 0014.

**The vocabulary.** The resolver loaded only RxNorm ingredient concepts (tty IN,
14,732 names). Precise ingredients (tty PIN, 3,698) and multiple ingredients (tty
MIN, 3,849) were left out, and the catalogue names many substances that live only
in PIN: lactic acid, glycolic acid, stearic acid, thioctic acid, fusidic acid,
candesartan cilexetil, ketorolac tromethamine, sodium valproate, calcium
pantothenate. Loading IN and PIN together resolves 110 tokens and 902 product
mentions that the IN-only index missed. MIN is deliberately excluded: its names
are combinations ("diosmin / hesperidin"), and a combination mapped to a single
ingredient id is a partial identity on a dispensing screen. It carried two tokens
in the whole catalogue, so nothing is lost.

**Form words.** A trailing counter-ion or hydration word may be dropped only when
what remains matches a name exactly, and only one word at a time: repeated
stripping empties a name whose every word is on the list, which is how "sodium
chloride" became the empty string. Two names resolve this way (tiemonium
methylsulphate, sodium chloride anhydrous). The same rule refuses two, recorded in
`catalog/review/matcher-refusals.jsonl`:

- "omeprazole sodium bicarbonate" would become "omeprazole sodium", dropping a
  real active ingredient.
- "vitamin b6 - magnesium" would become "vitamin B6", dropping magnesium.
- "copper0" is refused because a digit joined to the word is a strength fragment,
  not a number token.

**Nine documented synonyms.** RxNorm's own name lookup maps these spellings to a
name it holds, so each is a documented equivalence and not a spelling guess; the
RxCUI is on the line in `APPROVED_RXNORM_SYNONYMS`: benzatropine, busulphan,
polyvidone, sulphadiazine, flurouracil, aciclovir, fampridine (to dalfampridine),
povidone k30, hepatitis b immunoglobulin.

**The numbers, and which baseline they belong to.** Measured with the same build
and the same remote cache on both sides:

| build            | complete | some  | any    | unmapped | no text |
| ---------------- | -------- | ----- | ------ | -------- | ------- |
| 0014             | 17,172   | 4,844 | 22,016 | 2,673    | 2,928   |
| with this change | 17,290   | 4,814 | 22,104 | 2,585    | 2,928   |

Complete rises by 118 and any-link by 88; the extra 30 are products that already
had one ingredient and gained their last one. Measured offline, without the RxNav
confirmation stage, the same change is worth 452 complete identities, because the
remote stage had already caught most of the PIN concepts. Both figures are true
and they answer different questions, which is why the baseline is named on every
line here.

**The committed coverage.json cannot be reproduced from this tree.** It reports
17,993 complete and 22,592 any-link, and its method table counts 350 fuzzy
matches plus three methods that no code in this tree produces: market_spelling
275, compact_form 164, component 104. Its RxNav cache was also deeper than any
run made here. Two consequences a reader needs:

1. A post-0011 build must report fewer matches than that file, because 0011
   forbids the fuzzy rung. The fall is the rule working. Compare post-0011
   numbers against a post-0011 build only.
2. Whoever owns the build pipeline should regenerate coverage.json from the tree
   it ships in, or find the resolver that produced it, before anyone quotes
   65.2 percent.
