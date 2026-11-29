"""The pages ``flib ui --open`` can name.

Apart from the server so the command line can offer the choice without importing
the server (and everything it serves) at start-up.
"""

from __future__ import annotations

from enum import StrEnum


class Page(StrEnum):
    """Pages ``--open`` can name (a fixed choice on the command line too)."""

    STATUS = "status"
    REVIEW = "review"
    SEARCH = "search"
    ACTIVITY = "activity"
    SETTINGS = "settings"
