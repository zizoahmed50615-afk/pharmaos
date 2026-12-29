"""Stage 1: local (offline) mapping of Egyptian ingredient tokens to RxNorm INs.

Vocabulary: RxNorm ingredient concepts (tty=IN) fetched from the public RxNav API,
saved as rx_in.json. Egyptian products come from the eg-drugs dataset (CC BY 4.0).

Method ladder, each with its own confidence. Nothing is marked reviewed.

Matching rule, and it is a rule rather than a preference
-------------------------------------------------------
A token may be resolved only by (1) its exact name, (2) a normalised form of the
same name (salt and qualifier words stripped), (3) an entry written by hand in
SYNONYMS, or (4) a candidate that is the token plus qualifier words only
("anise seed" to "anise seed extract"). Nothing else resolves.

A token may NEVER resolve by similarity alone. Similarity may propose a candidate
for a person to review (:meth:`Matcher.propose_similar` feeds the synonym
ledger); it may not be the reason a token resolves. The measurement behind that
rule, on the catalogue's 7,986 distinct ingredient tokens: a similarity rung with
a 0.92 cutoff scores the WRONG pair "bearberry extract" to "barberry extract" at
0.970 and the RIGHT pair "ginko biloba" to "ginkgo biloba" at 0.976, and it
scores the wrong pair "nicotinic acid" to "nicotinuric acid" at 0.933, the same
as the right pair "anethol" to "anethole". No threshold separates them, so any
threshold that keeps the repairs keeps the errors.

Why this is strict on purpose: a missing ingredient is visible in coverage,
countable and fixable. A wrong ingredient on a prescription screen is invisible
and gets dispensed. Between a worse number and a wrong substance, take the worse
number.
"""

from __future__ import annotations

import csv
import difflib
import json
import re
from collections import Counter

SALT_WORDS = {
    "hydrochloride",
    "hcl",
    "dihydrochloride",
    "sodium",
    "potassium",
    "calcium",
    "magnesium",
    "sulphate",
    "sulfate",
    "methylsulphate",
    "methylsulfate",
    "bisulphate",
    "bisulfate",
    "tartrate",
    "bitartrate",
    "maleate",
    "citrate",
    "phosphate",
    "diphosphate",
    "acetate",
    "dihydrate",
    "monohydrate",
    "trihydrate",
    "hemihydrate",
    "hydrate",
    "anhydrous",
    "besylate",
    "mesylate",
    "fumarate",
    "succinate",
    "oxalate",
    "bromide",
    "chloride",
    "iodide",
    "nitrate",
    "lactate",
    "gluconate",
    "stearate",
    "palmitate",
    "benzoate",
    "propionate",
    "valerate",
    "decanoate",
    "undecanoate",
    "enantate",
    "heptanoate",
    "edetate",
    "disodium",
    "dipropionate",
    "hbr",
    "usp",
    "bp",
    "ph.eur",
    "ph",
    "eur",
    "ip",
    "granules",
    "gran",
    "tablets",
    "capsules",
    "tabs",
    "caps",
}

QUALIFIERS = {
    "extract",
    "fruit",
    "fruits",
    "aerial",
    "whole",
    "parts",
    "part",
    "rhizome",
    "stem",
    "stems",
    "wood",
    "peel",
    "tops",
    "top",
    "flowering",
    "oil",
    "leaf",
    "leaves",
    "powder",
    "crystals",
    "solution",
    "gel",
    "cream",
    "juice",
    "seed",
    "seeds",
    "root",
    "flower",
    "flowers",
    "bark",
    "resin",
    "butter",
    "wax",
    "water",
    "tincture",
    "infusion",
    "dry",
    "dried",
    "natural",
    "pure",
    "std",
    "standardized",
    "standardised",
    "concentrate",
    "deodorized",
    "refined",
    "cold",
    "pressed",
    "organic",
    "raw",
    "ground",
    "fluid",
    "liquid",
    "soft",
    "hard",
    "spray",
    "drops",
    "syrup",
    "susp",
    "suspension",
    "injection",
    "gelatin",
    "sterile",
}

