from pharmaos_catalog.match import decide, ingredient_id, salt_free, split_scientific_names
from pharmaos_catalog.normalize import parse_strengths


def _strengths(text):
    return parse_strengths(text)


INDEX = {
    "reg": {"12345/2024": "otc_0001"},
    "gtin": {"6223002972005": "otc_0002"},
    "name": {("novapantolix", "20mg", "delayed_release_tablet"): "otc_0003"},
}


def test_registration_number_wins():
    d = decide(
        trade_name="Anything",
        strengths=[],
        form="",
        registration_no="12345/2024",
        gtin=None,
        scientific_name_raw="",
        product_index=INDEX,
    )
    assert d.outcome == "matched" and d.method == "registration"


def test_gtin_matches_when_no_registration():
    d = decide(
        trade_name="x",
        strengths=[],
        form="",
        registration_no=None,
        gtin="6223002972005",
        scientific_name_raw="",
        product_index=INDEX,
    )
    assert d.outcome == "matched" and d.product_ref == "otc_0002"


def test_name_strength_form_matches():
    d = decide(
        trade_name="Novapantolix",
        strengths=_strengths("20 mg"),
        form="Delayed Release Tablets",
        registration_no=None,
        gtin=None,
        scientific_name_raw="",
        product_index=INDEX,
    )
    assert d.outcome == "matched" and d.method == "name_strength_form"


def test_name_alone_is_rejected():
    d = decide(
        trade_name="Novapantolix",
        strengths=[],
        form="",
        registration_no=None,
        gtin=None,
        scientific_name_raw="",
        product_index=INDEX,
    )
    assert d.outcome == "rejected_name_only"


def test_strength_mismatch_is_a_conflict_not_a_match():
    d = decide(
        trade_name="Novapantolix",
        strengths=_strengths("40 mg"),
        form="Delayed Release Tablets",
        registration_no=None,
        gtin=None,
        scientific_name_raw="",
        product_index=INDEX,
    )
    assert d.outcome == "conflict"


def test_own_scientific_name_is_proposed_with_each_ingredient():
    d = decide(
        trade_name="whatever",
        strengths=[],
        form="",
        registration_no=None,
        gtin=None,
        scientific_name_raw="Dicyclomine HCl / Papain (600000 IU)",
        product_index=INDEX,
    )
    assert d.outcome == "proposed"
    assert d.ingredient_names == ("Dicyclomine HCl", "Papain")


def test_split_drops_parenthetical_noise():
    assert split_scientific_names("Papain* (6000 USP units / mg)/Sanzym SP 3500") == [
        "Papain",
        "Sanzym SP 3500",
    ]


def test_salt_free_is_for_grouping_only():
    assert salt_free("Diclofenac Potassium") == "diclofenac"


def test_ingredient_id_is_stable():
    assert (
        ingredient_id("eda", "Pantoprazole Sesquihydrate") == "ing_eda_pantoprazole_sesquihydrate"
    )
