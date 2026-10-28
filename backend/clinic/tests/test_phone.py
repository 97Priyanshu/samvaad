import pytest

from clinic.services.phone import InvalidPhone, normalize_phone


class TestNormalizePhone:
    def test_phone_with_plus_91_and_spaces(self):
        assert normalize_phone("+91 98261 23456") == "9826123456"

    def test_phone_with_leading_zero_and_dash(self):
        assert normalize_phone("098261-23456") == "9826123456"

    def test_phone_with_devanagari_numerals(self):
        assert normalize_phone("९८२६१२३४५६") == "9826123456"

    def test_too_short_number_raises_invalid_phone(self):
        with pytest.raises(InvalidPhone):
            normalize_phone("98261")

    def test_too_long_number_raises_invalid_phone(self):
        with pytest.raises(InvalidPhone):
            normalize_phone("98261234567890")

    def test_empty_or_none_raises_invalid_phone(self):
        with pytest.raises(InvalidPhone):
            normalize_phone("")
        with pytest.raises(InvalidPhone):
            normalize_phone(None)

    def test_phone_with_brackets_and_dots(self):
        assert normalize_phone("(0982) 61.23456") == "9826123456"

    def test_phone_with_91_prefix_12_digits(self):
        assert normalize_phone("919826123456") == "9826123456"

    def test_plain_10_digits(self):
        assert normalize_phone("9826123456") == "9826123456"

    def test_alphanumeric_raises_invalid_phone(self):
        with pytest.raises(InvalidPhone):
            normalize_phone("98261abcd0")
