from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from file_librarian.config import ProviderConfig
from file_librarian.models import CategoryRule, Classification, FileContext, Rules
from file_librarian.providers import Provider, ProviderError, get_provider
from file_librarian.providers.base import Usage
from file_librarian.providers.fake import FakeProvider
from tests._helpers import planned

RULES = Rules(categories=(CategoryRule("Finance"), CategoryRule("Other")), language="en")
ANSWER = Classification(
    category="Finance",
    suggested_name="electricity-invoice-october",
    description="Electricity invoice for October 2026.",
    tags=["invoice", "electricity"],
    confidence=0.93,
)


def context(name: str) -> FileContext:
    return FileContext(path=Path("/in") / name, sha256="0" * 64, size_bytes=10, extension=".pdf")


def test_fake_provider_satisfies_interface() -> None:
    provider = FakeProvider({"a.pdf": ANSWER})
    assert isinstance(provider, Provider)
    assert provider.classify(context("a.pdf"), RULES) == ANSWER
    with pytest.raises(ProviderError):
        provider.classify(context("b.pdf"), RULES)


def test_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-0000")  # without one it refuses
    assert get_provider(ProviderConfig(name="fake", model="x")).name == "fake"
    assert get_provider(ProviderConfig(name="by-type", model="none")).name == "by-type"
    assert get_provider(ProviderConfig(name="anthropic", model="x")).name == "anthropic"
    assert get_provider(ProviderConfig(name="claude-code", model="x")).name == "claude-code"
    assert get_provider(ProviderConfig(name="ollama", model="x")).name == "ollama"
    compat = ProviderConfig(name="openai-compat", model="x", base_url="https://api.example.com/v1")
    assert get_provider(compat).name == "openai-compat"
    with pytest.raises(ValidationError, match="unknown provider"):
        ProviderConfig(name="nope", model="x")


def test_a_planned_provider_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    planned(monkeypatch, "ollama")
    with pytest.raises(ProviderError, match="planned for M9"):
        get_provider(ProviderConfig(name="ollama", model="x"))


@pytest.mark.parametrize(
    "bad",
    [
        {"confidence": 1.2},
        {"category": ""},
        {"tags": ["x"] * 11},
        {"path": "/etc/passwd"},  # extra keys are rejected, the model only returns data
    ],
)
def test_classification_schema_rejects_bad_answers(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Classification.model_validate(ANSWER.model_dump() | bad)


def test_fake_provider_meets_the_full_contract() -> None:
    fake = FakeProvider(echo=True)
    assert isinstance(fake, Provider)
    assert fake.local is True
    assert fake.cost_usd(Usage(10**9, 10**9, [])) == 0.0


def test_config_and_registry_agree_on_provider_names() -> None:
    from file_librarian.config import PROVIDER_NAMES
    from file_librarian.providers import known_providers

    assert known_providers() == PROVIDER_NAMES
