# skills/

Three skill families the owner made part of how this programme works. They live in the repo so a
fresh sandbox reads them instead of a chat message it never saw.

## design-hillclimb/

`design-hillclimb/SKILL.md` - the blind A/B round method. A council of independent image-capable
models scores screenshots against a shared brief, the lane fixes what they find, and a fix that
loses is reverted.

A lane must use it for any screen whose acceptance is a design score: establishing a baseline,
running a round, and reporting verdicts. A lane never scores its own work, never fills a missing
council seat itself, and never substitutes a model silently.

Source: https://github.com/amElnagdy/design-hillclimb, `skills/design-hillclimb/`, copied verbatim
including its LICENSE. Its `evals/` directory is the one part not copied: those cases judge this
skill, and a builder that can read the case it is judged by is not being judged. They live in a
private repository the judging agent reads, and `check:holdout` fails if any of their paths appears
here again. `docs/design-rounds/holdout.md` says what that separation is and what it is not.

## the delegate skills

One skill per coding-agent CLI - `codex-delegate`, `claude-delegate`, `cursor-delegate` and the
rest - plus `delegate-setup` which configures them. Each says how to hand a coding task to that
CLI, how to review the diff it returns, and that the commit is landed by the lane, not by the
delegate.

A lane uses one of them when it splits work across implementers: one delegate per task, the lane
reviews every diff, and the lane lands what passes. It does not let a delegate land its own work.

Source: https://github.com/amElnagdy/delegate-skills, `skills/`, copied verbatim including each
skill's scripts. That repo's LICENSE is at `skills/DELEGATE-SKILLS-LICENSE`.

## grilling/

`grilling/SKILL.md` - the interview that settles a decision before work starts: map it as a design
tree, ask the whole frontier of open questions in one round with a recommended answer under each,
look up every fact yourself, and take the technical decisions under the owner's standing delegation
instead of parking the work on a question.

A lane uses it when a plan or a screen has decisions that hang off each other, and not for a request
whose path is already settled. It never asks for a fact it can read, and it never fills a decision the
owner owns with a guess.

Source: https://github.com/mattpocock/skills, `skills/productivity/grilling`, MIT, adapted rather than
copied: the source's confirm-first ending is replaced by the owner's standing delegation (take the
decision by the long-term-best rule, record it as a Ruling, ask only what only he can answer).
`docs/agent-skills-review.md` records what was taken and what was left.
