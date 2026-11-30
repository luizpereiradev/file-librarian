"""What ``flib doctor``'s report must never leak, each asserting the safe outcome.

The report is meant for public issues: a broken configuration file, an
extension-less path with spaces and any free-text field of the configuration
must not reach it. All names are made up; the Keychain is the fake one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from file_librarian import keychain
from file_librarian.config import load_config
from file_librarian.doctor import Options, Redactor, build_report

# A key in a format sensitive.SECRET_PATTERNS does not know.
NON_PATTERN_KEY = "Q7zXv9KpL2mN4bR8tY6wE1uI3oA5sD0f"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _config(home: Path) -> Path:
    return home / ".config" / "file-librarian" / "config.yaml"


# --- B1: a file that is not YAML ----------------------------------------------------------


def test_a_yaml_error_gives_only_line_and_column(fake_home: Path, downloads: Path) -> None:
    config = _write(
        _config(fake_home),
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider: {name: openai-compat, model: m, base_url: https://api.example}\n"
        "categories:\n"
        "  - name: Personal\n"
        "    hint: letters from Dr Zorvanek Quilby: pension and divorce papers\n",
    )
    report = build_report(Options(config_path=config))
    assert "valid: no (not valid YAML at line 5, column 42)" in report
    for word in ("Zorvanek", "Quilby", "divorce", "pension"):
        assert word not in report


def test_a_key_pasted_into_a_broken_file_is_redacted(
    fake_home: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLIB_OPENAI_COMPAT_API_KEY", NON_PATTERN_KEY)
    config = _write(
        _config(fake_home),
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider:\n  name: openai-compat\n  model: m\n"
        f"  {NON_PATTERN_KEY}\n  base_url: https://api.example\n",
    )
    report = build_report(Options(config_path=config))
    assert "valid: no (not valid YAML" in report
    assert NON_PATTERN_KEY not in report


def test_keys_are_still_known_when_the_configuration_does_not_load(
    fake_home: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every place a key can be: the environment (default and configured names), the
    (fake) Keychain and the env_file, whether the file is YAML or not."""
    keychain_key = "Zx" + NON_PATTERN_KEY[2:]
    env_key = "Ev" + NON_PATTERN_KEY[2:]
    file_key = "Fk" + NON_PATTERN_KEY[2:]
    keychain.write(keychain_key, keychain.OPENAI_COMPAT_ACCOUNT)
    monkeypatch.setenv("ZORVANEK_LLM_KEY", env_key)
    env_file = _write(fake_home / "keys.env", f"ANTHROPIC_API_KEY={file_key}\n")
    config = _write(
        _config(fake_home),
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider:\n  name: openai-compat\n  model: m\n  base_url: https://api.example\n"
        f"  api_key_env: ZORVANEK_LLM_KEY\n  env_file: {json.dumps(str(env_file))}\n"
        "  unknown_option: 1\n",  # valid YAML, invalid configuration
    )
    (fake_home / "Library").mkdir(exist_ok=True)
    log = _write(
        fake_home / "Library" / "Application Support" / "file-librarian" / "logs" / "run-1.log",
        f"saw {keychain_key} {env_key} {file_key}\n",
    )
    assert log.exists()
    report = build_report(Options(config_path=config))
    assert "valid: no" in report
    for key in (keychain_key, env_key, file_key):
        assert key not in report


# --- B2: an extension-less path with spaces in free text ----------------------------------


def test_a_folder_path_with_spaces_is_replaced_whole() -> None:
    r = Redactor(home=Path("/Users/zelda"), roots=[(Path("/Users/zelda/Downloads"), "<input-1>")])
    out = r.text("cannot move /Users/zelda/Downloads/Quilby Custody Hearing: busy")
    assert "Custody" not in out and "Hearing" not in out
    assert out == "cannot move <input-1>/<file-1>: busy"
    assert r.text("(cannot read /Users/zelda/Zorvanek Holdings)") == "(cannot read <home>/<file-2>)"


def test_an_invalid_input_path_leaks_no_folder_words(fake_home: Path) -> None:
    folder = fake_home / "Clients" / "Zorvanek Holdings Divorce"
    folder.mkdir(parents=True)
    config = _write(
        _config(fake_home),
        f"inputs:\n  - {{path: {json.dumps(str(folder))}, rename: true}}\n"
        "provider: {name: fake, model: x}\n",
    )
    report = build_report(Options(config_path=config))
    assert "valid: no" in report
    for word in ("Zorvanek", "Holdings", "Divorce", "Clients"):
        assert word not in report


# --- B3: the configuration block is an allow-list -----------------------------------------


