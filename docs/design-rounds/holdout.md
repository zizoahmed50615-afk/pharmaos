# The holdout, and what its separation is worth

Every screen in this product is accepted at 9 or more out of 10 from every independent judge under
the Hill Climb (`docs/design-contract.md`). That number is evidence only if the agent that changes
the screen cannot read the cases it is judged by. Until 30 December 2026 the cases sat in this tree
at `skills/design-hillclimb/evals`, so any agent that could clone the tree could read them, and a
9/10 measured that way was evidence that the agent had read the answer.

## Where the cases are now

In a private repository of its own under the owner's account: `zizoahmed50615-afk/pharmaos-design-holdout`.
The name is written down rather than hidden, because the shared token below means it is not a secret
worth keeping. It holds eight cases written for this separation, none of which has ever existed in
this tree, plus the judge protocol, a results schema and an integrity manifest. Its README says what
the repository is; `BURNED.md` there lists the six cases that were in this tree and may never score
again.

## The three legs, and nothing more

1. **A separate repository**, which a build step does not have in its working tree.
2. **`check:holdout`** in this tree, which fails on the PATH - the namespace the cases lived in, and
   the burned case names as a path segment anywhere - so a case put back, or filed under another
   directory, trips it on the commit that does it. A renamed copy inside the namespace trips it too,
   because the rule is the directory and not the file name.
3. **A judge that is a different agent** from the builder. The builder receives a score and findings
   written in its own words; it never receives a prompt, a fixture or a grader.

## The limit, stated plainly

One GitHub token is shared by the agents that write this tree and the agent that judges. The token
that lets a builder push also lets it clone the private repository, so **permissions do not separate
them and this document does not claim they do**. The separation is the three legs above. What
`check:holdout` cannot see is written in its own header and in its register row: a case copied to a
path that is neither the namespace nor named after a burned case is invisible to it.

## Why the burned cases stay in the public history

Rewriting this repository's history would invalidate every sha recorded in `gate-verdicts` and in
the register. The audit trail is worth more than the secrecy of a retired case, so the six cases
remain readable in `git log -p` and are replaced rather than hidden: new cases are authored in the
private repository, and a case that has been in this tree is never used to score again.
