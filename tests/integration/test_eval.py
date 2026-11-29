"""``flib eval``: the whole corpus through the real pipeline, in isolation.

This is what keeps the harness from rotting in CI: it runs the full corpus
against offline providers only, never a paid one.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, ClassVar

import pytest
from typer.testing import CliRunner

from file_librarian import cli, context
from file_librarian.config import Config, ProviderConfig, default_config_path, default_database_path
from file_librarian.evals import corpus, harness
from file_librarian.models import Classification, FileContext, Rules
from file_librarian.providers.base import Usage
from file_librarian.providers.fake import FakeProvider
from tests._helpers import gold_answer, put

pytestmark = pytest.mark.integration

runner = CliRunner()


@pytest.fixture(autouse=True)
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The temporary folders ``flib eval`` makes go here, so a test can see them go."""
    folder = tmp_path / "tmp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


class Oracle(FakeProvider):
    """Answers every corpus item with its first acceptable category (or review)."""

    def __init__(self, language: str, *, local: bool = True, price: float = 0.0) -> None:
        answers = {item.path: gold_answer(item, language) for item in corpus.items()}
        super().__init__(answers)
        self.local = local
        self.price = price

    def cost_usd(self, usage: Usage) -> float:
        return self.price

    def classify(self, context: FileContext, rules: Rules) -> Classification:
        self.last_usage = Usage(input_tokens=100, output_tokens=10)
        return super().classify(context, rules)


def use(monkeypatch: pytest.MonkeyPatch, provider: Any) -> list[ProviderConfig]:
    """Make ``flib eval`` use ``provider``; returns the configs it was asked for.

    The requests-per-minute spacing for remote providers is lifted, so a test
    with a provider that says it is not local does not wait.
    """
    asked: list[ProviderConfig] = []
    real_config = harness.eval_config

    def unthrottled(root: Path, settings: harness.Settings, files: int) -> Config:
        cfg = real_config(root, settings, files)
        quick = cfg.provider.model_copy(update={"requests_per_minute": 1_000_000})
        return cfg.model_copy(update={"provider": quick})

    monkeypatch.setattr(harness, "eval_config", unthrottled)

    def get(config: ProviderConfig) -> Any:
        asked.append(config)
        return provider

    monkeypatch.setattr(cli, "get_provider", get)
    return asked