def test_the_configuration_block_keeps_no_free_text(fake_home: Path, downloads: Path) -> None:
    config = _write(
        _config(fake_home),
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider:\n  name: openai-compat\n  base_url: https://api.example/v1\n"
        "  model: 'ft:gpt-4o-mini-2024-07-18:zorvanek-holdings:custody:AbC123'\n"
        "  api_key_env: QUILBY_KEY\n"
        "naming: {pattern: '{date} Quilby {subject}'}\n"
        "categories:\n"
        "  - {name: Finance}\n"
        "  - {name: Zorvanek Custody, hint: 'the custody case', layout: '{year} Quilby'}\n"
        "review_folder: Quilby Review\n"
        "search:\n  semantic:\n"
        "    model: zorvanek-embed\n"
        "    query_prefix: 'files of Zelda Quilby https://intranet.zorvanek.example/x: '\n"
        "due: {done_tag: 'Paid by Quilby', Zorvanek: 1}\n",  # retired: never read
    )
    load_config(config)  # valid
    report = build_report(Options(config_path=config))
    for word in ("zorvanek", "Zorvanek", "Quilby", "custody", "intranet", "QUILBY_KEY"):
        assert word not in report, word
    for expected in (
        "model: <model>",
        "api_key_env: <env-var>",
        "pattern: <template>",
        "name: Finance",
        "name: <category-2>",
        "layout: <template>",
        "review_folder: <review-folder>",
        "query_prefix: <prefix, 59 characters>",
        "retired option set: due.done_tag",
        "retired option set: due.<key>",
        "language: en",
        "max_files_per_run: 200",
        "effort: low",
    ):
        assert expected in report, expected


def test_known_values_stay_in_the_configuration_block(fake_home: Path, downloads: Path) -> None:
    config = _write(
        _config(fake_home),
        f"inputs: [{json.dumps(str(downloads))}]\n"
        "provider: {name: anthropic, model: claude-haiku-5-5}\n"
        "ocr: {languages: [pt-BR, en-US]}\n",
    )
    report = build_report(Options(config_path=config))
    assert "model: claude-haiku-5-5" in report
    assert "- pt-BR" in report and "pattern: '{date}_{subject}'" in report
    assert "review_folder: _Review" in report


def test_a_url_left_anywhere_is_removed_by_the_last_pass() -> None:
    r = Redactor(home=Path("/Users/zelda"))
    final = r.secrets_and_contacts("x: https://intranet.zorvanek.example/a\n", assignments=False)
    assert "zorvanek" not in final


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ("limits: {max_files_per_run: 'Zorvanek Quilby'}\n", "limits.max_files_per_run: "),
        ("Zorvanek_Quilby_key: 1\n", "<key>: "),
        (
            "output_root: 'Zorvanek Quilby'\n",
            "output_root: must be an absolute path or start with '~': <value>",
        ),
        (
            "database: 'Zorvanek Quilby.db'\n",
            "database: must be an absolute path or start with '~': <value>",
        ),
        ("schedule: {time: 'Zorvanek'}\n", "schedule.time: schedule.time must look like 12:30"),
        ("ocr: {languages: ['Zorvanek']}\n", "ocr.languages.0: <value> is not a language code"),
    ],
)
def test_a_refused_value_is_named_by_its_place_only(
    fake_home: Path, downloads: Path, extra: str, expected: str
) -> None:
    config = _write(
        _config(fake_home),
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n" + extra,
    )
    report = build_report(Options(config_path=config))
    assert f"valid: no (invalid configuration: {expected}" in report
    assert "Zorvanek" not in report and "Quilby" not in report


def test_refused_inputs_keep_their_words_out(fake_home: Path) -> None:
    config = _write(
        _config(fake_home),
        "inputs: ['/Users/Shared/Zorvanek Quilby/Inbox', 'relative/Zorvanek']\n"
        "provider: {name: fake, model: x}\n",
    )
    report = build_report(Options(config_path=config))
    assert "inputs.1.path: must be an absolute path" in report
    assert "Zorvanek" not in report


# --- search inside files: counts and state only ----------------------------------------------


def test_the_text_index_shows_counts_never_words_marks_or_the_key(
    fake_home: Path, downloads: Path
) -> None:
    from file_librarian import pipeline, textindex
    from file_librarian.db.store import Store
    from file_librarian.models import Classification
    from file_librarian.providers.fake import FakeProvider
    from tests._helpers import make_old, make_pages_pdf

    config = _write(
        _config(fake_home),
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        "search: {text: {enabled: true, exclude: ['Zorvanek-*'], "
        "exclude_categories: ['Quilby papers']}}\n",
    )
    make_old(make_pages_pdf(downloads / "scan-1.pdf", ["marzipanova orçamento", "quilbyworth"]))
    cfg = load_config(config)
    answer = Classification(category="Other", suggested_name="x", description="d", confidence=0.9)
    pipeline.run(cfg, FakeProvider(default=answer), simulate=False)
    key = keychain.read(keychain.TEXT_KEY_ACCOUNT)
    assert key is not None
    with Store.open(cfg.database) as store:
        inside, _ = textindex.for_search(cfg, store)
    assert inside is not None
    marks = inside.marker.marks(["marzipanova", "orcamento", "quilbyworth"])
    report = build_report(Options(config_path=config))
    assert "files by state: full 1" in report
    assert "key: found" in report
    for word in ("marzipanova", "orcamento", "orçamento", "quilbyworth", "Zorvanek", "Quilby"):
        assert word not in report, word
    assert key not in report
    assert not any(m in report for m in marks)
