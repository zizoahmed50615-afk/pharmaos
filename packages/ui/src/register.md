# One register across the product: MSA

Every sentence the product says to a pharmacist is written in Modern Standard Arabic. The interface
is Arabic-first, and a product that changes voice between screens reads as though two different
companies wrote it.

Checked by `tools/design-rules/check-register.mjs` over `apps/web/src/lib/i18n.ts`, with a ratchet
that records the sentences that have not been rewritten yet.

## The incident

On 2026-12-18 the check's first run found 46 sentences in Egyptian colloquial Arabic, and the
distribution was the finding rather than the count: pos 15, the stock-opening screen 14, the cashier's
end-of-day 5, inventory 4, plus nine singles across errors, returns, exchange, alerts and the owner
account.

Four of the most-used screens were written in one voice and the rest of the product in another. That
is invisible sentence by sentence and obvious the moment someone moves from the till to the reports -
and it is the same class of defect as a hard-coded colour: a decision taken locally that the system
should have taken once.

## The rule

A sentence whose form cannot appear in correct MSA is a finding:

- the Egyptian particles: مش، مفيش، ده، دي، دول، اللي، كده، خلاص، أوي، لسه، بتاع، عشان، دلوقتي،
  برضه، تاني، كمان، طب
- the Egyptian verb prefixes: بـ + imperfect (بيتسجل، بيقدر) and the future هـ + imperfect
  (هيتسجل، هيعود)

The rewrite is a register change, never a meaning change. Two constraints that came out of the first
batch:

- **A teaching sentence keeps its distinction.** "الفرع ده مش مسجّل عليه رصيد افتتاحي. ده مش صفر" exists
  to teach the difference between _not recorded_ and _zero_. The MSA version has to carry that
  distinction just as plainly, even if it gets longer.
- **A warning stays short.** MSA has a habit of growing. A warning that grew is a warning nobody
  reads, so a refusal or a warning is the shortest sentence on the screen, not the most formal.

Punctuation is part of the voice: on the POS screen, 83 of the 102 sentences of four words or more
end without a full stop, so a register fix does not add one. Labels and field names never take one.

## The counter-example, which is why the rule is safe to apply

**«كود» is an identifier - a device, a branch, an activity, a shelf, a barcode. «رمز» is a one-time or
secret code.**

A branch code from ETA is neither secret nor one-time, so «رمز الفرع» is wrong, and so is «رمز النشاط».
Meanwhile the product already says «رمز التحقق» and «رمز الاقتران» for an OTP, so the TOTP hint says
«الرمز» and the hardware-id label says «كود الجهاز». That is a distinction, not an inconsistency.

A rule without its counter-example is a rule that will be over-applied, and a reviewer "fixing"
«كود الفرع» to «رمز الفرع» would make the product worse while believing they are applying a standard.

## What does not count, and why each is decided rather than forgotten

- **MSA look-alikes.** «تبقى محفوظة», «كما هي», «يبقى القرار للصيدلي», «بيانات», «هيئة», «بينما»,
  «يمكن بيعها اليوم», «غياب التنبيه لا يعني السلامة»: correct MSA that a naive list reports. Each one
  is a self-test case in the negative direction.
- **The English block.** `i18n.ts` carries en-GB values beside the Arabic; only Arabic strings are read.

## Three things every Arabic check in this product will hit

1. **`\b` does not work.** JavaScript's word boundary is defined on `[A-Za-z0-9_]`, so `\bمش\b` never
   matches anything. Anchor with an explicit Arabic letter class, or the check silently reports zero.
2. **Diacritics break a boundary test.** «تُطبَّق» fired the «طب» marker because the damma between ت and
   ط is not a letter. Combining marks (U+064B–U+0652), the superscript alef and the tatweel have to
   count as part of the word.
3. **A prefix marker needs a noun whitelist.** «بيعها» (it can be sold) fired the «بي» verb prefix
   because بيع is a noun. Strip a pronoun suffix, then check the stem against the MSA nouns that begin
   with the same letters.

## The ratchet

`register.ratchet.json` records the keys still in the wrong register. A new one fails the gate; a
rewritten one lowers the ratchet in the same commit. The check cannot be green until the last screen
is rewritten, and it should not be: the backlog is named in a file instead of hidden.
