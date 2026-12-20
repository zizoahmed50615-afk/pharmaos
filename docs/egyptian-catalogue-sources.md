# Egyptian catalogue sources: what is actually obtainable, and on what terms

Checked 13 December 2026. Sections 1, 2, 3, 4 and the bottom line revised 15 December 2026 after a provenance check on the eg-drugs rows (section 4). Everything below was fetched or downloaded, not assumed.

## 1. eg-drugs — USED as the catalogue spine

- URL: https://github.com/mahmoudfalous/eg-drugs
- Downloaded: `git clone`, repo HEAD 64660b2, committed 2026-11-02. Data files: `data/eg_drugs.csv` (8.1 MB), `.json`, `.sqlite`, `.sql`.
- Size: **27,617 product rows**, 27,600 distinct trade names.
- Fields: `id, name, arabic, active, company, price, oldprice, barcode, barcode_valid, slug, units, description, uses`.
- Coverage measured by us: price 27,616 (100%); barcode 10,900 (39.5%); active-ingredient text 24,689 (89.4%); Arabic name 27,612.
- **Licence claimed: CC BY 4.0 for the data**, MIT for the code. There is a real `LICENSE` file, a separate `LICENSE-DATA` with the full CC BY text, and a named attribution notice ("Egyptian Drug Database (eg-drugs) by Mahmoud Mohamed"). CC BY 4.0 permits commercial use and redistribution with attribution and an indication of changes. What that grant is worth depends on whether the uploader held title to the rows, and that is **not established**; the row-level evidence is in section 4.
- Caveats we can state: no registration numbers, no route field, no statement anywhere in the repository of where the rows came from, and prices are a snapshot. As of 15 December 2026 the missing upstream statement is the central problem with this source, not a footnote: the rows match a commercial catalogue that reserves all rights (section 4).
- How the seed maps the fields: `active` becomes `scientific_name`, `company` becomes `manufacturer`, `description` becomes `drug_class`, and there is no `route` in the source, so that column imports empty. Imported as `catalog/import/egyptian-catalogue-seed.csv`: 27,617 rows, 27,616 with a price, 27,092 with a manufacturer.

## 2. karem505/egyptian-drug-database — CROSS-CHECK ONLY

- URL: https://github.com/karem505/egyptian-drug-database
- Downloaded: `git clone`. `data/egyptian-drugs.csv` (3.8 MB) + `.json`.
- Size: 25,070 rows. Fields: `commercial_name_en, commercial_name_ar, scientific_name, manufacturer, drug_class, route, price_egp`. No barcode, no registration number.
- Licence: the README says "Released under Creative Commons Zero v1.0 Universal (CC0-1.0)". **There is no LICENSE file in the repository.** A CC0 badge and a README sentence are a claim, not a licence instrument, and the dataset is a re-publication. Its README does not name the upstream; its commit messages do: "Source: Drug Eye live-update feed (25,078 rows) - newer than the bundled APK DB" (2026-06-19) and "using the authoritative Drug Eye registry (drugeye.pharorg.com), the source this dataset was built from" (2026-06-20). It is a scrape of a commercial Egyptian drug guide and inherits that guide's rights. Treat as _CC0-claimed, unverified_, and do not use it to add coverage.
- Used for: an independent price check (see below), not merged into the catalogue.

Price agreement between the two independent datasets (matched on normalised product name, 19,631 products in common):
median ratio eg-drugs / karem505 = **1.00**; 93.4% of products within ±10%; 98.5% within 0.5x–2x. The disagreements are concentrated in pack-size mismatches. Two unrelated free datasets agreeing on 93% of prices is the strongest signal available that the price column is not invented — but neither is the EDA.

## 3. Egyptian Drug Authority — published, but not a usable database yet

