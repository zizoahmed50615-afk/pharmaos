# Setting up a working tree as an agent

A task agent starts with an empty sandbox. The repository is not there, and a search of the machine
will not find it: the clone you are working in was made by whoever ran before you, in that agent's
own sandbox. This is the recipe, so nobody spends their first ten minutes failing to find the code.

## The two boxes

- **The tools box** is the only place `tools` commands run. It has `/memory/`, `jq`, `rg` and the
  `tools` CLI, and it has no network except through `tools` itself.
- **The workspace box** has `/downloads/`, node, npm, git, and the pip packages. It has no `tools`
  CLI and no `/memory/`.

Every file path a `tools` command takes or prints (`--file-path`, `--attachments`, a saved download)
is read in the **workspace** box. A file written in the tools box reaches the workspace box only
through `tools workspace put --path FILE`.

## Clone

The repository is **public, by the owner's decision** (25 December 2026). Reading it needs no
credentials at all - `git clone --depth 1 https://github.com/zizoahmed50615-afk/pharmaos.git /tmp/work`
is the whole of it - and an agent that reports it cannot read the code because it has no token is
reporting a problem that does not exist. This is not a leak and not a mistake: he chose it, and a
later reader who finds the source of a pharmacy system on the public internet should check this
paragraph before raising it.

Writing is the part that needs the push token, and only writing does:

1. In the tools box, get the token path:
   `tools vault write-file --name 'GitHub - PharmaOS push token' --key password --return-channel app_chat`
2. In the workspace box, write an askpass script that prints it:
   ```sh
   cat > /tmp/askpass.sh <<'SH'
   #!/bin/sh
   cat <the path the vault returned>
   SH
   chmod +x /tmp/askpass.sh
   ```
3. Clone with the askpass in place - this clone is the one that will push - and set the identity for
   commits:
   ```sh
   GIT_ASKPASS=/tmp/askpass.sh GIT_TERMINAL_PROMPT=0 \
     git clone https://github.com/zizoahmed50615-afk/pharmaos.git /tmp/work
   cd /tmp/work
   git config user.name  'Mostafa'
   git config user.email 'mi9092921-alt@users.noreply.github.com'
   ```
4. Push the same way:
   `GIT_ASKPASS=/tmp/askpass.sh GIT_TERMINAL_PROMPT=0 git push origin <branch>`

   A branch is temporary. It lands through the release queue and is deleted as part of landing, so
   `main` stays the only branch that persists. Never push to `pharmaos-platform`: it is closed, and
   nothing that lands there is read by anyone.

## Read the skills before you start

`skills/` at the repo root carries the two skill families this programme runs on: `design-hillclimb`
(the blind council round method for any screen judged on a design score) and the `*-delegate`
skills (how to hand work to a coding-agent CLI and review what comes back). Read the one your task
names before you start; `skills/README.md` says which applies when.

## What the clone cannot do

`node_modules` is not installed, so **`tsc`, `eslint` and `vitest` do not run**. That means six of the
gates in `apps/web/scripts/gate.mjs` cannot be run locally: typecheck, check:tokens, check:labels,
check:icons, lint and test. `apps/web/scripts/gate.mjs` documents what each one needs; the short
version is node_modules for four of them and a rendered harness bundle
(`node harness/render.mjs`) for the other two.

What does run, and should be run before every commit:

```sh
cd apps/web
npm run check:design     # the design gate: colour, raw values, type steps, accessible names
npm run check:colour     # a literal colour, against its ratchet
npm run check:direction  # a physical side in an RTL layout
npm run check:states     # a screen with no error state, or one empty state for two causes
npm run check:format     # a date or a number formatted at the call site
npm run check:bidi-isolation   # a number that reorders inside RTL text
npm run check:money      # a money value printed without its currency
npm run check:leading    # Arabic line-height below the legibility floor
npm run check:tables check:fields check:contrast
node scripts/check-i18n.mjs
```

Also available without node_modules, for a touched file: `npx --yes esbuild@0.24.0 <file>
--jsx=automatic --outfile=/dev/null` proves it parses, and `npx --yes prettier@3.4.2 --write <file>`
formats it.

## Reporting

State the gates by name, including the ones that did not run. "Eleven green, one red, six unseen" is a
report; "all gates green" from a clone that cannot run six of them is a claim about checks that never
executed. See the header of `apps/web/scripts/gate.mjs` for why that matters.
