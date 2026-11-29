"""``locality``: "fully local: yes/no" and what leaves the Mac (#92)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from file_librarian import locality
from file_librarian.cli import app
from file_librarian.doctor import Options, build_report
from file_librarian.embeddings import Embedder
from file_librarian.providers import ollama
from file_librarian.providers.ollama import OllamaProvider
from file_librarian.ui import settings
from tests._helpers import fake_config, write_config

LOCAL_SEARCH = {"semantic": {"enabled": True, "model": "embeddinggemma"}}


def lines(**overrides: Any) -> list[str]:
    return locality.summary_lines(fake_config(**overrides))


def test_local_ollama_with_local_search_is_fully_local() -> None:
    config = fake_config(provider={"name": "ollama", "model": "m"}, search=LOCAL_SEARCH)
    assert locality.what_leaves(config) == []
    assert locality.summary_lines(config)[0].startswith("fully local: yes")
    assert lines()[0].startswith("fully local: yes")  # the offline fake provider


@pytest.mark.parametrize(
    ("provider", "vision", "where", "images"),
    [
        ({"name": "anthropic", "model": "m"}, True, "the Anthropic API", "scanned pages"),
        ({"name": "anthropic", "model": "m"}, False, "the Anthropic API", None),
        ({"name": "claude-code", "model": "haiku"}, True, "Anthropic (Claude Code)", None),
        (
            {"name": "ollama", "model": "m", "base_url": "http://gpu.lan:11434/v1", "vision": True},
            True,
            "gpu.lan",
            "images",
        ),
        (
            {"name": "openai-compat", "model": "m", "base_url": "https://api.example.com/v1"},
            True,
            "api.example.com",
            None,
        ),
    ],
)
def test_remote_providers_are_named(
    provider: dict[str, Any], vision: bool, where: str, images: str | None
) -> None:
    config = fake_config(provider=provider, vision={"enabled": vision})
    [leaves] = locality.what_leaves(config)
    assert leaves.where == where and "text excerpts" in leaves.what
    assert (images in leaves.what) if images else ("images" not in leaves.what)


def test_remote_embeddings_leave_too() -> None:
    search = {"semantic": {"enabled": True, "base_url": "https://emb.example.com/v1"}}
    config = fake_config(provider={"name": "ollama", "model": "m"}, search=search)
    assert locality.summary_lines(config) == [
        "fully local: no",
        "  leaves this Mac: the index's names, tags and descriptions, and search queries, "
        "to emb.example.com",
    ]
    assert locality.summary_lines(config, hosts=False)[1].endswith("to a remote server")


def test_anthropic_is_named_even_without_hosts() -> None:
    config = fake_config(provider={"name": "anthropic", "model": "m"})
    assert locality.summary_lines(config, hosts=False)[1].endswith("to the Anthropic API")


def test_check_config_and_doctor_say_it(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ollama, "check", lambda _cfg: (True, "ok"))
    monkeypatch.setattr(ollama, "remote_host", lambda _cfg: None)
    local = write_config(tmp_path, downloads, "{name: ollama, model: m}")
    result = CliRunner().invoke(app, ["check-config", "-c", str(local)])
    assert result.exit_code == 0, result.output
    assert "  fully local: yes" in result.stdout
    remote = write_config(tmp_path, downloads, "{name: anthropic, model: m}")
    result = CliRunner().invoke(app, ["check-config", "-c", str(remote)])
    assert "  fully local: no" in result.stdout
    assert "leaves this Mac: file names, metadata and text excerpts to classify" in result.stdout
    report = build_report(Options(config_path=remote, run_logs=0))
    assert "fully local: no" in report and "to the Anthropic API" in report


# --- Ollama cloud models (security audit, M5) -----------------------------------------


@pytest.mark.parametrize("model", ["gpt-oss:120b-cloud", "glm-4.6:cloud", "Qwen3-Coder:480B-Cloud"])
def test_an_ollama_cloud_model_is_not_local(model: str) -> None:
    config = fake_config(provider={"name": "ollama", "model": model}, search=LOCAL_SEARCH)
    [leaves] = locality.what_leaves(config)
    assert leaves.where.startswith("ollama.com") and "text excerpts" in leaves.what
    assert locality.summary_lines(config)[0] == "fully local: no"
    assert OllamaProvider(config.provider).local is False  # rate limits, unknown cost
    compat = fake_config(
        provider={"name": "openai-compat", "model": model, "base_url": "http://localhost:11434/v1"}
    )
    assert locality.what_leaves(compat)[0].where.startswith("ollama.com")


def test_local_models_named_like_clouds_stay_local() -> None:
    for model in ("cloudy-llama", "llama3.2", "cloud:7b"):
        config = fake_config(provider={"name": "ollama", "model": model}, search=LOCAL_SEARCH)
        assert locality.what_leaves(config) == [], model


def test_cloud_embeddings_leave_too() -> None:
    search = {"semantic": {"enabled": True, "model": "embeddings-cloud"}}
    config = fake_config(provider={"name": "ollama", "model": "m"}, search=search)
    [leaves] = locality.what_leaves(config)
    assert leaves.where.startswith("ollama.com") and "search queries" in leaves.what
    assert Embedder(config.search.semantic).local is False


def test_check_config_and_settings_warn_about_a_cloud_model(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ollama, "check", lambda _cfg: (True, "ok"))
    monkeypatch.setattr(ollama, "remote_host", lambda _cfg: None)
    path = write_config(tmp_path, downloads, "{name: ollama, model: gpt-oss:120b-cloud}")
    result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert result.exit_code == 0, result.output
    assert "  fully local: no" in result.stdout
    assert "is an Ollama cloud model" in result.stderr
    assert "base_url: http://127.0.0.1:11434/v1 (a remote server)" in result.stdout
    config = fake_config(downloads, provider={"name": "ollama", "model": "gpt-oss:120b-cloud"})
    assert "ollama.com" in str(settings.leaves(config))
    assert "Nothing leaves" not in str(settings.leaves(config))


def test_check_config_asks_ollama_where_a_model_runs(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A renamed copy of a cloud model is caught by what Ollama says, not by its name."""
    monkeypatch.setattr(ollama, "check", lambda _cfg: (True, "ok"))
    monkeypatch.setattr(ollama, "remote_host", lambda _cfg: "https://ollama.com:443")
    path = write_config(tmp_path, downloads, "{name: ollama, model: my-model}")
    result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert "my-model is an Ollama cloud model" in result.stderr
    monkeypatch.setattr(ollama, "remote_host", lambda _cfg: None)
    result = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert "cloud model" not in result.stderr


