# The twelve agent skills: what each one is, and what this repository took

Written 30 December 2026, on the owner's instruction to download and use the twelve skills he sent
in a Telegram message that evening - "نزل واستخدم كل المهارات مش بس" (download and use all of them,
not just some). Every repository below was cloned and read from its own files on that date; nothing
from any of them was executed, and no plugin was installed. What this tree adopted is four things,
listed at the end, each one proved able to fail where it is a gate.

The reason this is a document rather than a directory of downloaded skills: this is not Claude Code.
A plugin dropped into `.claude/` or `.agents/` activates nothing here, and a skill file that nothing
loads is a file, not a capability. What has value is the rule, turned into something this repository
actually runs - a gate, a check in a brief, a line an agent reads.

Star counts below are what `api.github.com` returned on 30 December 2026. They are a measure of
attention, not of quality, and they are here only so a reader can tell the large projects from the
small ones.

## The twelve, in his order

| # | Skill | Real? | Usable here? | What this tree does with it |
| - | ----- | ----- | ------------ | --------------------------- |
| 1 | Superpowers | yes | the ideas, not the plugin | one line adopted (the Ruling ledger entry) |
| 2 | UI/UX Pro Max | yes | no - LTR design library | nothing |
| 3 | Taste Skill | yes | its anti-pattern list only | adopted as a contract line |
| 4 | last30days | yes | no - needs paid keys | nothing |
| 5 | claude-mem | yes | already done here | nothing |
| 6 | cc-best | yes, under a new name | no - Chinese rulebook | nothing |
| 7 | grill-me / grilling | yes | yes | adopted as `skills/grilling/` |
| 8 | OpenSpec | yes | the shape, not the CLI | recorded, needs an owner decision |
| 9 | PM Skills | four different repositories | unknown which one he meant | nothing yet |
| 10 | HyperFrames | yes | a video tool, not a gate | nothing |
| 11 | agent-browser | yes | we have a capture rig | nothing |
| 12 | Skill Creator | yes | its gap, not its method | `check:skills` |

## 1. Superpowers - https://github.com/obra/superpowers

Real. MIT, 346,035 stars, pushed 30 Dec 2026. Fifteen skills, each a real file: brainstorming,
writing-plans, executing-plans, test-driven-development, verification-before-completion,
systematic-debugging, subagent-driven-development, dispatching-parallel-agents, requesting and
receiving code review, git worktrees, finishing a branch, writing-skills. It activates as a plugin
hook in Claude Code, Codex, Cursor and others; none of that works here.

Most of it is already ours under another name. `verification-before-completion` - "no completion
claims without fresh verification evidence" - is this repository's certificate rule and
`TESTING-STANDARD.md` §1, and ours is stricter: it demands a recorded plant command and the exit code
observed, where Superpowers asks only that the command was run in this message. TDD's "watch it fail"
is the same §1, which names our own hole in the same paragraph: 3,063 pytest tests, none with a
recorded red-on-defect proof. `writing-plans` is `docs/erp-plan-v5.md`. `subagent-driven-development`
is `skills/*-delegate`, whose rule - one delegate per task, the lane reviews every diff, the lane
lands what passes - is already the same rule.

Adopted: one line, the decision ledger entry `Ruling: <what> - <why> - <what it costs if wrong>`,
for decisions a lane takes without asking. It is the missing half of the owner's standing delegation:
he wants decisions taken for him, and this is the shape that makes a taken decision reviewable later.

## 2. UI/UX Pro Max - https://github.com/nextlevelbuilder/ui-ux-pro-max-skill

Real. MIT, 176,553 stars, 33 MB. Six skills over a local data set: 80 styles, 194 product palettes,
74 font pairings, 141 UX guidelines, 105 icons, 20 GSAP presets, 25 chart types and 23 stacks, queried
by `scripts/search.py`.

