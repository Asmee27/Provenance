from app.utils.text_normalization import normalize_text


def test_normalize_empty_and_whitespace_only() -> None:
    assert normalize_text("") == ""
    assert normalize_text("   \t\r\n  \u00a0 ") == ""


def test_normalize_unicode_and_zero_width_characters() -> None:
    raw = "\ufeffFastAPI\u00a0implements\u200b ﬁle upload\u200c in ＡＰＩ."
    assert normalize_text(raw) == "FastAPI implements file upload in API."


def test_normalize_line_endings_spaces_and_paragraphs() -> None:
    raw = "  Line one\t\twith   spaces  \r\n\r\n\r\n\r\nLine   two\rLine three  "
    assert normalize_text(raw) == "Line one with spaces\n\nLine two\nLine three"
