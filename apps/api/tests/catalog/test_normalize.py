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


def test_the_mirror_does_not_fold_what_the_sql_does_not_fold():
    """The boundaries that used to differ between this function and 20260711000300.

    This copy folded ؤ to و and ئ to ي and lowercased and stripped punctuation while the database's
    copy did
    none of that, and the only test above asserted the two rules both copies share - so a green test
    measured a
    mirror while the product's function behaved differently. Each assertion here is one of the
    differences, and
    the SQL's own behaviour is what they assert (the SQL is the definition:
    20260711000300_catalog_schema.sql).
    """
    # waw/yeh hamza: the SQL's translate map is 'أإآٱىة' -> 'اااايه' and does not contain them.
    assert normalize_arabic("مؤمن") == "مؤمن"
    assert normalize_arabic("ئ") == "ئ"
    # a bare hamza is not dropped (arabic_search_fold drops it; normalize_arabic does not).
    assert normalize_arabic("دواء") == "دواء"
    # digits are untouched: no Arabic-Indic folding.
    assert normalize_arabic("٥٠٠") == "٥٠٠"
    # no case folding, no punctuation stripping, no NFKC: the SQL function does none of them.
    assert normalize_arabic("Augmentin 625") == "Augmentin 625"
    assert normalize_arabic("أ-ب") == "ا-ب"
    # and the rules it does apply, in the SQL's own order.
    assert normalize_arabic("أإآٱ") == "اااا"
    assert normalize_arabic("ى") == "ي"
    assert normalize_arabic("ـمـ") == "م"
    assert normalize_arabic("مُحَمَّد") == "محمد"