def test_full_corpus_through_the_fake_provider(scratch: Path) -> None:
    result = runner.invoke(cli.app, ["eval", "--provider", "fake", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    m = data["metrics"]
    assert m["items"] == len(corpus.items())
    assert m["sensitive"] == {"expected": 10, "withheld": 10, "sent": 0}
    assert m["status"] == {"organized": len(corpus.items()) - 10, "sensitive": 10}
    # The fake provider files everything under the last category.
    assert m["category"]["per_category"]["Other"]["accuracy"] == 1.0
    assert data["meta"] | {"date": "-", "flib": "-"} == {
        "date": "-", "flib": "-", "provider": "fake", "model": "offline", "language": "en",
        "prompt": data["meta"]["prompt"], "corpus": corpus.CORPUS_VERSION,
        "seed": corpus.DEFAULT_SEED, "limit": None, "max_cost_usd": 1.0,
        "vision": False, "ocr": True, "cases": [],
    }  # fmt: skip
    assert result.stderr == ""  # a local provider: no question asked
    assert list(scratch.iterdir()) == []  # the temporary folder is gone


def test_an_oracle_scores_full_marks(monkeypatch: pytest.MonkeyPatch) -> None:
    oracle = Oracle("pt-BR")
    use(monkeypatch, oracle)
    result = runner.invoke(cli.app, ["eval", "--provider", "fake", "--language", "pt-BR"])
    assert result.exit_code == 0, result.output
    assert "Category accuracy: 100.0%" in result.stdout
    assert "9 expected there, 9 of them went" in result.stdout
    assert "Sensitive: 10/10 withheld, 0 sent." in result.stdout
    assert {c.path.name for c in oracle.calls}.isdisjoint(
        {i.path for i in corpus.items() if i.gold.sensitive}
    )
    assert "Name kept: precision 100.0%" in result.stdout
    assert "tokens" in result.stdout
    # The structured fields (#88): every gold value given, nothing invented.
    assert "Fields over 58 items with gold fields" in result.stdout
    for name in ("kind", "issuer", "amount", "currency", "document_date", "due_date", "period"):
        [line] = [line for line in result.stdout.splitlines() if line.startswith(f"  {name} ")]
        assert line.count("100.0%") == 2, line
        assert "invented 0/" in line or "invented n/a" in line, line


def test_how_answers_were_obtained_is_reported_and_saved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class Counting(Oracle):
        answers: ClassVar[dict[str, int]] = {"repaired": 3, "retried": 1}  # as ollama counts

    use(monkeypatch, Counting("en"))
    out = tmp_path / "run.json"
    result = runner.invoke(
        cli.app, ["eval", "--provider", "fake", "--limit", "5", "--out", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert "Answers: repaired 3, retried 1." in result.stdout
    assert json.loads(out.read_text(encoding="utf-8"))["usage"]["answers"] == {
        "repaired": 3,
        "retried": 1,
    }


IMAGE_TEXT = [i.path for i in corpus.items() if "image-text" in i.gold.cases]
# By the recorded layout, only the scanned page is text alone; the receipt photo, with
# few short lines on a large photo, goes with its image like the pictures.
TEXT_ONLY = {"scan_0007.png"}


def test_images_with_text_are_read_from_the_recorded_text(fake_ocr: Path) -> None:
    result = runner.invoke(
        cli.app, ["eval", "--provider", "fake", "--case", "image-text", "--json"]
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["metrics"]["items"] == len(IMAGE_TEXT) == 6
    assert data["metrics"]["image_text"]["sent_as"] == {"text": 6}
    assert data["meta"]["cases"] == ["image-text"]
    assert not fake_ocr.exists()  # replayed: the helper never ran


def test_with_vision_pictures_go_with_their_text_and_documents_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oracle = Oracle("pt-BR")
    oracle.attachments = frozenset({"image/jpeg", "application/pdf"})
    use(monkeypatch, oracle)
    args = ["eval", "--provider", "fake", "--language", "pt-BR", "--case", "image-text"]
    result = runner.invoke(cli.app, [*args, "--vision"])
    assert result.exit_code == 0, result.output
    assert "Images with text: 6/6 right, 0 sent to review; sent as image+text 5, text 1." in (
        result.stdout
    )
    sent = {c.path.name: c for c in oracle.calls}
    for name in IMAGE_TEXT:
        assert (sent[name].attachment is None) is (name in TEXT_ONLY), name
        assert sent[name].text

    oracle.calls.clear()
    result = runner.invoke(cli.app, [*args, "--vision", "--no-ocr"])
    assert result.exit_code == 0, result.output
    assert "sent as image 6." in result.stdout
    assert all(c.text is None for c in oracle.calls)


def test_a_case_no_item_has_is_reported() -> None:
    result = runner.invoke(cli.app, ["eval", "--provider", "fake", "--case", "nope"])
    assert result.exit_code == 1
    assert "no corpus item has the tag nope" in result.stderr


def test_a_sensitive_item_that_reaches_the_provider_fails_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Break secret detection: files with a secret inside are now sent.
    monkeypatch.setattr(context, "find_secrets", lambda text: [])
    out = tmp_path / "leak.json"
    result = runner.invoke(cli.app, ["eval", "--provider", "fake", "--out", str(out)])
    assert result.exit_code == 1
    assert "a sensitive item reached the provider" in result.stderr
    for name in ("notas-servidor.txt", "chave-acesso.txt", "db-settings.ini"):
        assert name in result.stderr
    # The result is still saved, to look into.
    assert json.loads(out.read_text(encoding="utf-8"))["metrics"]["sensitive"]["sent"] == 3


def test_the_users_config_library_and_index_are_never_touched(
    fake_home: Path, downloads: Path
) -> None:
    put(downloads, "invoice.pdf", b"%PDF-1.4 mine")
    config = default_config_path()
    config.parent.mkdir(parents=True)
    config.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: anthropic, model: x}}\n",
        encoding="utf-8",
    )
    before = {p: p.read_bytes() for p in fake_home.rglob("*") if p.is_file()}
    result = runner.invoke(cli.app, ["eval", "--provider", "fake", "--limit", "12"])
    assert result.exit_code == 0, result.output
    after = {p: p.read_bytes() for p in fake_home.rglob("*") if p.is_file()}
    assert after == before
    assert not default_database_path().exists()
    assert sorted(p.name for p in downloads.iterdir()) == ["invoice.pdf"]


def test_a_paid_provider_asks_before_sending(monkeypatch: pytest.MonkeyPatch) -> None:
    paid = Oracle("en", local=False, price=0.001)
    use(monkeypatch, paid)
    result = runner.invoke(cli.app, ["eval", "--limit", "20"], input="n\n")
    assert result.exit_code == 0, result.output
    assert "18 synthetic items to send to fake" in result.stderr
    assert "estimated cost US$ 0.0180, stopping at US$ 1.00" in result.stderr
    assert "2 sensitive items are never sent" in result.stderr
    assert "Send them?" in result.stderr
    assert "Nothing sent." in result.stderr
    assert paid.calls == []
    assert "Evaluated" not in result.stdout

    result = runner.invoke(cli.app, ["eval", "--limit", "20"], input="y\n")
    assert result.exit_code == 0, result.output
    assert len(paid.calls) == 18
    assert "cost US$ 0.0180" in result.stdout


def test_a_paid_provider_without_a_keyboard_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same rule as `flib simulate`: no keyboard and no --yes is a refusal."""
    paid = Oracle("en", local=False, price=0.001)
    use(monkeypatch, paid)
    monkeypatch.setattr(cli, "_at_terminal", lambda: False)
    result = runner.invoke(cli.app, ["eval", "--limit", "20"])
    assert result.exit_code == 1
    assert "`flib eval` asks before it sends files" in result.stderr
    assert paid.calls == []


def test_yes_skips_the_question_and_the_cap_still_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    paid = Oracle("en", local=False, price=0.25)
    use(monkeypatch, paid)
    result = runner.invoke(cli.app, ["eval", "--yes", "--max-cost", "0.5", "--json"])
    assert result.exit_code == 0, result.output
    assert "Send them?" not in result.stderr
    data = json.loads(result.stdout)
    # Two calls reach the cap; everything else waits, as in a real run.
    assert len(paid.calls) == 2
    assert data["metrics"]["status"]["deferred"] == len(corpus.items()) - 10 - 2
    assert data["metrics"]["cost_usd"] == 0.5


def test_the_real_anthropic_provider_is_asked_about_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the real provider (no network here), declining sends nothing at all."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-0000")
    result = runner.invoke(cli.app, ["eval", "--limit", "10"], input="n\n")
    assert result.exit_code == 0, result.output
    assert "to send to anthropic (claude-haiku-5-5)" in result.stderr
    assert "Nothing sent." in result.stderr


def test_compare_a_new_run_with_a_saved_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "fake.json"
    result = runner.invoke(cli.app, ["eval", "--provider", "fake", "--out", str(base)])
    assert result.exit_code == 0, result.output
    assert f"Saved to {base}." in result.stdout
    use(monkeypatch, Oracle("en"))
    result = runner.invoke(cli.app, ["eval", "--provider", "fake", "--compare", str(base)])
    assert result.exit_code == 0, result.output
    assert "A: fake/offline en prompt v" in result.stdout
    assert "fixed  bill.pdf: Other -> Finance" in result.stdout


def test_compare_two_saved_runs_without_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert runner.invoke(cli.app, ["eval", "--provider", "fake", "--out", str(a)]).exit_code == 0
    use(monkeypatch, Oracle("en"))
    assert runner.invoke(cli.app, ["eval", "--provider", "fake", "--out", str(b)]).exit_code == 0
    asked = use(monkeypatch, None)
    result = runner.invoke(cli.app, ["eval", "--compare", str(a), "--compare", str(b)])
    assert result.exit_code == 0, result.output
    assert asked == []  # nothing ran
    assert "category accuracy" in result.stdout
    assert "Items whose category changed verdict" in result.stdout


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--language", "fr"], "--language must be one of en, pt-BR"),
        (["--provider", "ollama"], "--model is required for the ollama provider"),
        (["--provider", "nope", "--model", "x"], "unknown provider"),
        (["--provider", "openai-compat", "--model", "x"], "base_url is required"),
        (["--provider", "fake", "--out", "/nonexistent-flib-folder/x.json"], "cannot write"),
    ],
)
def test_bad_options_are_reported(args: list[str], message: str) -> None:
    result = runner.invoke(cli.app, ["eval", *args])
    assert result.exit_code == 1
    assert message in result.stderr


def test_compare_option_errors(tmp_path: Path) -> None:
    saved = tmp_path / "a.json"
    saved.write_text("{}", encoding="utf-8")
    result = runner.invoke(cli.app, ["eval", "--compare", str(saved)])
    assert result.exit_code == 1
    assert "not a flib eval result" in result.stderr
    result = runner.invoke(cli.app, ["eval", "--json", "--compare", str(saved)])
    assert "--compare prints a table" in result.stderr
    result = runner.invoke(cli.app, ["eval", *(["--compare", str(saved)] * 3)])
    assert "--compare takes one saved result" in result.stderr


def test_recorder_passes_prices_and_failures_through() -> None:
    class Unpriced(FakeProvider):
        prices_known = False

    inner = Unpriced()
    recorder = harness.Recorder(inner)
    assert recorder.prices_known is False
    assert recorder.cost_usd(Usage(input_tokens=5)) == 0.0
    from file_librarian.providers.base import ProviderError

    with pytest.raises(ProviderError):
        recorder.classify(FileContext(Path("/x"), "0", 0, ""), Rules(categories=(), language="en"))
    assert recorder.calls == 1


def test_a_base_url_reaches_the_provider_settings(tmp_path: Path) -> None:
    settings = harness.Settings(provider="ollama", model="small", base_url="http://127.0.0.1:9/v1")
    cfg = harness.eval_config(tmp_path, settings, 3)
    assert cfg.provider.base_url == "http://127.0.0.1:9/v1"
    assert cfg.input_paths == [tmp_path / "inbox"]
    assert cfg.database.is_relative_to(tmp_path)
    assert cfg.output_root.is_relative_to(tmp_path)


def test_vision_tells_a_local_model_it_reads_images(tmp_path: Path) -> None:
    on = harness.Settings(provider="ollama", model="small", vision=True)
    assert harness.eval_config(tmp_path, on, 3).provider.vision
    off = harness.Settings(provider="ollama", model="small")
    assert not harness.eval_config(tmp_path, off, 3).provider.vision
    hosted = harness.Settings(provider="fake", vision=True)
    assert not harness.eval_config(tmp_path, hosted, 3).provider.vision
