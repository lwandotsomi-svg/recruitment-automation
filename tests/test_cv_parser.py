"""
test_cv_parser.py
──────────────────
Unit tests for the CVParser module.
"""

import io
import pytest
from unittest.mock import MagicMock, patch

from src.intake.cv_parser import CVParser, CVParseError


@pytest.fixture
def parser():
    return CVParser()


class TestCheckExtension:
    def test_pdf_accepted(self, parser):
        # Should not raise
        parser._check_extension(".pdf", "cv.pdf")

    def test_docx_accepted(self, parser):
        parser._check_extension(".docx", "cv.docx")

    def test_doc_rejected(self, parser):
        """Legacy binary .doc is not supported (python-docx raises BadZipFile on them)."""
        with pytest.raises(CVParseError, match="Unsupported file type"):
            parser._check_extension(".doc", "cv.doc")

    def test_txt_rejected(self, parser):
        with pytest.raises(CVParseError, match="Unsupported file type"):
            parser._check_extension(".txt", "cv.txt")

    def test_exe_rejected(self, parser):
        with pytest.raises(CVParseError):
            parser._check_extension(".exe", "malware.exe")


class TestCleanText:
    def test_collapses_blank_lines(self):
        raw = "line1\n\n\n\n\nline2"
        cleaned = CVParser._clean_text(raw)
        assert "\n\n\n" not in cleaned

    def test_strips_leading_trailing_whitespace_per_line(self):
        raw = "  hello  \n  world  "
        cleaned = CVParser._clean_text(raw)
        assert cleaned == "hello\nworld"

    def test_replaces_ligatures(self):
        raw = "\ufb01gure \ufb02oor"
        cleaned = CVParser._clean_text(raw)
        assert "fi" in cleaned
        assert "fl" in cleaned


class TestParsePDF:
    def test_raises_on_image_pdf(self, parser):
        """A PDF with no extractable text should raise CVParseError."""
        mock_page = MagicMock()
        mock_page.extract_text.return_value = None

        mock_pdf = MagicMock()
        mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
        mock_pdf.__exit__ = MagicMock(return_value=False)
        mock_pdf.pages = [mock_page]

        with patch("pdfplumber.open", return_value=mock_pdf):
            with pytest.raises(CVParseError, match="No readable text"):
                parser._parse_pdf(b"fake_pdf_bytes")

    def test_concatenates_pages(self, parser):
        mock_page1 = MagicMock()
        mock_page1.extract_text.return_value = "Page one text"
        mock_page2 = MagicMock()
        mock_page2.extract_text.return_value = "Page two text"

        mock_pdf = MagicMock()
        mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
        mock_pdf.__exit__ = MagicMock(return_value=False)
        mock_pdf.pages = [mock_page1, mock_page2]

        with patch("pdfplumber.open", return_value=mock_pdf):
            text = parser._parse_pdf(b"fake_pdf_bytes")

        assert "Page one text" in text
        assert "Page two text" in text


class TestParseBytes:
    def test_unknown_extension_raises(self, parser):
        with pytest.raises(CVParseError):
            parser.parse_bytes(b"data", filename="notes.txt")

    def test_pdf_dispatched_to_parse_pdf(self, parser):
        with patch.object(parser, "_parse_pdf", return_value="pdf content") as mock_pdf:
            result = parser.parse_bytes(b"bytes", filename="cv.pdf")
        mock_pdf.assert_called_once()
        assert result == "pdf content"

    def test_docx_dispatched_to_parse_docx(self, parser):
        with patch.object(parser, "_parse_docx", return_value="docx content") as mock_docx:
            result = parser.parse_bytes(b"bytes", filename="cv.docx")
        mock_docx.assert_called_once()
        assert result == "docx content"