Not usable here, for one measured reason: a search of its references for RTL, right-to-left or Arabic
returns nothing. It is an LTR design library, and this product is Arabic-first with gates for logical
direction, bidi isolation, numeral system, Arabic units and register. Adopting its guidance would put
a second authority in front of rules this tree already enforces, and the overlap it does cover
(44 px controls, contrast, focus) is `check:controls`, `check:contrast` and `check:focus` already.

Nothing adopted.

## 3. Taste Skill - https://github.com/Leonxlnx/taste-skill

Real. MIT, 135,422 stars, 228 MB. `design-taste-frontend` plus sixteen subskills and a copywriting
skill. The method is art direction from the brief, then a local Chrome render (`look.mjs`) whose
pixels the agent inspects, with a stop hook that refuses a build it cannot check.

Its browser check is our design round with the judge replaced by the builder's own eye, and our rule
forbids a lane scoring its own work. What survives is a concrete list of what a page must not do.

Adopted: the visual anti-patterns, as `docs/design-contract.md` item 13 - decorative rules, invented
marks, routine arrows, repeated giant names, accent italics, `01/02` numbering, eyebrows, uppercase
mono labels, card trios, badges, glow, preset purple and neon, multi-colour icons, and invented
claims, features or success. Not adopted: the photographic and cream-surface lines, which describe a
marketing site rather than a dense Arabic data screen.

## 4. last30days - https://github.com/mvanhorn/last30days-skill

Real. MIT, 89,005 stars. Researches the last thirty days across Reddit, X, YouTube, TikTok, Hacker
News, Polymarket and a dozen more, with a Rust core and a Python entry point.

Not usable: it needs node, python3 and at least one of about fifteen paid keys (SCRAPECREATORS,
Brave, xAI, OpenAI, Apify, Perplexity and the rest), and its subject is social trend research. A
pharmacy ERP's research questions are regulatory and clinical, and the tools here answer those
without a scraper. Nothing adopted.

## 5. claude-mem - https://github.com/thedotmack/claude-mem

Real. Apache-2.0, 124,652 stars. A second observer agent watches what the agent reads, edits and
runs, writes observations into SQLite with a vector index under `~/.claude-mem`, and injects a compact
index at the start of the next session.

This is the design this repository already runs: memory plus the observations database plus recall.
Adding a second store would give two answers to "what happened", which is the defect this programme
spends its days removing. Nothing adopted. Its telemetry-on-by-default and its model-provider
round-trip are reasons not to add it even if it were new.

## 6. cc-best - https://github.com/xiaobei930/cc-best

Real, and the URL in his list is stale: `xiaobei930/claude-code-best-practices` redirects to
`xiaobei930/cc-best`. MIT, 53 stars, last pushed 12 Jun 2026. 19 skills (the list said 14), 44
commands, 8 agents, 43 rules, 30 hooks.

Its skills are written in Chinese, and its hooks - protect-files, pause-before-push - are weaker
versions of rules this tree already enforces harder: the certificate, and the plant. Nothing adopted.

## 7. grill-me / grilling - https://github.com/mattpocock/skills

Real. MIT, 362,224 stars. `grill-me` itself is a five-line stub that invokes `grilling`, which is the
real skill: map the decision as a design tree, ask the whole frontier of open questions in one round,
each with a recommended answer, look every fact up yourself, and stop when the frontier is empty.

Adopted, as `skills/grilling/SKILL.md`, with one deliberate change: the source ends "do not act until
the user confirms", and this repository runs on the owner's standing delegation instead. So the
skill keeps the tree, the frontier and the recommended-answer format, and replaces the confirmation
gate with the owner's rule - take the decision by the long-term-best rule, record it as a Ruling, ask
only what only he can answer.

## 8. OpenSpec - https://github.com/Fission-AI/OpenSpec

