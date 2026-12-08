"""IBAN and BIC validation (ISO 13616 / ISO 9362)."""
import re

# Length of the full IBAN per country (subset of the SEPA area used in this project).
IBAN_LENGTHS = {
    "AT": 20, "BE": 16, "CZ": 24, "DE": 22, "ES": 24, "FR": 27,
    "GB": 22, "HU": 28, "IT": 27, "NL": 18, "PL": 28, "SK": 24,
}

_IBAN_SHAPE = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{8,30}$")
_BIC_SHAPE = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")


def normalize_iban(value: str) -> str:
    """Remove spaces and upper-case, as IBANs are often printed in groups of four."""
    return value.replace(" ", "").upper()


def is_valid_iban(value: str) -> bool:
    iban = normalize_iban(value)
    if not _IBAN_SHAPE.match(iban):
        return False
    expected_length = IBAN_LENGTHS.get(iban[:2])
    if expected_length is None or len(iban) != expected_length:
        return False
    # Move the first four characters to the end, turn letters into numbers (A=10 ... Z=35)
    # and check that the result modulo 97 is 1.
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


def is_valid_bic(value: str) -> bool:
    return bool(_BIC_SHAPE.match(value))