#: INN / Egyptian-market spelling -> the name RxNorm actually uses for that
#: ingredient concept. Applied only when the target exists in the RxNorm index.
SYNONYMS = {
    "paracetamol": "acetaminophen",
    "salbutamol": "albuterol",
    "adrenaline": "epinephrine",
    "noradrenaline": "norepinephrine",
    "frusemide": "furosemide",
    "lignocaine": "lidocaine",
    "amoxycillin": "amoxicillin",
    "rifampicin": "rifampin",
    "phenobarbitone": "phenobarbital",
    "hyoscine": "scopolamine",
    "hyoscine butylbromide": "scopolamine",
    "glyceryl trinitrate": "nitroglycerin",
    "cyclosporin": "cyclosporine",
    "oestradiol": "estradiol",
    "oestriol": "estriol",
    "ethinyloestradiol": "ethinyl estradiol",
    "levothyroxine sodium": "levothyroxine",
    "sodium valproate": "valproate sodium",
    "valproate": "valproic acid",
    "clavulanic acid": "clavulanate",
    "cotrimoxazole": "sulfamethoxazole",
    "co-trimoxazole": "sulfamethoxazole",
    "cefalexin": "cephalexin",
    "cefalotin": "cefazolin",
    "cefuroxime axetil": "cefuroxime",
    "vitamin c": "ascorbic acid",
    "vit c": "ascorbic acid",
    "vitamin d3": "cholecalciferol",
    "vit d3": "cholecalciferol",
    "vitamin d2": "ergocalciferol",
    "vit d2": "ergocalciferol",
    "vitamin b12": "vitamin b12",
    "vit b12": "vitamin b12",
    "cyanocobalamin": "vitamin b12",
    "vitamin b6": "pyridoxine",
    "vit b6": "pyridoxine",
    "vitamin b1": "thiamine",
    "vit b1": "thiamine",
    "vitamin b2": "riboflavin",
    "vit b2": "riboflavin",
    "vitamin b3": "niacinamide",
    "vit b3": "niacinamide",
    "vitamin b5": "dexpanthenol",
    "vit b5": "dexpanthenol",
    "vitamin a": "vitamin a",
    "vit a": "vitamin a",
    "vitamin e": "tocopherol",
    "vit e": "tocopherol",
    "vitamin k": "phytonadione",
    "vit k": "phytonadione",
    "vitamin d": "cholecalciferol",
    "vit d": "cholecalciferol",
    "panthenol": "dexpanthenol",
    "pantothenic acid": "dexpanthenol",
    "nicotinamide": "niacinamide",
    "hyaluronic acid": "hyaluronate",
    "sodium hyaluronate": "hyaluronate",
    "retinol": "all-trans-retinol",
    "l-carnitine": "levocarnitine",
    "l-arginine": "arginine",
    "l-glutamine": "glutamine",
    "l-lysine": "lysine",
    "l-cysteine": "cysteine",
    "l-methionine": "methionine",
    "l-tryptophan": "tryptophan",
    "l-tyrosine": "tyrosine",
    "l-glycine": "glycine",
    "l-proline": "proline",
    "l-serine": "serine",
    "l-threonine": "threonine",
    "l-valine": "valine",
    "l-leucine": "leucine",
    "l-isoleucine": "isoleucine",
    "l-phenylalanine": "phenylalanine",
    "omega 3": "omega-3 fatty acids",
    "omega-3": "omega-3 fatty acids",
    "fish oil": "omega-3 fatty acids",
    "ferrous sulphate": "ferrous sulfate",
    "ferrous gluconate": "ferrous gluconate",
    "diclofenac sodium": "diclofenac",
    "tramadol hydrochloride": "tramadol",
    "metformin hydrochloride": "metformin",
    "amlodipine besylate": "amlodipine",
    "atorvastatin calcium": "atorvastatin",
    "pioglitazone hydrochloride": "pioglitazone",
    "sitagliptin phosphate": "sitagliptin",
    "montelukast sodium": "montelukast",
    "esomeprazole magnesium": "esomeprazole",
    "pantoprazole sodium": "pantoprazole",
    "levocetirizine dihydrochloride": "levocetirizine",
    "cetirizine hydrochloride": "cetirizine",
    "fexofenadine hydrochloride": "fexofenadine",
    "loratadine": "loratadine",
    "desloratadine": "desloratadine",
    "chlorpheniramine maleate": "chlorpheniramine",
    "diphenhydramine hydrochloride": "diphenhydramine",
    "pseudoephedrine hydrochloride": "pseudoephedrine",
    "phenylephrine hydrochloride": "phenylephrine",
    "salbutamol sulphate": "albuterol",
    "budesonide": "budesonide",
    "fluticasone propionate": "fluticasone",
    "mometasone furoate": "mometasone",
    "prednisolone": "prednisolone",
    "dexamethasone sodium phosphate": "dexamethasone",
    "betamethasone valerate": "betamethasone",
    "clobetasol propionate": "clobetasol",
    "mupirocin": "mupirocin",
    "fusidic acid": "fusidic acid",
    "ketoconazole": "ketoconazole",
    "terbinafine hydrochloride": "terbinafine",
    "acyclovir": "acyclovir",
    "valacyclovir hydrochloride": "valacyclovir",
    "oseltamivir phosphate": "oseltamivir",
    "azithromycin dihydrate": "azithromycin",
    "clarithromycin": "clarithromycin",
    "amoxicillin trihydrate": "amoxicillin",
    "amoxicillin sodium": "amoxicillin",
    "ampicillin sodium": "ampicillin",
    "ceftriaxone sodium": "ceftriaxone",
    "cefotaxime sodium": "cefotaxime",
    "cefepime hydrochloride": "cefepime",
    "meropenem trihydrate": "meropenem",
    "vancomycin hydrochloride": "vancomycin",
    "gentamicin sulphate": "gentamicin",
    "amikacin sulphate": "amikacin",
    "tobramycin": "tobramycin",
    "ciprofloxacin hydrochloride": "ciprofloxacin",
    "levofloxacin hemihydrate": "levofloxacin",
    "moxifloxacin hydrochloride": "moxifloxacin",
    "metronidazole benzoate": "metronidazole",
    "ornidazole": "ornidazole",
    "tinidazole": "tinidazole",
    "nitrofurantoin": "nitrofurantoin",
    "fosfomycin trometamol": "fosfomycin",
    "colchicine": "colchicine",
    "allopurinol": "allopurinol",
    "febuxostat": "febuxostat",
    "levothyroxine": "levothyroxine",
    "carbimazole": "carbimazole",
    "methimazole": "methimazole",
    "glimepiride": "glimepiride",
    "gliclazide": "gliclazide",
    "empagliflozin": "empagliflozin",
    "dapagliflozin propanediol": "dapagliflozin",
    "insulin glargine": "insulin glargine, human",
    "insulin aspart": "insulin aspart, human",
    "insulin lispro": "insulin lispro, human",
    "vitamin b complex": "vitamin b complex",
    "b1": "thiamine",
    "b2": "riboflavin",
    "b3": "niacinamide",
    "b5": "dexpanthenol",
    "b6": "pyridoxine",
    "b9": "folic acid",
    "b12": "vitamin b12",
    "d2": "ergocalciferol",
    "d3": "cholecalciferol",
    "k1": "phytonadione",
    "k3": "menadione",
}