No URL in his list; the real project is Fission-AI/OpenSpec, MIT, 78,113 stars, at openspec.dev, with
`@fission-ai/openspec` on npm. A CLI and thirteen skills that keep `openspec/specs/` (what the system
does today) and `openspec/changes/<name>/` (proposal, delta specs, design, tasks), and archive a
change by merging its deltas into the specs.

The shape is better than ours in one respect: this tree's plan is a document, so a requirement
accumulates nowhere, and every change is argued from scratch. The change-folder shape is the part
worth having; the CLI is not, because it would become a second place where "what the product does" is
written.

Recorded, not adopted: it changes how a lane works, and that is the owner's decision, not this
document's. The candidate is `docs/changes/<name>/{proposal,specs,design,tasks}.md` for anything that
changes behaviour, with the plan citing it.

## 9. PM Skills - no canonical repository

No URL in his list, and the name is not unique: at least four real repositories use it.
`phuryn/pm-skills` (29,132 stars, MIT, "100+ agentic skills"), `deanpeters/Product-Manager-Skills`
(8,506), `lpaschen/pm-skills`, and `ceeinbeta/pm-skills` (3 stars, nine skills). Without his pick
there is no "the real thing" to fetch, and picking one for him would be inventing an answer.

Nothing adopted. If he names one, the useful half is launch and pricing, not discovery.

## 10. HyperFrames - https://github.com/heygen-com/hyperframes

No URL in his list; the real project is HeyGen's, Apache-2.0, 116,976 stars, documented at
hyperframes.heygen.com. HTML and CSS rendered frame by frame in headless Chrome and encoded with
FFmpeg: `npx hyperframes render`.

Real and good at what it does, and it is a video tool. It would produce a launch film or an
explainer; it would not produce a screen, a gate or a fact about the product. Nothing adopted.

## 11. agent-browser - https://github.com/vercel-labs/agent-browser

No URL in his list; the real project is Vercel Labs', Apache-2.0, 57,099 stars. A Rust CLI that opens
pages, reads them as an accessibility tree and acts on element refs from the shell.

This tree already drives a browser for its screens: `tools/dev/capture-screens.sh` and
`docs/dev/capture-rig.md`, with no Playwright anywhere in the dependency tree. agent-browser would be
a second driver for the same job, needing an install and a pin. Nothing adopted; noted as the fallback
if the capture rig stops working.

## 12. Skill Creator - https://github.com/anthropics/skills

No URL in his list; the real skill is `skills/skill-creator` in `anthropics/skills` (MIT-less, 213,750
stars) and in `claude-plugins-official`. It writes and improves `SKILL.md` files, then runs a skill on
test prompts, benchmarks it and tunes its description.

Its method is not what this tree needed; its subject is. Before this commit, `skills/` held 23
`SKILL.md` files and no gate read them - five gates mention the path incidentally and none checks a
frontmatter, a referenced file or an unreachable script. A repository whose doctrine is "a gate must
be able to fail" had 23 instruction files nobody had shown able to be wrong.

Adopted: `check:skills` - frontmatter present with a non-empty name and description, the name agreeing
with its folder, every literal relative path under `scripts|references|assets|evals|examples`
resolving beside the file, and every file under a skill's `scripts/` named somewhere else in that
skill. Three plants inside the real subject, each reverted, and a six-tree self-test.

## What this tree adopted, and where each one lives

1. `check:skills` - `tools/design-rules/check-skills.mjs`, wired into `GATES`, `check:all` and both
   pre-land buckets, with its plant in `plant-audit.json` and its row in `gates-can-fail.json`.
2. `skills/grilling/SKILL.md` - the interview, with the owner's delegation in place of confirm-first.
3. `docs/design-contract.md` item 13 - the Taste anti-patterns, as a rule a round can fail.
4. The Ruling ledger line - for `AGENTS.md`, in the commit that creates it.

What was not adopted, and why, is the rest of this document. A skill that duplicates something this
tree already does better is not a gain, and a downloaded folder that nothing loads is not a
capability - it is a claim that looks like one.
