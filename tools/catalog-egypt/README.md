# tools/catalog-egypt — rebuilding the Egyptian catalogue

Four scripts, in order. Each one caches its work so a run can be resumed.

```
python3 fetch_rxnorm_ingredients.py --out rx_in.json          # RxNorm IN vocabulary (14,732 concepts)
python3 identity.py --source-csv <eg_drugs.csv> --rx-in rx_in.json \
    --out-tokens token_matches.json --out-unmatched unmatched.json
python3 resolve_ingredients.py --tokens unmatched.json --cache remote_cache.json   # RxNav, resumable
python3 build_catalogue.py --source-csv <eg_drugs.csv> --rx-in rx_in.json \
    --token-matches token_matches.json --remote-cache remote_cache.json \
    --out ../../catalog --seed-csv ../../catalog/import/egyptian-catalogue-seed.csv
```

## What each step does

1. **Vocabulary.** Pulls RxNorm ingredient concepts (`tty=IN`) from the public RxNav
   API. Public domain, no UMLS licence needed for this subset; NLM asks for the
   acknowledgement that the About page now carries.
2. **Offline matching.** Exact name, salt/pack stripping, INN↔USAN synonyms,
   whole-word containment, and digit-safe spelling repair. Writes a token → concept
   map with a confidence and a method per token.
3. **Remote matching.** For tokens the offline vocabulary missed, asks RxNav's
   `approximateTerm`, then confirms the concept's type and follows salt (PIN/MIN)
   concepts to their parent ingredient. Only exact or whole-word containment matches
   are accepted. Roughly 1,000 tokens, about 40 seconds at 8 workers.
4. **Build.** Emits the runtime identity map, the ingredient spine, the seed CSV,
   the coverage report, and optionally the 18-column import workbook.

## Rules the code keeps

- A mapping is never written as `reviewed`; `reviewed` is always `false` and the
  confidence and method travel with the record.
- A spelling repair may not change digits or the head noun: `vitamin b1` must not
  become vitamin B12, `snake oil` must not become an antivenin.
- Ambiguous containment (a token matching several ingredient names) is left
  unmapped rather than resolved by guesswork.
- Nothing is scraped from a source that forbids it. RxNav is a public API used at
  its documented rates; the EDA portal is not touched at all (see
  `docs/egyptian-catalogue-sources.md`).

## Refreshing

eg-drugs is updated upstream. Re-run steps 2–4 against the new CSV; step 3 only
needs re-running for tokens that are still unmatched, and step 1 only when the
RxNorm vocabulary should be refreshed (monthly).
