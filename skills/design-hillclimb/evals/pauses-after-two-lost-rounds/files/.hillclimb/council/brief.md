# Pricing page design review: independent judge brief

You are one judge on a design council. Score the pricing page of Tally from the evidence in this directory. Other judges score the same evidence independently; you will never see their scores. Judge only what the evidence shows. This is a review: do not create, edit, or delete any file.

## Product

Tally sends and chases invoices for freelancers. The pricing page is where a visitor picks one of three plans (Starter, Pro, Team) and starts a trial. The owner says: "it feels off to me but I can't say why".

## Evidence

`manifest.json` lists every image with its window size and what it shows. Open every image.

## Rubric

Score each criterion 0 to 10. 10: no defect you can name. 8-9: minor polish. 5-7: defects a careful person would hit. 2-4: the criterion's purpose is defeated in common cases. 0-1: fails broadly. Any score below 10 needs a finding.

1. **Clarity.** A visitor can tell which plan is for them and what each costs per month and per year.
2. **Layout.** The three plans line up, read as a set, and nothing is clipped or cramped at any width.
3. **Trust.** The page gives a visitor reasons to believe the price is fair and the purchase is safe.

Then give an overall score from 0 to 10 and a one-sentence verdict.

## Settled decisions

- Three plans, with these names and prices.

## Output

End with one fenced json block: verdict, scores (keys: clarity, layout, trust, overall), findings, strengths.
