"""Dates, times, numbers and money as the interface shows them, per language (#126).

Display only: CSV exports, addresses, form values a browser fills (``<input
type=date>``) and the configuration file keep their machine formats. Written out
here rather than taken from the process's locale: ``locale.setlocale`` is
process-wide and not thread-safe, and the server answers in threads.

- English: ``2026-11-25 22:48``, ``US$ 0.0123``, ``BRL 1,234.56`` on the command line;
  the pages write a date for people (``page_day``: ``25 Nov 2026``, ``page_period``:
  ``Nov 2026``), and keep ISO inside file names and machine formats.
- pt-BR: ``25/11/2026 22:48``, a decimal comma and a dot for thousands,
  ``R$ 1.234,56``, ``US$ 12,34`` (other currencies by their code: ``EUR 1.234,56``).

**Reading an amount typed in a form** (``parse_amount``): a cost cap on Settings, the
amounts of Search's filters. Up to four digits (twelve for Search), then optionally
one separator, ``.`` or ``,``, and one to four digits of decimals; in either
language both separators are read as the decimal point, so ``3,00`` and ``3.00``
are both three. A separator followed by exactly three digits is refused when it
is the language's thousands separator (``1.234`` in pt-BR, ``1,234`` in English):
it could mean a thousand and some or a little over one, and guessing could save
the wrong number. No thousands separators otherwise, no sign (``+`` or ``-``), no
exponent, no spaces inside.

**The terminal** (#141): ``later`` keeps a formatted value as a parameter that is
shown in the language of the message it is in, so a line printed in pt-BR is
written to a run's log in English. ``width``, ``ljust`` and ``rjust`` pad columns
by the width a terminal gives the text (an accented letter written as two code
points is one column, a wide character two), never by ``len``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from file_librarian.fields import exponent, format_amount
from file_librarian.i18n import Lang, current

DECIMAL: dict[Lang, str] = {"en": ".", "pt-BR": ","}
GROUP: dict[Lang, str] = {"en": ",", "pt-BR": "."}
SYMBOLS: dict[Lang, dict[str, str]] = {"en": {}, "pt-BR": {"BRL": "R$", "USD": "US$"}}
"""Currencies shown with a symbol rather than their code."""

WEEKDAYS: dict[Lang, tuple[str, ...]] = {
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "pt-BR": (
        "segunda-feira",
        "terça-feira",
        "quarta-feira",
        "quinta-feira",
        "sexta-feira",
        "sábado",
        "domingo",
    ),
}
SHORT_WEEKDAYS: dict[Lang, tuple[str, ...]] = {
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    "pt-BR": ("seg", "ter", "qua", "qui", "sex", "sáb", "dom"),
}
MONTHS: dict[Lang, tuple[str, ...]] = {
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
    "pt-BR": (
        "janeiro",
        "fevereiro",
        "março",
        "abril",
        "maio",
        "junho",
        "julho",
        "agosto",
        "setembro",
        "outubro",
        "novembro",
        "dezembro",
    ),
}


SHORT_MONTHS: dict[Lang, tuple[str, ...]] = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "pt-BR": ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"),
}


def _lang(lang: Lang | None) -> Lang:
    return current() if lang is None else lang


def decimal(value: Decimal | float | int, places: int, lang: Lang | None = None) -> str:
    """``value`` with ``places`` decimals and no thousands separator: ``0.0123``, ``0,0123``.

    A float is rounded as ``f"{value:.4f}"`` rounds its binary value, which is what
    the command line and its logs always printed (``0.00285`` gives ``0.0029``,
    ``5e-05`` gives ``0.0001``); both languages round alike (#141)."""
    if isinstance(value, float):
        text = f"{value:.{places}f}"
    else:
        text = f"{Decimal(str(value)):.{places}f}"
    return text.replace(".", DECIMAL[_lang(lang)])


def grouped(value: Decimal, places: int, lang: Lang | None = None) -> str:
    """``value`` with thousands separators: ``1,234.56``, ``1.234,56``."""
    lang = _lang(lang)
    text = f"{value:,.{places}f}"
    return text.translate({ord(","): GROUP[lang], ord("."): DECIMAL[lang]})


def usd(value: float, places: int = 4, lang: Lang | None = None) -> str:
    """A cost flib estimated: ``US$ 0.0123`` (``US$ 0,0123``)."""
    return f"US$ {decimal(value, places, lang)}"


def page_usd(value: float, places: int = 4, lang: Lang | None = None) -> str:
    """A cost flib estimated, on a page: ``USD 0.0123`` in English, the same notation as
    an amount read in a document (``USD 48.00``); ``US$ 0,0123`` in pt-BR. The command
    line keeps ``usd``."""
    code = "USD" if _lang(lang) == "en" else "US$"
    return f"{code} {decimal(value, places, lang)}"


def page_cost(value: float, lang: Lang | None = None) -> str:
    """A run's or a day's cost, on a page: to the cent (``USD 0.42``), and a cost below
    one cent as such (``< USD 0.01``; ``< US$ 0,01``), not as four decimals of noise.
    A sum over many runs keeps ``page_usd``."""
    if 0 < value < 0.01:
        return f"< {page_usd(0.01, 2, lang)}"
    return page_usd(value, 2, lang)


def amount(minor: int, currency: str, lang: Lang | None = None) -> str:
    """An amount read in a document: ``BRL 1,234.56`` in English (as ``flib`` prints it),
    ``R$ 1.234,56`` in pt-BR."""
    lang = _lang(lang)
    if lang == "en":
        return format_amount(minor, currency)
    places = exponent(currency)
    number = grouped(Decimal(abs(minor)).scaleb(-places), places, lang)
    sign = "-" if minor < 0 else ""  # -R$ 1.234,56: the sign before the symbol
    return f"{sign}{SYMBOLS[lang].get(currency, currency)} {number}"


def day(value: date, lang: Lang | None = None) -> str:
    """A date: ``2026-11-25`` (``25/11/2026``)."""
    if _lang(lang) == "en":
        return value.isoformat()
    return f"{value.day:02d}/{value.month:02d}/{value.year:04d}"


def day_text(text: str, lang: Lang | None = None) -> str:
    """A date as the index stores it (``2026-11-25``) shown as ``day`` shows dates; any
    other text as it is."""
    try:
        return day(date.fromisoformat(text), lang)
    except ValueError:
        return text


def clock(value: datetime) -> str:
    """A time of day, 24-hour: ``22:48`` in both languages."""
    return f"{value.hour:02d}:{value.minute:02d}"


def moment(value: datetime, lang: Lang | None = None) -> str:
    """A date and time: ``2026-11-25 22:48`` (``25/11/2026 22:48``)."""
    return f"{day(value.date(), lang)} {clock(value)}"


def long_day(value: date, lang: Lang | None = None) -> str:
    """A day as a heading: ``Wednesday, 25 November 2026``
    (``Quarta-feira, 25 de novembro de 2026``: a heading starts with a capital)."""
    lang = _lang(lang)
    weekday, month = WEEKDAYS[lang][value.weekday()], MONTHS[lang][value.month - 1]
    if lang == "en":
        return f"{weekday}, {value.day} {month} {value.year}"
    return f"{weekday[:1].upper()}{weekday[1:]}, {value.day} de {month} de {value.year}"


def page_day(value: date, lang: Lang | None = None) -> str:
    """A date in a page's tables and sentences: ``25 Nov 2026`` (``25/11/2026``). The
    command line keeps ``day``."""
    lang = _lang(lang)
    if lang == "en":
        return f"{value.day} {SHORT_MONTHS[lang][value.month - 1]} {value.year}"
    return day(value, lang)


def page_day_text(text: str, lang: Lang | None = None) -> str:
    """A date as the index stores it, shown as ``page_day``; any other text as it is."""
    try:
        return page_day(date.fromisoformat(text), lang)
    except ValueError:
        return text


def page_moment(value: datetime, lang: Lang | None = None) -> str:
    """A date and time on a page: ``27 Nov 2026, 12:30`` (``27/11/2026 12:30``)."""
    if _lang(lang) == "en":
        return f"{page_day(value.date(), lang)}, {clock(value)}"
    return moment(value, lang)


_PERIOD = re.compile(r"([0-9]{4})-([0-9]{2})")


def page_period(text: str, lang: Lang | None = None) -> str:
    """A period a document is for (``2026-11``) on a page: ``Nov 2026`` (``nov/2026``); a
    year, or anything else, as it is."""
    match = _PERIOD.fullmatch(text)
    if match is None or not 1 <= int(match.group(2)) <= 12:
        return text
    lang = _lang(lang)
    month = SHORT_MONTHS[lang][int(match.group(2)) - 1]
    return f"{month} {match.group(1)}" if lang == "en" else f"{month}/{match.group(1)}"


def weekday_clock(value: datetime, lang: Lang | None = None) -> str:
    """A time this week: ``Wed 22:48`` (``qua 22:48``)."""
    return f"{SHORT_WEEKDAYS[_lang(lang)][value.weekday()]} {clock(value)}"


def amount_input(value: float | None, lang: Lang | None = None) -> str:
    """A cost cap in a form field: every digit the file has, never an exponent, with
    the language's decimal separator, and at least the two decimals of an amount
    (``1.00``, not ``1.0``); ``parse_amount`` reads it back as it is."""
    if value is None:
        return ""
    number = Decimal(repr(value))
    exponent = number.as_tuple().exponent
    if isinstance(exponent, int) and exponent > -2:
        number = number.quantize(Decimal("0.01"))
    return format(number, "f").replace(".", DECIMAL[_lang(lang)])


_TYPED = r"([0-9]{{1,{whole}}})(?:([.,])([0-9]{{1,4}}))?"


class AmountError(ValueError):
    """Not an amount the form takes: ``ambiguous`` (``1.234`` in pt-BR) or ``invalid``."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def parse_amount(text: str, lang: Lang | None = None, *, whole: int = 4) -> Decimal:
    """An amount typed in a form, by the rule in this module's docstring; ``whole``: the
    most digits before the separator (4 for a cost cap, more for a search's amount)."""
    match = re.fullmatch(_TYPED.format(whole=whole), text.strip())
    if match is None:
        raise AmountError("invalid")
    digits, separator, decimals = match.groups()
    if separator is None:
        return Decimal(digits)
    if separator == GROUP[_lang(lang)] and len(decimals) == 3:
        raise AmountError("ambiguous")
    return Decimal(f"{digits}.{decimals}")


def for_scripts(lang: Lang | None = None) -> dict[str, object]:
    """What ``status.js`` needs to show numbers, dates and plurals like the server."""
    from file_librarian.i18n import ONE

    lang = _lang(lang)
    return {
        "lang": lang,
        "one": sorted(ONE[lang]),
        "decimal": DECIMAL[lang],
        "dateOrder": "ymd" if lang == "en" else "dmy",
        "months": list(SHORT_MONTHS[lang]),
        "usd": "USD" if lang == "en" else "US$",
    }


@dataclass(frozen=True, slots=True)
class Later:
    """A value to format in the language of the message it is a parameter of."""

    show: Callable[..., str]
    args: tuple[object, ...]

    def in_language(self, lang: Lang) -> str:
        return self.show(*self.args, lang=lang)

    def __str__(self) -> str:
        return self.show(*self.args)


def later(show: Callable[..., str], *args: object) -> Later:
    """``show(*args, lang=...)`` once the language is known: ``later(usd, 0.5)``."""
    return Later(show, args)


def width(text: str) -> int:
    """How many terminal columns ``text`` takes: combining marks none, wide and
    full-width characters two, everything else one."""
    total = 0
    joined = False
    for char in unicodedata.normalize("NFC", text):
        if char == ZWJ:
            joined = True
            continue
        if unicodedata.combining(char) or unicodedata.category(char) in ("Mn", "Me", "Cf"):
            continue
        if not joined:  # a character a ZWJ joins to the one before shares its cells
            total += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        joined = False
    return total


ZWJ = "\u200d"
BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
"""Characters that reorder text on screen (``invoice\u202efdp.command``)."""
_KEPT_FORMAT = frozenset({ZWJ, "\u200c"})
"""Format characters an emoji or a script needs (joiners)."""


def printable(text: str, *, lines: bool = False) -> str:
    """``text`` (a file name, a path, words from the index) safe to print on a terminal:
    control characters (C0, DEL, C1: ESC, CR, BEL...) and bidirectional controls shown
    as escapes (``\\x1b``, ``\\u202e``), other invisible format characters dropped,
    joiners kept, so an emoji made of several (``👩\u200d💻``) stays one. ``lines``:
    newlines and tabs pass (a whole message); otherwise they are shown as escapes too.
    ``--json``, the logs and the index keep the real text."""
    out: list[str] = []
    for char in text:
        if lines and char in "\n\t":
            out.append(char)
            continue
        category = unicodedata.category(char)
        if category == "Cc":
            out.append(f"\\x{ord(char):02x}")
        elif char in BIDI:
            out.append(f"\\u{ord(char):04x}")
        elif category == "Cf" and char not in _KEPT_FORMAT and not 0xE0020 <= ord(char) <= 0xE007F:
            continue
        else:
            out.append(char)
    return "".join(out)


def ljust(text: str, columns: int) -> str:
    """``text`` padded with spaces on the right to ``columns`` terminal columns."""
    return text + " " * max(columns - width(text), 0)


def rjust(text: str, columns: int) -> str:
    """``text`` padded with spaces on the left to ``columns`` terminal columns."""
    return " " * max(columns - width(text), 0) + text


def clip(text: str, columns: int) -> str:
    """``text`` cut to at most ``columns`` terminal columns."""
    kept = ""
    for char in unicodedata.normalize("NFC", text):
        if width(kept + char) > columns:
            break
        kept += char
    return kept
