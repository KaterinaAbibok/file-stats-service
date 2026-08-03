"""Тесты подсчёта статистики по цифрам."""
from stats import DIGITS, aggregate, digit_counts


def test_digit_counts_basic():
    counts = digit_counts("0112233344")
    assert counts["0"] == 1
    assert counts["1"] == 2
    assert counts["3"] == 3
    assert counts["4"] == 2
    assert counts["9"] == 0


def test_digit_counts_all_digits_present():
    counts = digit_counts("")
    assert set(counts) == set(DIGITS)
    assert all(v == 0 for v in counts.values())


def test_digit_counts_ignores_non_digits():
    counts = digit_counts("1a2\n3 4")
    assert counts["1"] == 1
    assert counts["2"] == 1
    assert counts["3"] == 1
    assert counts["4"] == 1
    assert sum(counts.values()) == 4


def test_digit_counts_sum_matches_length():
    content = "5" * 500
    counts = digit_counts(content)
    assert counts["5"] == 500
    assert sum(counts.values()) == 500


def test_aggregate_sums_per_file():
    a = digit_counts("111")
    b = digit_counts("122")
    total = aggregate([a, b])
    assert total["1"] == 4
    assert total["2"] == 2
    assert total["0"] == 0


def test_aggregate_empty_list():
    total = aggregate([])
    assert set(total) == set(DIGITS)
    assert all(v == 0 for v in total.values())


def test_aggregate_tolerates_missing_keys():
    # aggregate использует .get(d, 0), так что частичный словарь не ломает подсчёт
    total = aggregate([{"1": 3}, {"2": 5}])
    assert total["1"] == 3
    assert total["2"] == 5
    assert total["0"] == 0