class InvalidPhone(ValueError):
    """Raised when a phone number is invalid or cannot be normalized to 10 digits."""
    pass


DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def normalize_phone(raw: str) -> str:
    """
    Normalizes a phone number to exactly 10 digits.

    - Converts Devanagari numerals to ASCII digits.
    - Removes whitespace, dashes, dots, and brackets.
    - Strips leading +91, 91, or 0.
    - Returns exactly 10 digits or raises InvalidPhone.
    """
    if not raw or not isinstance(raw, str):
        raise InvalidPhone("Phone number must be a non-empty string.")

    # 1. Convert Devanagari digits to ASCII
    cleaned = raw.translate(DEVANAGARI_DIGITS).strip()

    # 2. Remove common formatting characters
    for char in " -()[]{}./\\":
        cleaned = cleaned.replace(char, "")

    # 3. Strip leading +91 or +
    if cleaned.startswith("+91"):
        cleaned = cleaned[3:]
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:]

    # 4. Strip leading 91 if it's a 12-digit number (e.g. 919826123456)
    if cleaned.startswith("91") and len(cleaned) == 12:
        cleaned = cleaned[2:]

    # 5. Strip leading 0 if it's an 11-digit number (e.g. 09826123456)
    if cleaned.startswith("0") and len(cleaned) == 11:
        cleaned = cleaned[1:]

    # 6. Validate exactly 10 digits
    if len(cleaned) != 10 or not cleaned.isdigit():
        raise InvalidPhone(
            f"Invalid phone number '{raw}': expected 10 digits, got '{cleaned}'."
        )

    return cleaned