#: Synonyms approved from the review queue on 16 December 2026. Every line is a
#: punctuation, plural, word-order or spelling variant of the same words, with
#: the evidence recorded in catalog/review/synonym-proposals.jsonl. These are
#: identity mappings only: they say two strings name one substance, and they are
#: not a clinical review of anything. Additions here must pass the same test, and
#: a pair that differs by a substance or preparation word is refused, never added.
APPROVED_VARIANTS = {
    # Approved 16 December 2026 on a market row, not on a spelling rule: the eg-drugs
    # data (CC BY 4.0) carries "cyanocobalamine" on egmed_016986. A deterministic
    # suffix rule would also resolve silicon to silicone, which is a different
    # substance, so this pair resolves from this table and from nowhere else.
    "cyanocobalamine": "cyanocobalamin",
    "vitamins a": "vitamin A",
    "vitamins e": "vitamin E",
    "vitamins d": "vitamin D",
    "vitamins d3": "vitamin D3",
    "vitamins b6": "vitamin B6",
    "vitamins b12": "vitamin B12",
    "vitamins b complex": "vitamin B complex",
    "vitamin-b complex": "vitamin B complex",
    "aluminium hydroxide": "aluminum hydroxide",
    "aluminium oxide": "aluminum oxide",
    "aluminium aspirin": "aluminum aspirin",
    "ferrous glycine sulphate": "ferrous glycine sulfate",
    "grape seeds extract": "grape seed extract",
    "grapes seeds extract": "grape seed extract",
    "pumpkin seeds oil": "pumpkin seed oil",
    "shark-liver oil": "shark liver oil",
    "tree tea oil": "tea tree oil",
    "camphor oil white": "camphor oil, white",
    "insulin glulisine human": "insulin glulisine, human",
    "polycarbophil calcium": "calcium polycarbophil",
    "type ii collagen": "collagen type II",
    "5 methyltetrahydrofolic acid": "5-methyltetrahydrofolic acid",
    "beta- carotene": "beta carotene",
    "beta- sitosterol": "beta sitosterol",
    "carbonyl iron": "iron carbonyl",
    "chloride sodium": "sodium chloride",
    "oleoresin capsicum": "Capsicum oleoresin",
    "sodium phosphate monobasic": "sodium phosphate, monobasic",
}

