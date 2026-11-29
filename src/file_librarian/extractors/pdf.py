"""PDF text (RF-04, RF-27).

Uses pypdf, a pure-Python parser. At most ``MAX_PAGES`` pages are read, and
reading stops once ``max_chars`` are collected. pypdf caps what one stream may
decompress (75 MB); on top of that, reading stops after ``TIME_BUDGET``
seconds of text extraction, checked at every content operator pypdf visits
(forms included), so a page built to be slow is cut short and the text read
before it is kept. A PDF that needs a password
raises ``ExtractionError``; a scanned PDF with no text layer returns ``None``
(its first pages are then read with OCR on this Mac, ``extractors/ocr.py``,
and with ``vision.enabled`` they may go to the model: ``extractors/visual.py``,
RF-26).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError, PyPdfError

from file_librarian.extractors import register
from file_librarian.extractors.base import (
    ExtractionError,
    ProtectedError,
    TooSlowError,
    check_time,
    time_left,
)

MAX_PAGES = 20
TIME_BUDGET = 5.0
"""Seconds of text extraction per PDF."""


class _OutOfTime(Exception):
    pass


# pypdf logs every quirk of malformed files as a warning; they are expected here.
logging.getLogger("pypdf").setLevel(logging.ERROR)


class PdfExtractor:
    extensions = frozenset({".pdf"})

    def extract(self, path: Path, max_chars: int) -> str | None:
        try:
            reader = PdfReader(path, strict=False)
            if reader.is_encrypted and not reader.decrypt(""):
                raise ProtectedError("password-protected PDF")
            pieces: list[str] = []
            collected = 0
            left = time_left()
            budget = TIME_BUDGET if left is None else min(TIME_BUDGET, left)
            deadline = time.monotonic() + budget

            def in_time(*_args: object) -> None:
                if time.monotonic() > deadline:
                    raise _OutOfTime

            for page in reader.pages[:MAX_PAGES]:
                if time.monotonic() > deadline:
                    break  # decoding a page's content comes before its operators
                check_time()
                try:
                    text = page.extract_text(visitor_operand_before=in_time) or ""
                except _OutOfTime:
                    break
                pieces.append(text)
                collected += len(text)
                if collected >= max_chars:
                    break
        except (ExtractionError, TooSlowError):  # ProtectedError among them
            raise
        except (PdfReadError, PyPdfError, OSError, ValueError, KeyError, TypeError) as exc:
            raise ExtractionError(f"cannot read PDF: {exc}") from exc
        except Exception as exc:  # pypdf can raise almost anything on hostile input
            raise ExtractionError(f"cannot read PDF ({type(exc).__name__})") from exc
        text = "\n".join(p.strip() for p in pieces if p.strip())
        return text[:max_chars] or None


register(PdfExtractor())
