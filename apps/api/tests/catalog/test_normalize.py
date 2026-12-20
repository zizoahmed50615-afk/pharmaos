from pharmaos_catalog.normalize import (
    canonical_form,
    canonical_strength,
    normalize_arabic,
    parse_pack,
    parse_strengths,
    strength_from_trade_name,
)


def test_strength_units_are_converted_and_kept_in_order():
    strengths = parse_strengths("460 mg / 400 mg / 4.3 ml")
    assert canonical_strength(strengths) == "460mg+400mg+4.3ml"


def test_grams_convert_to_milligrams():
    assert canonical_strength(parse_strengths("0.02 gm")) == "20mg"


def test_strength_from_trade_name():
    assert canonical_strength(strength_from_trade_name("Nerhafluks 20 mg")) == "20mg"


def test_form_is_canonical_and_keeps_release_variants_apart():
    assert canonical_form("Delayed Release Tablets") == "delayed_release_tablet"
    assert canonical_form("Film Coated Tablets") == "film_coated_tablet"
    assert canonical_form("Film Coated Tablets") != canonical_form("Delayed Release Tablets")


def test_pack_multiplies_strips_by_units():
    assert (
        parse_pack("Carton box containing 2 (Al / Al) strips, each of 7 tablets").units_total == 14
    )


def test_arabic_normalisation_folds_hamza_and_ta_marbuta():
    assert normalize_arabic("أمبيسيلين") == normalize_arabic("امبيسيلين")
    assert normalize_arabic("حبة") == normalize_arabic("حبه")