- Site: https://edaegypt.gov.eg (Arabic and English). Search portal: https://eservices.edaegypt.gov.eg/EDASearch/SearchRegDrugs.aspx
- What is downloadable today (we downloaded it):
  - Pricing decree 480/2026 on pricing rules for human medicinal products — PDF, https://www.edaegypt.gov.eg/media/rqeezbh5/480-2026-ar.pdf
  - Periodic lists page ("قوائم دورية") — https://edaegypt.gov.eg/ar/إصدارات-وتقارير-الهيئة-في-أرقام/إصدارات/قوائم-دورية/ — links to PDFs. We fetched "القائمة السابعة" (7th list, session of 27 March 2025): 6 pages, **~103 numbered rows of generic name + concentration + dosage form**, i.e. a list of generics approved for import. **No trade names, no prices, no registration numbers.**
  - Egyptian National Drug Formulary chapters 2023–2026 (10 PDF chapters, e.g. respiratory 2026) — prose/formulary chapters, not a product table.
- The product search (trade name / reg no / applicant / generic name) is an ASP.NET form that **requires an image CAPTCHA**: the page carries `<img src="CImage.aspx">` plus a `txtimgcode` text field. Verified by fetching the page HTML on 13 Dec 2026.
- Field list EDA itself documents: "Mechanism of Egyptian Drug Database (EDDB) Searching Tool", EDREX:NP.PPMA.18, effective 06/06/2024, https://www.edaegypt.gov.eg/media/0d3auqxq/np-ppms-18_en.pdf. It lists a per-product **Generics** field, described as "the common name of the drug's active ingredient", for every product type except cosmetics and biocides, next to registration number, applicant, company, strength, dosage form, market type and registration dates. That is exactly the field this catalogue needs, and EDA is the only party that can license it.
- Licence: **none published**. No open-data licence, no terms permitting bulk reuse, and the site footer reserves all rights. So even the public PDFs are "publicly readable", not "free to redistribute as a dataset". EDA data request letter sent 13 December, no answer yet.

### What scraping EDA would take, and why we did not do it

Automating the search means OCR-ing or otherwise solving `CImage.aspx` on every request, holding a session cookie, and pacing requests to avoid load. That is circumvention of a deliberate access control, it is fragile (the CAPTCHA changes), and it would put the user's future relationship with the EDA at risk while a formal request is pending. It is also the kind of thing that gets an IP or an account banned. Recommendation: do not scrape; ask EDA for a bulk extract or API under the pending letter, and in the meantime run on the licensed dataset below.

## 4. dwaprices.com ("دليل الأدوية المصري" Excel/PDF) - the apparent origin of the rows we ship

- URL: https://dwaprices.com/database.php - sells an Excel workbook of Egyptian products with prices, barcode, pack size, manufacturer, concentration and active ingredient. A paid API is offered at https://dwaprices.com/api-medicine-prices.php.
- Licence: **none**. The database page states all rights reserved ("دليل دواء مصر جميع الحقوق محفوظة 2026") and sells the file for payment by Vodafone Cash or InstaPay. Redistributing it inside another paid product is a rights problem, not a sourcing shortcut.
- **Corrected 15 December 2026: this is not only a source we declined. It is where our rows appear to come from.** Checked against the eg-drugs data file:
  - The eg-drugs `id` is the dwaprices medicine id (`dwaprices.com/med.php?id=N`). Nine ids sampled across the full range on 15 December 2026 (1, 100, 1126, 2973, 5000, 12000, 20000, 25000, 27000) resolve to the same product on both sides.
  - For each of the nine: same English trade name, same Arabic trade name, same active-ingredient string, same manufacturer string including its "maker > parent group" format, same drug-class string, same current price and same previous price. Worked example, id 1126: "augmentin 1 gm 14 f.c. tabs", amoxicillin+clavulanic acid, "mup > smithkline beecham", 210 EGP, previous 131, identical on both.
  - eg-drugs commit 2026-10-30 14:02 is "refactor(schema): remove availability, source, and fetched_at fields". In the version immediately before it (commit `4010b58435`) all 27,617 rows carry `source = "search"`, an `availability` code from 0 to 7, and `fetched_at` timestamps clustered on 2026-10-27 within about two hours.
  - The CC BY 4.0 claim was added the same day, after those columns were removed: 2026-10-30 22:34 "docs: add live Cloudflare REST API and update to CC-BY-4.0", then 23:13 "separate CC-BY-4.0 and MIT licenses". No commit, README or file states where the rows were obtained.
