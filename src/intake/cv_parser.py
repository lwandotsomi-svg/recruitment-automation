"""
cv_parser.py
────────────
Author: Lwando Tsomi

Extracts plain text from PDF and DOCX CV files.

Supports:
  • Local file paths
  • In-memory bytes (from downloads / multipart uploads)

Usage
-----
    from src.intake.cv_parser import CVParser

    parser = CVParser()
    text = parser.parse("/path/to/cv.pdf")
    # or
    text = parser.parse_bytes(raw_bytes, filename="cv.pdf")
"""

from __future__ import annotations

import io
import logging
import os
import re
from pathlib import Path
from typing import Union

logger = logging.getLogger(__name__)


class CVParseError(Exception):
    """Raised when a CV cannot be parsed."""


class CVParser:
    """Parse CVs in PDF or DOCX format and return cleaned plain text."""

    SUPPORTED_EXTENSIONS = {".pdf", ".docx"}

    # ── Public API ────────────────────────────────────────────────────────

    def parse(self, file_path: Union[str, Path]) -> str:
        """Parse a CV from a local file path.

        Parameters
        ----------
        file_path:
            Absolute or relative path to a .pdf or .docx file.

        Returns
        -------
        str
            Cleaned plain-text extracted from the CV.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"CV file not found: {path}")

        suffix = path.suffix.lower()
        self._check_extension(suffix, str(path))

        with open(path, "rb") as fh:
            raw_bytes = fh.read()

        return self.parse_bytes(raw_bytes, filename=path.name)

    def parse_bytes(self, raw_bytes: bytes, filename: str) -> str:
        """Parse a CV from raw bytes.

        Parameters
        ----------
        raw_bytes:
            Binary content of the file.
        filename:
            Original filename – used only to determine file type.

        Returns
        -------
        str
            Cleaned plain-text extracted from the CV.
        """
        suffix = Path(filename).suffix.lower()
        self._check_extension(suffix, filename)

        if suffix == ".pdf":
            text = self._parse_pdf(raw_bytes)
        else:
            text = self._parse_docx(raw_bytes)

        return self._clean_text(text)

    # ── Private helpers ───────────────────────────────────────────────────

    @staticmethod
    def _check_extension(suffix: str, name: str) -> None:
        if suffix not in CVParser.SUPPORTED_EXTENSIONS:
            raise CVParseError(
                f"Unsupported file type '{suffix}' for '{name}'. "
                f"Supported: {CVParser.SUPPORTED_EXTENSIONS}"
            )

    @staticmethod
    def _parse_pdf(raw_bytes: bytes) -> str:
        """Extract text from a PDF using pdfplumber."""
        try:
            import pdfplumber
        except ImportError as exc:
            raise CVParseError(
                "pdfplumber is not installed. Run: pip install pdfplumber"
            ) from exc

        pages_text: list[str] = []
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            for page in pdf.pages:
                extracted = page.extract_text()
                if extracted:
                    pages_text.append(extracted)

        if not pages_text:
            logger.warning("pdfplumber extracted no text – CV may be image-based.")
            raise CVParseError(
                "No readable text found in PDF. "
                "Ensure the CV is not a scanned image without OCR."
            )
        return "\n".join(pages_text)

    @staticmethod
    def _parse_docx(raw_bytes: bytes) -> str:
        """Extract text from a DOCX file using python-docx."""
        try:
            from docx import Document
        except ImportError as exc:
            raise CVParseError(
                "python-docx is not installed. Run: pip install python-docx"
            ) from exc

        doc = Document(io.BytesIO(raw_bytes))
        paragraphs = [para.text for para in doc.paragraphs if para.text.strip()]

        # Also extract tables (some CVs use table layouts)
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        paragraphs.append(cell.text.strip())

        return "\n".join(paragraphs)

    @staticmethod
    def _clean_text(text: str) -> str:
        """Normalise whitespace and remove non-printable characters."""
        # Replace common ligatures
        text = text.replace("\ufb01", "fi").replace("\ufb02", "fl")
        # Collapse multiple blank lines
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Collapse multiple spaces
        text = re.sub(r" {2,}", " ", text)
        # Strip leading/trailing whitespace per line
        lines = [line.strip() for line in text.splitlines()]
        return "\n".join(lines).strip()