def test_a_renamed_cloud_model_is_remote_everywhere_ollama_says_so(
    tmp_path: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """check-config, doctor, the Settings page and simulate agree (audit 2, D2): a model
    Ollama says it runs at ollama.com is not "fully local", whatever its name."""
    monkeypatch.setattr(ollama, "check", lambda _cfg: (True, "ok"))
    monkeypatch.setattr(ollama, "remote_host", lambda _cfg: "https://ollama.com:443")
    path = write_config(tmp_path, downloads, "{name: ollama, model: my-model}")
    config = fake_config(downloads, provider={"name": "ollama", "model": "my-model"})
    assert locality.forwarded_host(config) == "ollama.com"

    checked = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert "  fully local: no" in checked.stdout
    assert "ollama.com (an Ollama cloud model, through Ollama on this Mac)" in checked.stdout
    report = build_report(Options(config_path=path, run_logs=0))
    assert "fully local: no" in report
    assert "ollama.com" in str(settings.leaves(config, forwarded="ollama.com"))
    simulated = CliRunner().invoke(app, ["simulate", "-c", str(path), "--yes"])
    assert simulated.exit_code == 0, simulated.output
    assert "nothing left this Mac" not in simulated.stdout

    monkeypatch.setattr(ollama, "remote_host", lambda _cfg: None)  # it runs here
    assert locality.forwarded_host(config) is None
    checked = CliRunner().invoke(app, ["check-config", "-c", str(path)])
    assert "  fully local: yes" in checked.stdout
    simulated = CliRunner().invoke(app, ["simulate", "-c", str(path), "--yes"])
    assert "nothing left this Mac" in simulated.stdout


def test_only_a_local_ollama_is_asked_where_its_model_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []
    monkeypatch.setattr(ollama, "remote_host", lambda cfg: asked.append(cfg.model))
    for provider in (
        {"name": "anthropic", "model": "m"},
        {"name": "ollama", "model": "gpt-oss:120b-cloud"},  # its name already says
        {"name": "ollama", "model": "m", "base_url": "http://gpu.example:11434/v1"},
        {"name": "openai-compat", "model": "m", "base_url": "http://127.0.0.1:8080/v1"},
    ):
        assert locality.forwarded_host(fake_config(provider=provider)) is None
    assert asked == []


def test_the_settings_page_asks_ollama_at_most_once_a_minute(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[object] = []

    def remote_host(cfg: object) -> str:
        asked.append(cfg)
        return "https://ollama.com:443"

    monkeypatch.setattr(ollama, "remote_host", remote_host)
    config = fake_config(downloads, provider={"name": "ollama", "model": "my-model"})
    for _ in range(3):
        assert locality.forwarded_host(config, max_age=60) == "ollama.com"
    assert len(asked) == 1
    assert locality.forwarded_host(config) == "ollama.com"  # the commands ask again
    assert len(asked) == 2
