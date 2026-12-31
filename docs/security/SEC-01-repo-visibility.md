# SEC-01, the repository stays public: the decision, and what is actually published

## 1. The decision

The owner of the product decided the repository stays **public**.

His words, recorded in the Instinct memory file `knowledge/decisions/pharmaos-repo-stays-public.md`
against app-chat message `ingressevent-01MANFAZ1C12VBG2W0ZJABK8JA`, 25 December 2026, 04:09 EET:

> «سيبه عام لان الليمت الريبو العام غير محدود»
>
> [Leave it public, because the limit on a public repository is unlimited.]

He was answering whether to close the old repository. The same memory records that the assistant then
told him the *working* repository is public too, so the source of a paid product is readable by
anyone, and that he did not answer that point and the repository was left public as he said.

Provenance note, stated so a reader can weigh it: the quote above is read from the memory record of the
message, not from the channel message itself. The observation database query that would have returned
the original row timed out in this run, so **the original message was not re-read**. What is established
independently is the *state*: `GET /repos/zizoahmed50615-afk/pharmaos` returns `"private": false`, and
`/branches/main` returns `"protected": true`. The decision is his; its implementation is a fact.

## 2. What the decision implies

1. **The source of a paid product is readable by anyone, indefinitely.** Not "leakable", published.
   Every file at `c3a1108b` is served without authentication: the API source, the web source, the
   migrations, the licence CLI, the installer scripts and the full Egyptian catalogue.
2. **Closing it later cannot recall copies already taken.** A public repository can be cloned, forked
   and archived by anyone, and GitHub keeps its own copies of what was public. The roadmap says the
   same in V3-2 ("جعل المستودع خاصًا لا يسترجع أي نسخة سبق نسخها", making it private does not recall
   a copy already taken). A later switch to private changes the future, not the past.
3. **The published surface needs reviewing on its own terms**, because it is now a distribution
   channel: source, run logs, artifact lists, releases, tags, packages, and whatever the source tree
   carries that a competitor or a customer should not have.

## 3. The review: what is publicly reachable, measured

Every line below is an HTTP call made from outside the repository, with no token, on 31 December 2026
between 03:06 and 03:20 EET.

| surface | reachable? | the evidence |
| --- | --- | --- |
| the source tree | **yes** | `git clone https://github.com/zizoahmed50615-afk/pharmaos.git` succeeded with no credential; HEAD `c3a1108b…`; the tree is 3,065 files (tarball `codeload.github.com/…/tar.gz/c3a1108b…`, 12,643,079 bytes) |
| run logs | **no** | `GET /repos/…/actions/runs/52873697330/logs` → `403 {"message":"Must have admin rights to Repository."}` |
| artifact bytes | **no** | `GET /repos/…/actions/artifacts/18293760313/zip` → `401 {"message":"Requires authentication"}` |
| artifact list | **yes** | `GET /repos/…/actions/artifacts?per_page=100` -> `200`, `total_count: 458`; first page of 100 names read: `api-gate-failures-<sha>` 13, `register-a` 8, `register-b` 8, `register-c` 8, `register-d` 8, `release-record-<sha>` 22, `rendered-frames-<sha>` 33 |
| releases | **none published** | `GET /repos/…/releases` → `200`, `[]` |
| tags | **3** | `GET /repos/…/tags` → `record-anchor-c5194489db26`, `record-anchor-59830d71c6c0`, `record-anchor-4a5a51641efd` |
| packages (container) | **not measurable from outside** | `GET /users/zizoahmed50615-afk/packages?package_type=container` → `401 {"message":"Requires authentication"}`. A 404 from a repository-scoped endpoint would not settle it either, so: **not proven either way** |
| repository metadata | **yes** | `"private": false`, `"description": "PharmaOS - clean history, single commit"`, owner `zizoahmed50615-afk` (a user account, not an organisation) |

## 4. What I opened, and what I found

**This is sampling, and the numbers are the point.** Of the four surfaces above that serve content
(tree, artifacts list, releases, tags), I opened the tree and the two empty-or-numeric lists; I opened
**0 of the 458 artifacts**, because their bytes are not served without a token, and of the 458
artifact names I read **100** (the first page).

**The tree (all of it read locally at `c3a1108b`, 3,065 files):**

1. **The proprietary Egyptian catalogue is published in full**, `catalog/egyptian-medications.jsonl`
   (27,617 rows, 6,310,643 bytes), `catalog/global-ingredients.jsonl` (447,516 bytes),
   `catalog/import/egyptian-catalogue-seed.csv` (27,617 data rows, 4,202,783 bytes). The rights
   question is DATA-01's; the publication is SEC-01's: a competitor can take the dataset from the
   repository today.
