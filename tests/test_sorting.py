from daol_mes.sorting import natural_key


def test_numeric_codes_sort_by_number():
    codes = ["10", "2", "1", "11", "9", "100"]
    assert sorted(codes, key=natural_key) == ["1", "2", "9", "10", "11", "100"]


def test_mixed_codes_digits_before_text_and_case_insensitive():
    codes = ["P10", "P9", "p1", "10", "2", "DEMO1203"]
    assert sorted(codes, key=natural_key) == ["2", "10", "DEMO1203", "p1", "P9", "P10"]


def test_leading_zeros_and_empty():
    assert sorted(["P010", "P09", ""], key=natural_key) == ["", "P09", "P010"]
