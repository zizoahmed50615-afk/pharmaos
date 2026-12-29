from pharmaos_catalog.alarm import check_row_count


def test_first_run_is_never_held():
    assert check_row_count(None, 213).held is False


def test_small_change_passes():
    assert check_row_count(213, 220).held is False


def test_change_over_ten_percent_is_held():
    result = check_row_count(213, 150)
    assert result.held is True
    assert "محتجزة" in result.reason_ar


def test_source_returning_zero_is_held():
    assert check_row_count(213, 0).held is True
