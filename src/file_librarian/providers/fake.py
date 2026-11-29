"""A deterministic, offline provider for tests and local development.

It never touches the network. Answers come from a fixed table keyed by file
name; anything not in the table gets ``default``. With ``echo=True`` (what
``provider.name: fake`` in a configuration uses: the demo mode ``flib init``
offers) every file goes to one category, its own name kept as the subject
(``name_choice: original``; the naming pattern adds the date), which lets you
try ``flib simulate`` and ``flib run`` end to end without an API key: the
language's catch-all category (Other, Outros) when the configuration has it,
else the last one (``demo_category``). Not simply the last one: a category added
at the end (the Settings page adds there) would then take every file.
It reads no attachments unless ``attachments`` says so; ``calls`` keeps every
context, attachment included.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from file_librarian.locales import LOCALES
from file_librarian.models import Classification, FileContext, Rules
from file_librarian.providers.base import ProviderError, Usage


def demo_category(rules: Rules) -> str:
    """Where the demo files everything: the language's catch-all category if the
    configuration has it, else its last category."""
    return catch_all([c.name for c in rules.categories], rules.language)


def catch_all(names: Sequence[str], language: str) -> str:
    """Of the category ``names``, the language's catch-all one (Other, Outros), else the
    last."""
    locale = LOCALES.get(language)  # type: ignore[call-overload]
    wanted = locale.categories[-1].name.casefold() if locale is not None else None
    return next((name for name in names if name.casefold() == wanted), names[-1])


class FakeProvider:
    name = "fake"
    local = True  # no API behind it: no rate limit

    def __init__(
        self,
        answers: Mapping[str, Classification] | None = None,
        default: Classification | None = None,
        *,
        echo: bool = False,
        attachments: frozenset[str] = frozenset(),
    ) -> None:
        self._answers = dict(answers or {})
        self._default = default
        self._echo = echo
        self.attachments = attachments
        """Media types it pretends to read; empty (text only) unless a test sets them."""
        self.calls: list[FileContext] = []
        self.rules: list[Rules] = []
        """The rules each call received, examples included, for tests to inspect."""
        self.last_usage = Usage()

    def cost_usd(self, usage: Usage) -> float:
        return 0.0

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        self.calls.append(context)
        self.rules.append(rules)
        answer = self._answers.get(context.path.name, self._default)
        if answer is None and self._echo:
            return Classification(
                category=demo_category(rules),
                suggested_name=context.path.stem or context.path.name,
                description=f"Offline test classification of {context.path.name}.",
                confidence=0.9,
                name_choice="original",
                name_choice_reason="Offline: the original name is kept.",
            )
        if answer is None:
            raise ProviderError(f"no fake answer for {context.path.name}")
        return answer
