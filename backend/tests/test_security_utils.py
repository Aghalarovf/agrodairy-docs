from pathlib import Path

import pytest

from app.auth.ad_provider import escape_ldap_filter
from app.core.security import hash_password, validate_password_policy, verify_password
from app.utils.files import parse_page_ranges, sanitize_display_filename, validate_pdf_file


def test_password_hashing_and_policy() -> None:
    validate_password_policy("AgroDairy!2026")
    with pytest.raises(ValueError):
        validate_password_policy("weakpass")

    hashed = hash_password("AgroDairy!2026")
    assert verify_password("AgroDairy!2026", hashed)
    assert not verify_password("wrong", hashed)


def test_ldap_injection_escaping() -> None:
    payload = r"admin*)(|(uid=*"
    escaped = escape_ldap_filter(payload)
    assert "*" not in escaped
    assert "(" not in escaped
    assert ")" not in escaped


def test_filename_sanitization_and_signature_check(tmp_path: Path) -> None:
    assert sanitize_display_filename("../../etc/passwd\n.pdf") == "passwd_.pdf"

    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_bytes(b"<html><script>alert(1)</script></html>")
    with pytest.raises(ValueError):
        validate_pdf_file(fake_pdf)


def test_page_ranges() -> None:
    assert parse_page_ranges("1-3, 5, 2", 6) == [0, 1, 2, 4]
    with pytest.raises(ValueError):
        parse_page_ranges("1-10", 5)
