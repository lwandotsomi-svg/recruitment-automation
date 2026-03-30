"""
tests/test_helpers.py
──────────────────────
Unit tests for src/utils/helpers.py.
Network calls are mocked with the `responses` library.
"""
from __future__ import annotations

import pytest
import responses as resp_lib

from src.utils.helpers import (
    _extract_filename,
    download_file,
    sanitise_filename,
)


# ── download_file – SSRF guard ────────────────────────────────────────────────

class TestDownloadFileSSRF:
    def test_http_url_raises(self):
        with pytest.raises(ValueError, match="only HTTPS"):
            download_file("http://evil.com/cv.pdf")

    def test_ftp_url_raises(self):
        with pytest.raises(ValueError, match="only HTTPS"):
            download_file("ftp://files.example.com/cv.pdf")

    def test_file_scheme_raises(self):
        with pytest.raises(ValueError, match="only HTTPS"):
            download_file("file:///etc/passwd")

    def test_no_scheme_raises(self):
        with pytest.raises(ValueError, match="only HTTPS"):
            download_file("//example.com/cv.pdf")


# ── download_file – happy path ────────────────────────────────────────────────

class TestDownloadFileHappyPath:
    @resp_lib.activate
    def test_returns_bytes_and_filename(self):
        content = b"%PDF-1.4 fake content"
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/uploads/my_cv.pdf",
            body=content,
            status=200,
            headers={},
        )
        data, filename = download_file("https://cdn.example.com/uploads/my_cv.pdf")
        assert data == content
        assert filename == "my_cv.pdf"

    @resp_lib.activate
    def test_uses_content_disposition_filename(self):
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/download?id=123",
            body=b"content",
            status=200,
            headers={"Content-Disposition": 'attachment; filename="resume.pdf"'},
        )
        _, filename = download_file("https://cdn.example.com/download?id=123")
        assert filename == "resume.pdf"

    @resp_lib.activate
    def test_falls_back_to_cv_pdf_on_no_filename(self):
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/",
            body=b"content",
            status=200,
            headers={},
        )
        _, filename = download_file("https://cdn.example.com/")
        assert filename == "cv.pdf"


# ── download_file – size enforcement ─────────────────────────────────────────

class TestDownloadFileSizeLimit:
    @resp_lib.activate
    def test_rejects_large_content_length_header(self):
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/huge.pdf",
            body=b"x" * 100,
            status=200,
            headers={"Content-Length": str(20 * 1024 * 1024)},  # 20 MB
        )
        with pytest.raises(ValueError, match="File too large"):
            download_file("https://cdn.example.com/huge.pdf", max_size_mb=10)

    @resp_lib.activate
    def test_rejects_streaming_overrun(self):
        # No Content-Length, but body is oversized when streamed
        big_body = b"x" * (2 * 1024 * 1024 + 1)  # 2 MB + 1 byte
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/stream.pdf",
            body=big_body,
            status=200,
        )
        with pytest.raises(ValueError, match="size limit"):
            download_file("https://cdn.example.com/stream.pdf", max_size_mb=2)


# ── download_file – HTTP errors ───────────────────────────────────────────────

class TestDownloadFileHTTPError:
    @resp_lib.activate
    def test_404_raises_ioerror(self):
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/missing.pdf",
            body=b"Not Found",
            status=404,
        )
        with pytest.raises(IOError, match="Failed to download"):
            download_file("https://cdn.example.com/missing.pdf")

    @resp_lib.activate
    def test_500_raises_ioerror(self):
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/error.pdf",
            body=b"Server Error",
            status=500,
        )
        with pytest.raises(IOError):
            download_file("https://cdn.example.com/error.pdf")

    @resp_lib.activate
    def test_connection_error_raises_ioerror(self):
        import requests as _req
        resp_lib.add(
            resp_lib.GET,
            "https://cdn.example.com/cv.pdf",
            body=_req.ConnectionError("network error"),
        )
        with pytest.raises(IOError, match="Failed to download"):
            download_file("https://cdn.example.com/cv.pdf")


# ── _extract_filename ─────────────────────────────────────────────────────────

class TestExtractFilename:
    def test_double_quoted_content_disposition(self):
        cd = 'attachment; filename="my resume.pdf"'
        assert _extract_filename(cd, "https://x.com/1") == "my resume.pdf"

    def test_single_quoted_content_disposition(self):
        cd = "attachment; filename='cv_2026.pdf'"
        name = _extract_filename(cd, "https://x.com/1")
        assert name == "cv_2026.pdf"

    def test_no_content_disposition_uses_url(self):
        name = _extract_filename("", "https://cdn.example.com/uploads/alice_cv.pdf")
        assert name == "alice_cv.pdf"

    def test_url_with_query_string_ignored(self):
        name = _extract_filename("", "https://cdn.example.com/file.pdf?token=abc")
        assert name == "file.pdf"

    def test_no_filename_fallback(self):
        name = _extract_filename("", "https://cdn.example.com/")
        assert name == "cv.pdf"


# ── sanitise_filename ─────────────────────────────────────────────────────────

class TestSanitiseFilename:
    def test_clean_name_unchanged(self):
        assert sanitise_filename("cv_alice.pdf") == "cv_alice.pdf"

    def test_spaces_replaced(self):
        result = sanitise_filename("alice cv 2026.pdf")
        assert " " not in result

    def test_directory_traversal_blocked(self):
        result = sanitise_filename("../../etc/passwd")
        assert "/" not in result
        assert "\\" not in result
        assert ".." not in result

    def test_special_chars_replaced(self):
        result = sanitise_filename("cv <script>.pdf")
        assert "<" not in result
        assert ">" not in result

    def test_empty_name_returns_file(self):
        result = sanitise_filename("")
        assert result == "file"

    def test_only_unsafe_chars_returns_file(self):
        result = sanitise_filename("!@#$%^&*()")
        assert len(result) > 0
