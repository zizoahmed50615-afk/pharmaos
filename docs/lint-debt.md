# The lint debt, written down because it is now measured

On 1 January 2027 the ruff ratchet's population widened from `src tests ../../tools/catalog-egypt` to
`src tests scripts ../../tools/catalog-egypt`. Everything under `apps/api/scripts` had been outside every
lint gate: the generators that produce shipped artefacts, the checkers that guard migrations and models, and
the reader behind the API gate's freshness verdict. None of it was counted.

The ratchet was re-taken upward by exactly that population, and this file is the debt it revealed so that
the number is a record rather than a surprise in a diff.

| | findings | files |
| --- | ---: | ---: |
| before (src, tests, catalog-egypt) | 316 | 79 |
| after (adds apps/api/scripts) | 720 | 96 |
| the newly measured surface | 404 | 17 |

## Where the 404 sit

Measured with `ruff check scripts --statistics` from `apps/api`, in 20 files:

| rule | count | what it is |
| --- | ---: | --- |
| E501 | 363 | lines over 100 characters |
| S603 / S607 | 7 / 7 | `subprocess` calls: untrusted input and partial executable paths |
| UP017 | 4 | `datetime.timezone.utc` instead of `datetime.UTC` |
| S108 | 3 | hardcoded temporary file paths |
| S314 | 3 | XML parsing without a hardened parser |
| SIM102 | 3 | collapsible `if` |
| B023 | 2 | a function that uses a loop variable |
| C401 / F841 / I001 / B905 | 2 / 2 / 2 / 1 | a generator that should be a set, an unused variable, import order, `zip` without `strict` |

The concentration is worth naming: `gate_last_green.py` alone carries 225 of them, `check_models_match_migrations.py`
33, `export-cost-surfaces.py` and `rotate_licence_key.py` 18 each. Two of those are readers whose sentences
appear in a release record, which is why they were written the way they were - long lines that quote a
verdict in full. That is a reason to fix them deliberately, not a reason to keep them uncounted.

## The rule from here

**This ratchet only descends.** A change that adds a finding to a file in the population fails the gate; a
change that fixes one writes the new number in the same commit that fixed it. A new file under
`apps/api/scripts` arrives with its findings counted in the same commit - if it is clean, the total does not
move; if it is not, the total rises by a written reason, not by silence.

There is no schedule attached to this debt and nothing waits on it. It is development tooling, not product
code, and the 404 were invisible rather than absent before today. What changed is that they can now be
counted, and that a file cannot quietly go from 225 to 230.

## How to check this file is still true

    cd apps/api
    ./.venv/bin/python ../../tools/lint-rules/check_ruff.py --ratchet ../../tools/lint-rules/ruff.ratchet.json
    ./.venv/bin/ruff check scripts --statistics

The first prints the total against the ratchet and fails if any file is above its number. The second prints
the per-rule breakdown above. When the debt falls, both numbers move, and the commit that moves them says so.
