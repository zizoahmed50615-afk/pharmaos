---
name: grilling
description: >-
  Use when a decision, a plan or a screen needs its open questions settled before work starts. Asks
  the whole frontier of questions in one round, each with a recommended answer, looks up every fact
  itself, and takes the technical decisions under the owner's standing delegation instead of parking
  the work on a question.
license: MIT
---

# Grilling

An interview that sharpens a decision before anything is built. You ask; the owner answers once, in
one round; the frontier moves outward until nothing is left to ask.

## When this is the right tool

- A plan or a screen where several decisions hang off each other and the order matters.
- A request that is clear in its goal and silent on the choices that decide whether it lands.
- A lane that has found a conflict between two rules and cannot tell which one the owner means.

Not for: a request whose path is already settled (build it, say what you did), a fact you can look
up (look it up), or a question the owner has already answered in the record (quote the answer and
go).

## The tree, and the frontier

Map the decision as a **design tree**: every decision branches into the ones that hang off it. The
**frontier** is every question whose prerequisites are already settled - the ones you can ask now
without guessing at an answer you have not heard.

Ask the whole frontier in one round. Number each question, and put your recommended answer under
it, because a question without a recommendation makes the owner do your work:

```
Q1 - <question title>: <the question, with the options that are actually available>
   -> <your recommended answer, and the one line of reason>

Q2 - ...
   -> ...
```

Word each question so that "yes" accepts the recommendation. One round is one message: a frontier
asked one question at a time is the same interview spread over an evening.

After the answers, recompute the frontier: settled decisions unblock the questions that depended on
them, and the next round is what is left. A question whose answer depends on one still open belongs
to a later round, not this one.

## Facts are yours; decisions are the owner's

Look up everything you can. The repository, the gate register, the plan, the observations, the
tools - if a fact exists somewhere you can read, reading it is your job and asking for it is a
defect. A question to the owner that you could have answered yourself costs them attention and
returns nothing.

What only the owner can answer: his identity, his accounts, his money, and a product rule he owns.
Those are the questions the rounds are for.

## The owner's rule, which overrides the source this skill came from

This skill was adapted from one whose ending is "do not act until the user confirms". That ending is
not ours. The owner's standing instruction is that technical decisions are taken for him by the
long-term-best rule, reported with their reason, and not parked on a question
(`knowledge/preferences/instinct/focus-and-delegation.md`, 15 Dec 2026 and since).

So a round is not a gate in front of the work. It is how the work finds out what it does not know:

- A question the owner must answer: ask it, and carry on with everything that does not depend on it.
- A decision inside your lane: take it. Record it as
  `Ruling: <what you decided> - <why> - <what it costs if wrong>` and report it with the result.
- Never fill a decision he owns with a guess, and never stall the rest of the work waiting for one
  answer you already know how to ask for.

## Done

The frontier is empty: every branch visited, every fact looked up, nothing silently assumed. Then
say what was decided and by whom - his answers as his, your rulings as yours with their cost if
wrong - and continue. A grilling that ends with the work unstarted has failed at the second thing
this skill is for.

## Provenance

Adapted from `grilling` in https://github.com/mattpocock/skills (MIT), which the owner asked for on
30 Dec 2026. The tree, the frontier, the recommended-answer-per-question format and "facts are
yours" are that skill's. The ending is not: the source requires explicit confirmation before acting,
and this repository runs on the owner's standing delegation instead. Adopted by the owner's decision
on 30 Dec 2026; `docs/agent-skills-review.md` records what was taken and what was left.
