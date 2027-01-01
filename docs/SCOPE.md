# SCOPE: which document wins on which question

`docs/ERP-MASTER-ROADMAP-v3-ar.md` declares itself governing in its own header (line 4):

> «ملحق V3 هو المرجع التنفيذي الأول عند أي تعارض» [the V3 appendix is the first executive reference on
> any conflict]

Four other documents in this tree were written before it and still describe a different product
boundary. This file is the map, not a rewrite: it names what each one claims that V3 now contradicts,
the line it is claimed on, and the one sentence that would stop the contradiction. **Nothing in this
file edits another document.**

## The precedence chain, in one place

1. **On scope, naming, release order, gates and risk: `docs/ERP-MASTER-ROADMAP-v3-ar.md`, appendix V3.**
   It says so itself, and the product owner sent it as the plan to follow (Telegram, 31 December 2026,
   "الخطة اللي هتمشي عليها من الان وبدقة" [the plan you will follow from now on, precisely]). **That
   owner instruction is the whole ground of this rank** - not the file's age, and not its own header.
2. **On execution order and task detail: `docs/ERP-MASTER-ROADMAP-v4-ar.md`, wherever it does not
   contradict V3.** V4's file first appears on the roadmap-v4 branch at `3b4ad26` (31 December 2026,
   03:56:09 +0200) and reached `main` by the merge of #11 at `85ab4a5e` (09:53:37 +0200) - two events, and
   `3b4ad26` is not an ancestor of that merge's first parent, so it came in through the branch rather than
   by a push to `main`. Its header still claimed to be a draft that had never been pushed. **Its authority is delegated, not
   granted:** nothing in the tree records the owner sending it, so it ranks where a reader can tell
   "he asked for this" from "we worked this out". Where the two disagree on scope, naming, release order,
   gates or risk, V3 wins and V4 is corrected. Where V4 is more specific about how a task is executed,
   tested or recorded, V4 is the better reading and does not need to be reconciled upward.
   **The 1.0 boundary is not in dispute between them:** V3 line 1555 and V4 line 1561 are the same row,
   word for word - one pharmacy, POS and stock and purchasing and receivables and expenses and
   operational reports and users and permissions and import/backup/restore/print and proven compliance,
   not sold as ERP, with payroll, fixed assets and the general ledger deferred in both. One boundary,
   stated once, and nothing here rewrites it.
3. **On how a task is executed, tested and recorded: the same file's V2 sections** (V3 keeps them as a
   catalogue of requirements and acceptance criteria) and `TESTING-STANDARD.md`, `CONTRACT.md`.
4. **On the code as it actually is: the code, the gate certificates on the record refs, and
   `docs/BASELINE.md`.** No document wins over a measurement.
5. **`CLAUDE.md` and `README.md` are handbooks, not authorities on scope.** Their own precedence claims
   are superseded (below).

## The three questions that matter most

### Q1. Is 1.0 single-branch?

**Yes, single pharmacy.** V3-1 (roadmap line 1555) sells 1.0 as «تشغيل صيدلية واحدة» [running one
pharmacy] and forbids claiming «Multi-branch مكتملًا» [multi-branch complete]. Branch transfers reach
the UI in **2.0** (line 1556), behind ADR-002 (line 1699, «طوبولوجيا الفروع في 2.0» [branch topology in 2.0]).

Contradicting or stale:

| document:line | what it says | why it conflicts |
| --- | --- | --- |
| `README.md:3` | "one local branch, no cloud dependency ... Cloud sync and multi-branch are deferred by owner decision, 2026-10-05" | the *direction* agrees, the *authority* does not: it defers multi-branch to a 2026-10-05 owner decision rather than to V3's 2.0 release and ADR-002, so a reader cannot tell which document to follow when 2.0 starts |
| `CLAUDE.md:1086-1087` | `Phase 6, Enterprise (deferred): [ ] Multi-Branch Management` | puts multi-branch in a deferred "Enterprise" phase, where V3 puts branch-transfer UI in **2.0** and enterprise multi-branch in 3.0. Two different release numbers for the same capability |

### Q2. Is the catalogue shipped?

