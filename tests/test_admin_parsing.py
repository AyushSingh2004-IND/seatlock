import pytest

from routes.admin import parse_int, parse_money


def test_rupees_become_exact_paise():
    assert parse_money("499.99", "Price") == 49999
    assert parse_money("300", "Price") == 30000
    assert parse_money("  10  ", "Price") == 1000


@pytest.mark.parametrize("bad", ["abc", "", "0", "-5", "NaN", "Infinity", "100001"])
def test_bad_prices_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_money(bad, "Price")


def test_none_price_is_rejected():
    with pytest.raises(ValueError):
        parse_money(None, "Price")


def test_whole_numbers_within_range_are_accepted():
    assert parse_int("5", "Rows", 1, 26) == 5


@pytest.mark.parametrize("bad", ["abc", "", "0", "27", "2.5"])
def test_bad_whole_numbers_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_int(bad, "Rows", 1, 26)