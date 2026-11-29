"""Plain text, Markdown, CSV and source code (RF-04)."""

from __future__ import annotations

import codecs
from pathlib import Path

from file_librarian.extractors import register
from file_librarian.extractors.base import ExtractionError, PartKind, Parts

TEXT_EXTENSIONS = frozenset(
    {
        # prose and data
        ".txt", ".text", ".md", ".markdown", ".rst", ".csv", ".tsv", ".log",
        ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
        ".xml", ".html", ".htm", ".tex", ".srt", ".vtt", ".ics", ".vcf",
        # source code
        ".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java",
        ".kt", ".swift", ".c", ".h", ".cpp", ".hpp", ".cc", ".cs", ".rb",
        ".php", ".sh", ".bash", ".zsh", ".sql", ".r", ".lua", ".pl", ".scala",
        ".css", ".scss", ".vue", ".svelte", ".ipynb",
    }
)  # fmt: skip

_SNIFF = 8192


LINES_PER_PART = 50
"""Plain text is kept in parts of this many lines, each numbered by its first line."""


class TextExtractor:
    extensions = TEXT_EXTENSIONS

    def extract(self, path: Path, max_chars: int) -> str | None:
        return self.extract_parts(path, max_chars).text

    def extract_parts(self, path: Path, max_chars: int) -> Parts:
        try:
            with path.open("rb") as fh:
                raw = fh.read(max_chars * 4 + 4)
        except OSError as exc:
            raise ExtractionError(str(exc)) from exc
        if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = raw.decode("utf-16", errors="replace")
        else:
            if b"\0" in raw[:_SNIFF]:
                return Parts(None)  # binary despite the extension
            text = raw.decode("utf-8-sig", errors="replace")
        complete = len(raw) <= max_chars * 4 and len(text) <= max_chars
        cut = text[:max_chars]
        stripped = cut.strip()
        first = cut[: len(cut) - len(cut.lstrip())].count("\n") + 1
        lines = stripped.split("\n") if stripped else []
        items: list[tuple[PartKind, int, str]] = []
        for start in range(0, len(lines), LINES_PER_PART):
            chunk = "\n".join(lines[start : start + LINES_PER_PART])
            if chunk.strip():
                items.append(("line", first + start, chunk))
        return Parts(
            stripped or None, tuple(items), None, complete, None if complete else "chars_cap"
        )


register(TextExtractor())
