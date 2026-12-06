"""US identifier validators and rules (SSA, IRS, NANP, ABA, USPS Publication 28)."""

from pii_roundtrip import checksums as ids
from pii_roundtrip import rules


def found(text: str) -> dict[str, str]:
    return {text[h.start : h.end]: h.type for h in rules.find(text, "en-GB")}


def test_ssn_structure():
    assert ids.is_valid_ssn("123-45-6789")
    for bad in ("000-12-3456", "666-12-3456", "900-12-3456", "123-00-4567", "123-45-0000", "12-345-678"):
        assert not ids.is_valid_ssn(bad), bad


def test_itin_ranges():
    assert ids.is_valid_itin("912-78-1234")
    assert ids.is_valid_itin("900-50-0000")
    assert not ids.is_valid_itin("912-66-1234")  # 66-69 are not issued as ITIN
    assert not ids.is_valid_itin("812-78-1234")


def test_aba_checksum():
    assert ids.is_valid_aba("021000021")  # published routing number of a Federal Reserve district bank
    assert not ids.is_valid_aba("021000022")
    assert not ids.is_valid_aba("991000021")  # prefix outside the assigned ranges


def test_nanp():
    assert ids.is_valid_nanp("(415) 555-0199")
    assert ids.is_valid_nanp("+1 212 555 0147 ext. 12")
    assert not ids.is_valid_nanp("(115) 555-0199")  # area code cannot start with 1
    assert not ids.is_valid_nanp("(411) 555-0199")  # N11 service code


def test_us_rules_in_text():
    f = found(
        "SSN 123-45-6789, ITIN 912-78-1234, tel. (415) 555-0199 ext. 12. "
        "Lives at 608 Lane Mission, Apt 4B, Woodmouth, MI 49228. Routing number 021000021, "
        "account number 000123456789. Driver's license (FL): S530-4605-1234-0. PO Box 1234."
    )
    assert f["123-45-6789"] == "SSN"
    assert f["912-78-1234"] == "ITIN"
    assert f["(415) 555-0199 ext. 12"] == "PHONE"
    assert "608 Lane Mission, Apt 4B" in f and "Woodmouth, MI 49228" in f
    assert "021000021" in f and "000123456789" in f
    assert "S530-4605-1234-0" in f
    assert "PO Box 1234" in f


def test_us_rules_leave_ordinary_numbers():
    f = found("Invoice INV-48213, amount due $1,250.00, blood pressure 128/82, Form W-4 OMB No. 1545-0074.")
    assert not f, f


def test_us_switch():
    saved = rules.US_ENABLED
    rules.US_ENABLED = False
    try:
        assert "Woodmouth, MI 49228" not in found("Woodmouth, MI 49228")
    finally:
        rules.US_ENABLED = saved