#: Drug-name variants approved from the review queue on 16 December 2026. Each is
#: the same letters as the RxNorm ingredient after spacing and hyphenation, a
#: plural, or a documented pharmacopoeial name pair; the evidence is on every line
#: of catalog/review/drug-variant-decisions.jsonl. 593 tokens were refused, most of
#: them one or two letters away from a real ingredient, because one letter from a
#: drug name is not evidence: "vitamine" is not vitamin E and "proteins" is not
#: protein S.
APPROVED_DRUG_VARIANTS = {
    "acetyl tetrapeptide -5": "acetyl tetrapeptide-5",
    "aloevera leaf extract": "aloe vera leaf extract",
    "alphaamylase": "alpha-amylase",
    "arctostaphylos uvaursi leaf extract": "arctostaphylos uva-ursi leaf extract",
    "bees wax": "beeswax",
    "beta-carotene": "beta carotene",
    "beta-sitosterol": "beta sitosterol",
    "betacarotene": "beta carotene",
    "betasitosterol": "beta sitosterol",
    "blackcurrant oil": "black currant oil",
    "bromelain": "bromelains",
    "butylated hydroxy toluene": "butylated hydroxytoluene",
    "c arbomer": "carbomer",
    "canolaoil": "canola oil",
    "capramidopropylbetaine": "capramidopropyl betaine",
    "carbomer 940": "carbomer-940",
    "carboxy methyl cellulose": "carboxymethylcellulose",
    "casein": "caseins",
    "castor oi l": "castor oil",
    "castoroil": "castor oil",
    "ceteareth-20": "ceteareth 20",
    "cetylmyristoleate": "cetyl myristoleate",
    "cocamido propyl betaine": "cocamidopropyl betaine",
    "cocamidopropylbetaine": "cocamidopropyl betaine",
    "coco-glucoside": "coco glucoside",
    "cocoabutter": "cocoa butter",
    "d - biotin": "d-biotin",
    "d-panthenol": "dexpanthenol",
    "di methicone": "dimethicone",
    "dimethylsulfoxide": "dimethyl sulfoxide",
    "drotaverine": "drotaverin",
    "ethyl hexyl palmitate": "ethylhexyl palmitate",
    "eucalyptusoil": "eucalyptus oil",
    "fibers": "fiber",
    "folicacid": "folic acid",
    "fructo-oligosaccharide": "fructooligosaccharide",
    "fructooligosaccharides": "fructooligosaccharide",
    "grape fruit seed extract": "grapefruit seed extract",
    "heparinoid": "heparinoids",
    "hydroxyethylcellulose": "hydroxyethyl cellulose",
    "iso-butane": "isobutane",
    "laureth 3": "laureth-3",
    "liquorice": "licorice",
    "magnesium + chloride": "magnesium chloride",
    "magnesiumsulfate": "magnesium sulfate",
    "mesalazine": "mesalamine",
    "methyl sulfonyl methane": "methylsulfonylmethane",
    "methylsalicylate": "methyl salicylate",
    "nonoxynol 9": "nonoxynol-9",
    "octyldodecanol": "octyl dodecanol",
    "peg 12 dimethicone": "peg-12 dimethicone",
    "peginterferon alfa - 2a": "peginterferon alfa-2a",
    "peginterferon alfa - 2b": "peginterferon alfa-2b",
    "pepper mint oil": "peppermint oil",
    "peppermintoil": "peppermint oil",
    "phenyltrimethicone": "phenyl trimethicone",
    "phytosterol": "phytosterols",
    "poloxamer407": "poloxamer 407",
    "polyethylene": "polyethylenes",
    "polyquaternium7": "polyquaternium-7",
    "polysorbate-80": "polysorbate 80",
    "polysorbate20": "polysorbate 20",
    "pomegranateseed oil": "pomegranate seed oil",
    "potassiumsorbate": "potassium sorbate",
    "propyleneglycol": "propylene glycol",
    "rifamycin": "rifamycins",
    "sesameoil": "sesame oil",
    "sheabutter": "shea butter",
    "sitosterol": "sitosterols",
    "soy bean oil": "soybean oil",
    "soybeanoil": "soybean oil",
    "sulphamethoxazole": "sulfamethoxazole",
    "sun flower oil": "sunflower oil",
    "teatree oil": "tea tree oil",
    "vitamin b 12": "vitamin b12",
    "vitamin b 6": "vitamin b6",
    "vitamin d 3": "vitamin d3",
    "vitamin d-3": "vitamin d3",
    "vitamin k-2": "vitamin k2",
    "vitaminb12": "vitamin b12",
    "vitamind3": "vitamin d3",
    "vitamink1": "vitamin k1",
    "wheatgerm oil": "wheat germ oil",
    "zinc-oxide": "zinc oxide",
    "zincoxide": "zinc oxide",
}