**It stays in the product for 1.0 by the owner's decision, and the packaging rule still applies.** V3's
DATA-02 (roadmap line 1787) says the installer and SBOM must not carry a dataset whose rights are not
proven, and a packaging test must refuse an unapproved one. The owner has decided the Egyptian
catalogue stays for 1.0 (recorded in `docs/catalogue-provenance.md` §4, DATA-01's register entry).

Two measured facts a reader needs beside that decision: the installer **does not** bundle the catalogue
today (`installer/pharmaos-api.spec` lines 23-40 carry `tzdata`, `supabase/migrations` and
`packages/db/seeds` only), and the catalogue is published in the repository (DATA-01, SEC-01).

Contradicting or stale:

| document:line | what it says | why it conflicts |
| --- | --- | --- |
| `README.md:98` | "medication catalog (Arabic FTS + GS1), **25k CC0 seed**, inventory (FEFO batches + ...)" | calls the seed **CC0**. It is not CC0 and never was: it is eg-drugs, offered as CC BY 4.0 with `license_status: clearance_pending` and an unproven chain of title (`catalog/README.md`, "Licence"; `docs/egyptian-catalogue-sources.md` §4). This is the single most misleading line in the tree about the catalogue |
| `README.md:98` (same line) | "Arabic FTS + GS1" | the shipped files carry **0** barcodes (`catalog/README.md`, "Measured coverage"), so the GS1 half of that claim describes a capability the shipped data cannot support |

### Q3. Is the product called ERP?

**Not for 1.0.** V3-11 (roadmap lines 2029-2066) ends with «قاعدة الاسم» [the naming rule]: 1.0 may be
sold as «نظام إدارة وتشغيل صيدلية» [a pharmacy management and operations system], the name Pharmacy ERP starts at Gate 2, Enterprise ERP at Gate 3.

Contradicting or stale:

| document:line | what it says | why it conflicts |
| --- | --- | --- |
| `docs/erp-plan-v5.md:1` | «خطة PharmaOS: من الشجرة إلى نظام ERP متكامل (النسخة الخامسة)» [from the tree to a complete ERP system] | names the goal as a complete ERP, which is 3.0's destination, and makes the first sellable product wait for it |
| `docs/erp-plan-v5.md` §0 | «سبب نسخة جديدة ... لم يبقَ «أطلق صيدلية» بل «اجعل المشروع نظام ERP متكامل»» [the goal changed: no longer "launch a pharmacy" but "make the project a complete ERP system"] | this is exactly the decision V3-1 reverses: «لا نؤجل إطلاق 1.0 بسبب وظائف 2.0 و3.0» [we do not delay 1.0 for 2.0 and 3.0 functions] |
| `CLAUDE.md:1` | "Pharmacy Management System (PharmaOS) / نظام إدارة الصيدلية" | **agrees** with V3's naming. Recorded here so a reader does not "correct" it |

## Document by document

| document | lines | what it is | disposition |
| --- | ---: | --- | --- |
| `docs/ERP-MASTER-ROADMAP-v3-ar.md` | 2,129 | the governing plan: V2 detail plus the V3 appendix | **wins on scope**; its own V3-2 baseline table is stale (see `docs/BASELINE.md`) and is left unedited |
| `docs/ERP-MASTER-ROADMAP-v4-ar.md` | 2,584 | the execution roadmap: task order and detail, merged at `85ab4a5e` | **governs execution order and task detail** where it does not contradict V3; its authority is delegated, not granted, and its header's "never pushed or merged" line was corrected on 31 Dec 2026 |
| `README.md` | 140 | entry point for a reader who has just cloned | **keep, add one line** (below); its `CLAUDE.md wins` rule and its "CC0 seed" line are superseded |
| `CLAUDE.md` | 1,502 | the engineering handbook, versioned July 2026 | **keep as handbook, add one line**; its precedence claim and its Non-Goals list conflict with V3 |
| `DECISIONS.md` | 532 | the decision log for **mobile R1** (Android, read-only, LAN) | **keep, add one line**; not superseded on its own subject, but its authority claim conflicts with V3-13 |
| `docs/erp-plan-v5.md` | 600 | the 30 December plan whose goal was a complete ERP | **superseded, point at V3** |
| `docs/erp-launch-plan-ar-v4.md` | 501 | the 25 December launch plan, kept as a record | **superseded, keep as history**; already carries its own "recorded here unchanged" header |
| `docs/branches.md` | rewritten | the branch ledger | current (REF-01) |
| `docs/BASELINE.md`, `docs/skipped-tests.md`, `docs/catalogue-provenance.md`, `docs/security/SEC-01-repo-visibility.md` | n/a | the phase-0 evidence files | current. **Note:** there is no `docs/security/` directory at `c3a1108b`; the SEC-02 protection note is not in the tree at that sha, and its work sits on the branch `fix/api-gate-fresh-states` (commit `201bb2e`, "SEC-02: main is protected, the rules bite, and the concessions are written down") |

## The exact sentence to add to each document

Paste at the top of the file, above the existing first heading, changing nothing else:

**`README.md`**

> **Scope:** the governing plan is `docs/ERP-MASTER-ROADMAP-v3-ar.md` (appendix V3); on any conflict
> about scope, naming or release order, V3 wins over this file and over `CLAUDE.md`. This file is an
> entry point. See `docs/SCOPE.md`.

**`CLAUDE.md`**

> **Scope:** this file is the engineering handbook, not the authority on product scope. The governing
> plan is `docs/ERP-MASTER-ROADMAP-v3-ar.md` (appendix V3); where this file's Non-Goals or phase list
> disagree with it, V3 wins. See `docs/SCOPE.md`.

**`DECISIONS.md`**

> **Scope:** this file records decisions about mobile R1. It does not decide product scope or release
> order; those are `docs/ERP-MASTER-ROADMAP-v3-ar.md` (appendix V3), and V3-13 names the owner as the
> decision-maker for the phase-0 items. See `docs/SCOPE.md`.

**`docs/erp-plan-v5.md`**

> **Superseded:** this plan's goal (a complete ERP before the first sale) is reversed by
> `docs/ERP-MASTER-ROADMAP-v3-ar.md` V3-1, which ships 1.0 as pharmacy operations and defers the ERP
> core to 2.0. Read V3 for what is being built. Kept as a record of the 30 December plan.

**`docs/erp-launch-plan-ar-v4.md`**

> **Superseded:** kept as the record of the 25 December plan. The release order, naming and gates in
> force are those of `docs/ERP-MASTER-ROADMAP-v3-ar.md` (appendix V3). Its branch and commit references
> (`feat/enterprise-transformation@edc57afa`, `2cc4cc87`) no longer describe the remote: that branch is
> not on it and `main` is `016d58a` (see `docs/branches.md`).

## Findings, in the order they can hurt

1. **`README.md:98` says "25k CC0 seed".** The catalogue is not CC0 and its rights are unproven. A
   customer, a lawyer or a competitor reading the front page is told the opposite of what DATA-01 says.
   One line, fixable today.
2. **Four documents have claimed to be the authority: three claim it live, one is recorded below as
   withdrawn (`README.md`).**
   Live claims: `CLAUDE.md:4` «المرجع الأساسي» [the primary reference], `docs/ERP-MASTER-ROADMAP-v3-ar.md:4`
   «ملحق V3 هو المرجع التنفيذي الأول عند أي تعارض», and `docs/ERP-MASTER-ROADMAP-v4-ar.md:4` «ملحق V4 هو
   المرجع التنفيذي الأول عند أي تعارض» - the last of the three arrived after this paragraph was first
   written, which is why an earlier version of it said three. Withdrawn or qualified: `README.md:4`'s
   "`CLAUDE.md` wins" was replaced by the paragraph at `README.md:5-9`, and `CLAUDE.md:4` is qualified two
   lines below itself at `CLAUDE.md:6-8`.
   **This paragraph is checked, not trusted:**
   `apps/api/tests/test_the_authority_register_matches_the_tree.py` reads the tree, counts the documents
   whose header claims authority, and fails when this paragraph and the tree disagree - in either
   direction, a claimant this paragraph does not name or a name it keeps that has withdrawn.
3. **`CLAUDE.md:1392` lists «محاسبة عامة كاملة (دفتر أستاذ/ميزانية)» as a Non-Goal** ("we export to the
   accountant instead"), while V3 makes a double-entry GL the core of 2.0 and Gate 2. That is not a
   stale phrase, it is the opposite instruction.
4. **`docs/erp-plan-v5.md` still tells a reader the goal changed to a complete ERP**, which is the
   decision V3-1 reverses. It also pins its own baseline to `plan-execution@9118de90`, a commit whose
   branch has since moved to `425dc1e` and which is 9 behind `main`.
5. **`DECISIONS.md` is about mobile R1, and V3 does not mention mobile at all.** Either R1 is deferred
   (and the decision log should say so in the V3 language) or V3 is missing a release item. This file
   cannot settle which; it is the one scope question with no winner in the tree today.
6. **`docs/erp-launch-plan-ar-v4.md` names a branch that is not on the remote**
   (`feat/enterprise-transformation`), which is why the sentence above names its replacement facts.

## What this file cannot settle, and what would

- **Whether mobile R1 is in scope.** V3 is silent; `DECISIONS.md` says it is decided for execution.
  Settle it by the owner saying which, and then adding it to V3-5 or closing it in `DECISIONS.md`.
- **Whether `feat/enterprise-transformation` ever existed.** `git ls-remote origin
  refs/heads/feat/enterprise-transformation` returns nothing today; whether it was deleted or renamed is
  not established here.
- **Whether the second repository named in `erp-launch-plan-ar-v4.md` (`mi9092921-alt/pharmaos`) is the
  archived legacy repo.** The memory records the old repository as archived under a different name, so
  this is **not proven**; it would take a `GET /repos/mi9092921-alt/pharmaos` to settle.
- **The 2026-12-07 owner authorization that `DECISIONS.md` relies on.** That file says of its own
  provenance "it is not independently authenticated here". I did not authenticate it either.
