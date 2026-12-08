"""Unit tests for IBAN and BIC validation (ISO 13616 mod 97, ISO 9362)."""
import pytest

from service.iban import is_valid_bic, is_valid_iban, normalize_iban


@pytest.mark.parametrize("iban", [
    "DE89370400440532013000",
    "GB82WEST12345698765432",
    "CZ6508000000192000145399",
    "SK3112000000198742637541",
    "AT611904300234573201",
    "NL91ABNA0417164300",
    "FR1420041010050500013M02606",
])
def test_valid_iban(iban):
    assert is_valid_iban(iban)


@pytest.mark.parametrize("iban, why", [
    ("DE88370400440532013000", "wrong check digits"),
    ("DE8937040044053201300", "one character short for DE"),
    ("DE893704004405320130000", "one character long for DE"),
    ("XX89370400440532013000", "unknown country"),
    ("", "empty"),
    ("DE89 3704 0044 0532 0130 0!", "invalid character"),
])
def test_invalid_iban(iban, why):
    assert not is_valid_iban(iban), why


def test_iban_in_print_format_is_accepted():
    # IBANs are printed in groups of four and people type them in lower case.
    assert is_valid_iban("de89 3704 0044 0532 0130 00")


def test_normalize_removes_spaces_and_upper_cases():
    assert normalize_iban(" de89 3704 0044 0532 0130 00 ") == "DE89370400440532013000"


@pytest.mark.parametrize("bic", ["COBADEFFXXX", "COBADEFF", "GIBACZPX", "KOMBCZPPXXX"])
def test_valid_bic(bic):
    assert is_valid_bic(bic)


@pytest.mark.parametrize("bic", ["COBADEF", "COBADEFFXX", "COBA1EFF", "cobadeff", "COBADEFFXXXX"])
def test_invalid_bic(bic):
    assert not is_valid_bic(bic)