#: Spelling variants approved on 16 December 2026 with the same six-character stem
#: and one letter different: terazocin to terazosin, biperidene to biperiden,
#: digoxine to digoxin. The stem rule refuses anything whose first six characters
#: differ (dapoxetine is not duloxetine), any pair whose numbers differ
#: (benzophenone-3 is not benzophenone-2), and a named list of element-against-
#: compound pairs (silicone is not silicon, fluoride is not fluorine). Evidence is
#: on every line of catalog/review/drug-variant-decisions.jsonl.
APPROVED_STEM_VARIANTS = {
    "acetylcesteine": "acetylcysteine",
    "allantion": "allantoin",
    "anethol": "anethole",
    "arginin": "arginine",
    "betain": "betaine",
    "biotine": "biotin",
    "biperidene": "biperiden",
    "caffein": "caffeine",
    "calamina": "calamine",
    "camphora": "camphor",
    "camphore": "camphor",
    "camylofin": "camylofine",
    "carbazochrom": "carbazochrome",
    "carbomir": "carbomer",
    "cetrimid": "cetrimide",
    "chlorhexdine": "chlorhexidine",
    "chlorhexedine": "chlorhexidine",
    "chlorhexidene": "chlorhexidine",
    "chlorhexidin": "chlorhexidine",
    "chlorpheneramine": "chlorpheniramine",
    "cholecaclciferol": "cholecalciferol",
    "cholecalcirerol": "cholecalciferol",
    "cholin": "choline",
    "citicolin": "citicoline",
    "climbazol": "climbazole",
    "clopidogril": "clopidogrel",
    "clotrimazloe": "clotrimazole",
    "clozapin": "clozapine",
    "collage": "collagen",
    "cyclomethicon": "cyclomethicone",
    "desloratidine": "desloratadine",
    "dextromethorphane": "dextromethorphan",
    "diazolidinyleurea": "diazolidinylurea",
    "digoxine": "digoxin",
    "dimethicon": "dimethicone",
    "ectoin": "ectoine",
    "empagliflozine": "empagliflozin",
    "ergotamin": "ergotamine",
    "esomeprazol": "esomeprazole",
    "ethylendiamine": "ethylenediamine",
    "ethylhexlglycerin": "ethylhexylglycerin",
    "ethylhexyglycerin": "ethylhexylglycerin",
    "flumetasone": "flumethasone",
    "framycetine": "framycetin",
    "galactoarbinan": "galactoarabinan",
    "glucosamin": "glucosamine",
    "glucoseamine": "glucosamine",
    "glutathion": "glutathione",
    "glutatione": "glutathione",
    "glyceren": "glycerin",
    "glyceri": "glycerin",
    "hemicellulose": "hemicellulase",
    "hesperdin": "hesperadin",
    "histidin": "histidine",
    "lactoferin": "lactoferrin",
    "lactoferrein": "lactoferrin",
    "lactoferri": "lactoferrin",
    "lactoferrine": "lactoferrin",
    "lactoferring": "lactoferrin",
    "lactofrrin": "lactoferrin",
    "lanoline": "lanolin",
    "lecithine": "lecithin",
    "leucovoirin": "leucovorin",
    "levocetrizine": "levocetirizine",
    "licoric": "licorice",
    "magnesiium": "magnesium",
    "magnesim": "magnesium",
    "magnesuim": "magnesium",
    "magnesum": "magnesium",
    "maltodextrine": "maltodextrin",
    "manganase": "manganese",
    "manganesa": "manganese",
    "manganesr": "manganese",
    "meclofexonate": "meclofenoxate",
    "mecystiene": "mecysteine",
    "melatonine": "melatonin",
    "methylsulfonylmethan": "methylsulfonylmethane",
    "mizolastin": "mizolastine",
    "molybdenium": "molybdenum",
    "molybdeum": "molybdenum",
    "molybdneum": "molybdenum",
    "molybdnum": "molybdenum",
    "mometason": "mometasone",
    "montelokast": "montelukast",
    "nitroglycerine": "nitroglycerin",
    "omeprazol": "omeprazole",
    "ondansteron": "ondansetron",
    "orphenadrin": "orphenadrine",
    "oxeladine": "oxeladin",
    "pancreatine": "pancreatin",
    "pantheno": "panthenol",
    "panthenole": "panthenol",
    "panthenolq": "panthenol",
    "phenoxythanol": "phenoxyethanol",
    "phenylepherine": "phenylephrine",
    "phosphatedylserine": "phosphatidylserine",
    "phosphorous": "phosphorus",
    "phthalylsulfathiazol": "phthalylsulfathiazole",
    "pramipexol": "pramipexole",
    "progestrone": "progesterone",
    "quercetine": "quercetin",
    "riboflavine": "riboflavin",
    "riboflvin": "riboflavin",
    "saccharine": "saccharin",
    "silico": "silicon",
    "silymarine": "silymarin",
    "squalen": "squalene",
    "tamsulocin": "tamsulosin",
    "terazocin": "terazosin",
    "thiamin": "thiamine",
    "tocopheral": "tocopherol",
    "tocopheryl": "tocopherol",
    "tricloasn": "triclosan",
    "triethanolamin": "triethanolamine",
    "trifluperazine": "trifluoperazine",
    "trihexyphenidyle": "trihexyphenidyl",
    "trypsine": "trypsin",
    "umeclindinium": "umeclidinium",
}