- What follows, as observation and not as a legal conclusion: the chain of title from the compiler of these rows to PharmaOS is undocumented, so the CC BY 4.0 dedication cannot be relied on as clearance for a paid product. Do not buy the dwaprices file to copy it either; buying it only helps under a licence that permits redistribution.
- Open question as of 15 December 2026, with the user and with counsel: a written licence from the data holder, an EDA permission for the Generics field (section 3), or rebuilding the composition field from primary documents with a per-row source. Until one is chosen, the catalogue runs on eg-drugs with provenance recorded per row and no claim of clearance.

## 5. Kaggle "Medicines from Egyptian Pharmacies" and similar

- URLs: https://www.kaggle.com/datasets/younaniskander/medicines-from-egyptian-pharmacies , https://www.kaggle.com/datasets/abdurrahmanmorsi/pharmacy-products-pricing-egypt-egp-and-usd
- Download is account-gated; the dataset licence field is only visible after sign-in, and the underlying provenance is a scrape of an online pharmacy. **Unverified terms → risk.** Not used.

## 6. Saudi FDA (Gulf fallback)

- Open data: https://www.sfda.gov.sa/en/open-data — lists registered-drug datasets; the page is JavaScript-driven and served us a 245-byte shell, so no direct file URL was captured.
- Registered Drug Service API: https://developer.sfda.gov.sa/apidoc/registered-drug-service/84 — returns the registered product list, search by barcode/registration number/keyword, **requires a bearer token** (registration).
- It is Saudi, not Egyptian, so it cannot carry Egyptian products. Useful only as a template for what an EDA API would look like, and as a registration-number + barcode source if PharmaOS ever expands to the Gulf.

## 7. RxNorm (ingredient identity)

- Ingredient concepts (tty=IN) pulled from the public RxNav REST API: https://rxnav.nlm.nih.gov/REST/allconcepts.json?tty=IN → **14,732 concepts**, saved locally. Per-name verification through `/REST/approximateTerm` and `/REST/rxcui/{id}/properties`.
- Licence: RxNorm normalised names and RxCUIs are U.S. government work, public domain and freely redistributable (https://www.nlm.nih.gov/research/umls/rxnorm/docs/termsofservice.html). The _full_ monthly release needs a free UMLS licence; we did not use it. NLM asks for the acknowledgement: "This product uses publicly available data courtesy of the U.S. National Library of Medicine (NLM) ... NLM is not responsible for the product and does not endorse or recommend this or any other product."
- Note: RxNorm is US-centric. Egyptian/INN spellings differ (paracetamol vs acetaminophen, salbutamol vs albuterol, vitamin B12 vs cyanocobalamin) and RxNorm has no concept for most herbals and cosmetics. That gap is visible in our unmapped numbers and is not something a licence can fix.

## Bottom line

No source in this document is established as both free and cleared for commercial redistribution. eg-drugs asserts CC BY 4.0 and is what the catalogue is built on, but its rows match a commercial catalogue that reserves all rights, and the licence was asserted after the crawl columns were removed (section 4). Its grant cannot be relied on until the uploader's title is established. EDA holds the field we actually need and publishes no reuse terms (section 3). Everything else is unlicensed, unverifiable, paid, behind a CAPTCHA, or the wrong shape; karem505 is a cross-check only and is itself a scrape of Drug Eye (section 2).

The catalogue therefore ships on eg-drugs with per-row provenance and an open clearance question, tracked in the catalogue data rights todo. Correcting this document does not change any data. It stops the repository from asserting a licence chain it cannot show.
