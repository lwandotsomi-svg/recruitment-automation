"""
helpers.py
──────────
Author: Lwando Tsomi

Shared utilities used across modules.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)


def download_file(url: str, max_size_mb: float = 10) -> tuple[bytes, str]:
    """Download a file from a URL and return (bytes, guessed_filename).

    Parameters
    ----------
    url:
        Direct-download URL (Google Drive, Typeform CDN, etc.).
    max_size_mb:
        Reject files larger than this threshold to prevent memory issues.

    Returns
    -------
    bytes
        Raw file content.
    str
        Filename extracted from Content-Disposition or URL.
    """
    max_bytes = int(max_size_mb * 1024 * 1024)
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(
            f"Disallowed URL scheme '{parsed.scheme}': only HTTPS downloads are permitted."
        )
    try:
        with requests.get(url, stream=True, timeout=30) as resp:
            resp.raise_for_status()

            # Validate size from Content-Length header if available
            content_length = int(resp.headers.get("Content-Length", 0))
            if content_length > max_bytes:
                raise ValueError(
                    f"File too large: {content_length / 1024 / 1024:.1f} MB "
                    f"(max {max_size_mb} MB)"
                )

            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"File exceeds {max_size_mb} MB size limit while streaming."
                    )
                chunks.append(chunk)

            raw_bytes = b"".join(chunks)

        filename = _extract_filename(resp.headers.get("Content-Disposition", ""), url)
        return raw_bytes, filename

    except requests.RequestException as exc:
        raise IOError(f"Failed to download file from {url}: {exc}") from exc


def _extract_filename(content_disposition: str, url: str) -> str:
    """Extract filename from Content-Disposition or fall back to URL path."""
    if content_disposition:
        match = re.search(r'filename[^;=\n]*=\s*["\']?([^"\';\n]+)', content_disposition)
        if match:
            return match.group(1).strip()
    # Fall back to URL path
    path_part = url.split("?")[0].split("/")[-1]
    return path_part if path_part else "cv.pdf"


def sanitise_filename(filename: str) -> str:
    """Remove potentially unsafe characters from a filename."""
    # Strip directory components first to prevent traversal attacks
    safe = Path(filename).name
    # Allow only alphanumerics, dots, hyphens, underscores
    safe = re.sub(r"[^\w.\-]", "_", safe)
    # Collapse any remaining consecutive dots (e.g. ".." leftover from stripping)
    safe = re.sub(r"\.{2,}", "_", safe)
    return safe or "file"


def setup_logging(level: str = "INFO") -> None:
    """Configure root logger with a sensible format."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