#: Spellings RxNorm itself maps to a different ingredient name, read from the
#: live rxcui name lookup on 16 December 2026 (REST/rxcui.json?name=...). Each
#: one is the British or INN spelling of a name the index holds, so this is a
#: documented equivalence and not a spelling guess. The RxCUI is on the line so
#: a later reader can re-check it.
APPROVED_RXNORM_SYNONYMS = {
    "benzatropine": "benztropine",  # RXCUI 1424
    "busulphan": "busulfan",  # RXCUI 1828
    "polyvidone": "povidone",  # RXCUI 8610
    "sulphadiazine": "sulfadiazine",  # RXCUI 10171
    "flurouracil": "fluorouracil",  # RXCUI 4492
    "aciclovir": "acyclovir",  # RXCUI 281
    "fampridine": "dalfampridine",  # RXCUI 897018
    "povidone k30": "povidone",  # RXCUI 1297406
    "hepatitis b immunoglobulin": "hepatitis b immune globulin",  # RXCUI 26744
}

SYNONYMS.update(APPROVED_RXNORM_SYNONYMS)
SYNONYMS.update(APPROVED_STEM_VARIANTS)
SYNONYMS.update(APPROVED_DRUG_VARIANTS)
SYNONYMS.update(APPROVED_VARIANTS)

STRENGTH_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|g|gm|grams?|ml|l|iu|i\.u\.|units?|%|mg/ml|meq|mmol|w/w|w/v)\b",
    re.IGNORECASE,
)