2. **Data derived from the owner's own pharmacy inventory workbook is published.** Two files under
   `catalog/review/` carry rows built from his 33,374-row inventory workbook:
   `ingredient-fills-from-workbook.jsonl` (139 lines) whose rows carry his workbook's internal code,
   English trade name and Arabic trade name side by side, e.g. a row whose keys are
   `workbook_internal_code`, `workbook_scientific_name`, `trade_name_ar`; and
   `product-name-aliases.jsonl` (46 lines) whose rows say the canonical spelling was chosen by "most
   rows in his workbook". This is his commercial data in a public repository. It is not patient data
   and not a secret, but it is not the product's data either, and nothing in the tree marks it as
   private.

   **Decided 31 December 2026, after this file was written: they leave the public tree.** The owner was
   shown this paragraph and first answered «سيبها غير مهمة» [leave them, they are not important]. Asked
   again, he delegated the choice - «اعمل الافضل» [do what is best] - and the decision taken on his
   behalf was removal. Both files are deleted in the change that carries this document, and
   `docs/catalogue-provenance.md` §6 records what they held, their sha256 values at the commit before
   removal, and where a copy is kept outside the repository.
3. **A development licence key is in the tree on purpose, and its private half is not.**
   `apps/api/devtools/dev_keys.py` states in its own docstring that it holds a rehearsal key
   "DEVELOPMENT ONLY, and OUTSIDE THE PACKAGE", and that "the private half of this key lives in the
   sandbox's `~/.pharmaos-vendor` and is never committed". Its presence is a designed choice, not a
   leak; publishing the public half is harmless.
4. **No private key material, no GitHub token, no AWS access key found in a scan of 1,899 of the
   3,065 files**, every `*.py`, `*.ts`, `*.tsx`, `*.mjs`, `*.ps1`, `*.nsh`, `*.spec`, `*.yml`,
   `*.toml`, `*.sh` outside `evidence/` and `catalog/`, searched for PEM `PRIVATE KEY` headers, the
   `ghp_` token prefix and `AKIA` access-key ids: no match. That is a scan of file *content* for
   three patterns; it is not a secret scanner and it does not prove the absence of secrets.
5. **The published source includes the licensing scheme itself**, `apps/api/src/pharmaos_api/licensing/`
   and the `tools/license-cli`, which is what "the source of a paid product is readable" means
   concretely for a product whose revenue depends on licence enforcement.

**The lists:** 458 artifacts (100 names read), 0 releases, 3 tags. Nothing found in them because
nothing in them was read beyond names.

## 5. What remains unopened, and why

| unopened | why | what would open it |
| --- | --- | --- |
| the 458 artifact contents | `401` without a token | a token with `actions:read`, held by the lane that owns repository writes, not by this task |
| the package registry | `401` without a token | the same token, or the owner logging in |
| **git history** | the clone used here is shallow (`--depth 1`); a blobless full clone and a per-file fetch of the whole history were attempted and did not finish inside the run's time budget | `git clone --filter=blob:none` then `git rev-list --all --objects` filtered to suspicious paths, or `gitleaks`/`trufflehog` over the full history. **The roadmap's SEC-01 acceptance line asks for a History review, and this file does not provide one.** That is the largest gap here |
| run logs | `403` | an admin token |

Because history was not walked, the honest statement about the past is: **not proven either way.** The
tree at `c3a1108b` was read; earlier commits were not. A secret removed from the tree yesterday is
still in the history today.

## 6. What this means for the plan

- SEC-01's *decision* half is closed: the owner chose public, in his own words, on 25 December 2026.
- SEC-01's *review* half is **partly closed**: the tree is read, the reachable/not-reachable surface is
  measured, two concrete exposures are named (the full catalogue, and two files derived from his own
  workbook), the second of the two has since been removed from the tree (item 2 above), and four things
  remain unopened with reasons.
- RISK-02 in the roadmap's register ("المستودع علني مع كود مملوك وكتالوج مضمّن") therefore stays
  **open**, narrowed to: history not walked, artifact contents not read, and package registry not
  measured. The two workbook-derived files are no longer published (item 2 above), which narrows the
  entry without closing it - the full catalogue is still in the tree.
- The cheapest real reduction of that risk, in order: (1) walk the history and record the result;
  (2) decide, as the owner, whether `catalog/review/*.jsonl` derived from his workbook belongs in a
  public tree - **done on 31 December 2026, removed**; (3) read the artifact contents with a token. None
  of the three requires closing the repository, and the first and third are not done here.