def norm(text: str) -> str:
    t = text.lower()
    for ch in ("&", "/", ",", ";", "\x08", "\u2013", "\u2014", "\n", "|"):
        t = t.replace(ch, "+")
    t = re.sub(r"\([^)]*\)", " ", t)
    t = STRENGTH_RE.sub(" ", t)
    t = re.sub(r"[^a-z0-9\-\+ ]", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -+")
    return t


def strip_words(phrase: str, words: set[str]) -> str:
    parts = phrase.split()
    while parts and parts[-1] in words:
        parts.pop()
    return " ".join(parts)


def load_index(path: str):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    idx: dict[str, list[tuple[str, str]]] = {}
    for c in data["minConceptGroup"]["minConcept"]:
        idx.setdefault(norm(c["name"]), []).append((c["rxcui"], c["name"]))
    return idx


def split_tokens(active: str) -> list[str]:
    return [t for t in (norm(p) for p in re.split(r"[+/&,;\n]|\x08", active)) if t]


def _suffix_variant(a: str, b: str) -> bool:
    """True when one name is a prefix of the other, a plural or suffix spelling.

    Single-word names have no head noun to compare, so the fuzzy rung needs a
    different guard: the two names must start alike and one must contain the
    other almost entirely. That accepts cyanocobalamine/cyanocobalamin (14 of 15
    characters) and refuses prednisolone/prednisone (6 of 11) and
    oxycodone/hydrocodone (first letter differs), which are different drugs.
    """
    if not a or not b or a[0] != b[0]:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if not long_.startswith(short):
        return False
    return len(short) / len(long_) >= 0.85


class Matcher:
    def __init__(self, idx):
        self.idx = idx
        self.keys = list(idx.keys())
        self.pool: dict[tuple[str, int], list[str]] = {}
        for k in self.keys:
            if k:
                self.pool.setdefault((k[0], len(k) // 3), []).append(k)
        # word-set index: every IN name that contains the given word set
        self.word_index: dict[frozenset, set[str]] = {}
        for k in self.keys:
            ws = k.split()
            for i in range(len(ws)):
                for j in range(i + 1, min(len(ws), i + 6) + 1):
                    self.word_index.setdefault(frozenset(ws[i:j]), set()).add(k)
        # qualifier-tail index: "anise seed extract" registers "anise seed", because
        # "extract" is a qualifier. Only a candidate that is the query plus
        # qualifier words may match by containment; a stem with its qualifier
        # stripped must never match, which is how "snake oil" reached "snake
        # antivenin".
        self.qualified: dict[str, set[str]] = {}
        for k in self.keys:
            ws = k.split()
            j = len(ws)
            while j > 1 and ws[j - 1] in QUALIFIERS:
                j -= 1
                if j < len(ws):
                    self.qualified.setdefault(" ".join(ws[:j]), set()).add(k)

    def lookup(self, phrase: str):
        hit = self.idx.get(phrase)
        if hit:
            return hit[0][0], hit[0][1]
        return None

    def propose_similar(self, phrase: str):
        """A candidate for a PERSON to review. Never called from :meth:`match`.

        Feeds the synonym ledger: every proposal is a line someone reads and
        accepts or rejects. Resolution by similarity alone is forbidden, see the
        module docstring for the measurement that forbids it.
        """
        bucket = len(phrase) // 3
        cand: list[str] = []
        for b in (bucket - 1, bucket, bucket + 1):
            cand.extend(self.pool.get((phrase[0], b), ()))
        if not cand:
            return None
        close = difflib.get_close_matches(phrase, cand, n=2, cutoff=0.92)
        if len(close) != 1:
            return None
        # A digit change is a different substance ("vitamin b1" vs "vitamin b12").
        if set(re.findall(r"\d+", phrase)) != set(re.findall(r"\d+", close[0])):
            return None
        # The head noun must agree: "snake oil" is not an antivenin.
        if len(phrase.split()) > 1:
            if phrase.split()[-1] != close[0].split()[-1]:
                return None
        # A single word has no head noun to compare, so it needs the suffix rule
        # instead, or every single-word spelling variant is refused.
        elif not _suffix_variant(phrase, close[0]):
            return None
        return self.idx[close[0]][0]

    def contained(self, phrase: str):
        """The phrase plus qualifier words only, and exactly one such IN name.

        "anise seed" matches "anise seed extract" because "extract" is a
        qualifier. "snake oil" does not match "snake antivenin" because
        "antivenin" is a substance word, not a qualifier, so the candidate is not
        the query plus qualifiers.
        """
        hits = self.qualified.get(phrase)
        if hits and len(hits) == 1:
            return self.idx[next(iter(hits))][0]
        return None

    def match(self, token: str):
        """Return (rxcui, rxnorm_name, confidence, method) or None."""
        variants = [token]
        bare = strip_words(token, SALT_WORDS)
        if bare and bare != token:
            variants.append(bare)
        # Strip one trailing salt or form word at a time as well. Repeated
        # stripping empties a name whose every word is on the list ("sodium
        # chloride" becomes ""), so the single-step candidates are tried too and
        # each must match a name exactly.
        words = token.split()
        if len(words) > 1 and words[-1] in SALT_WORDS:
            one = " ".join(words[:-1])
            if one not in variants:
                variants.append(one)
        qual = strip_words(bare or token, QUALIFIERS)
        if qual and qual not in variants:
            variants.append(qual)
        # A trailing number with no unit is a strength the strength pattern did
        # not catch ("panthenol 2", "lifitegrast 5"). It is stripped only when a
        # space precedes it, so "copper0" is left alone, and the remainder must
        # then match a name exactly.
        bare_number = re.sub(r"\s+\d+$", "", token)
        if bare_number != token and bare_number not in variants:
            variants.append(bare_number)
        for v in variants:
            hit = self.lookup(v)
            if hit:
                conf = 0.95 if v == token else 0.90
                return (
                    hit[0],
                    hit[1],
                    conf,
                    "exact" if v == token else "normalized_form",
                )
        for v in variants:
            if v in SYNONYMS:
                hit = self.lookup(norm(SYNONYMS[v]))
                if hit:
                    return hit[0], hit[1], 0.90, "synonym"
        for v in [token] + ([bare] if bare and bare != token else []):
            hit = self.contained(v)
            if hit:
                return hit[0], hit[1], 0.85, "contained"
        return None


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-csv", required=True, help="eg-drugs data/eg_drugs.csv")
    parser.add_argument("--rx-in", default="rx_in.json", help="RxNorm IN concepts JSON")
    parser.add_argument("--out-tokens", default="token_matches.json")
    parser.add_argument("--out-unmatched", default="unmatched_tokens.json")
    args = parser.parse_args()

    idx = load_index(args.rx_in)
    m = Matcher(idx)
    print(
        "rxnorm IN concepts:",
        sum(len(v) for v in idx.values()),
        "| distinct normalized names:",
        len(idx),
    )
    with open(args.source_csv, encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    tokens: Counter[str] = Counter()
    for r in rows:
        for t in split_tokens(r["active"]):
            tokens[t] += 1
    print("products:", len(rows), "| distinct ingredient tokens:", len(tokens))
    matches: dict[str, dict] = {}
    methods: Counter[str] = Counter()
    for t in tokens:
        res = m.match(t)
        if res:
            matches[t] = {
                "rxcui": res[0],
                "name": res[1],
                "confidence": res[2],
                "method": res[3],
            }
            methods[res[3]] += 1
        else:
            methods["unmatched"] += 1
    print("token methods:", dict(methods))
    unmatched = sorted(((t, c) for t, c in tokens.items() if t not in matches), key=lambda x: -x[1])
    print(
        "unmatched tokens:",
        len(unmatched),
        "covering products:",
        sum(c for _, c in unmatched),
    )
    print("\ntop 40 unmatched:")
    for t, c in unmatched[:40]:
        print(f"  {c:5d}  {t}")
    with open(args.out_tokens, "w", encoding="utf-8") as handle:
        json.dump(matches, handle, indent=0)
    with open(args.out_unmatched, "w", encoding="utf-8") as handle:
        json.dump(
            [{"token": token, "products": count} for token, count in unmatched],
            handle,
        )
    # sample of fuzzy matches for eyeballing
    print("\nsample fuzzy matches:")
    for t, v in [(t, v) for t, v in matches.items() if v["method"] == "fuzzy"][:25]:
        print(f"  {t!r} -> {v['name']!r}")


if __name__ == "__main__":
    main()
