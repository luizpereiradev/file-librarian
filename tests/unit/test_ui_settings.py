"""``flib ui``'s Settings page (#117): the essentials, changed from the browser.

Each change is driven through a real server on 127.0.0.1 as a browser sends it
(a form post with the session cookie, the exact origin and the CSRF token), on
a commented configuration file in a temporary folder. Every test checks the
file on disk, parsed again: the change is there, the comments and the other
keys are not touched, a backup holds the old bytes, and a refused change
writes nothing at all.
"""

from __future__ import annotations

import contextlib
import html
import json
import os
import re
import stat
import threading
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
import yaml

from file_librarian import config_edit, i18n, keychain, scheduler
from file_librarian.config import Config, load_config
from file_librarian.lock import instance_lock
from file_librarian.ui import server as ui_server
from file_librarian.ui import settings
from file_librarian.ui.server import Ui
from tests._helpers import (
    UiClient,
    UiResponse,
    answer,
    behind_of,
    dialog_of,
    page_forms,
    text_of,
)
from tests.unit.test_ui import (  # noqa: F401 - fixtures: every server is checked the same way
    _Collector,
    events,
    no_hang,
    nothing_left_behind,
)
from tests.unit.test_ui_pages import assert_safe, fill, opened

SECRET = "sk-ant-api03-SECRET-never-on-a-page-0123456789"  # noqa: S105 - a fake key
EVIL = "<img src=x onerror=alert(1)> {{csrf}}"

FILE = """\
# file-librarian configuration, written for this test.
language: en  # names in English

# Folders to keep organized.
inputs:
  - {downloads}  # the fake Downloads

provider:
  name: fake  # offline
  model: x

limits:
  max_cost_usd_per_run: 1.00  # estimated

vision:
  enabled: false  # images stay here

schedule:
  time: "12:30"  # the daily run
"""


@pytest.fixture
def serve(loopback_network: None) -> Iterator[list[Ui]]:
    started: list[Ui] = []
    yield started
    for ui in started:
        ui.close()


@pytest.fixture
def path(fake_home: Path, downloads: Path) -> Path:
    folder = fake_home / ".config" / "file-librarian"
    folder.mkdir(parents=True)
    target = folder / "config.yaml"
    target.write_text(FILE.format(downloads=json.dumps(str(downloads))), encoding="utf-8")
    target.chmod(0o600)
    return target


@pytest.fixture
def cfg(path: Path) -> Config:  # the file's configuration, for the server and the index
    return load_config(path)


def start(serve: list[Ui], cfg: Config, path: Path | None) -> UiClient:
    ui = Ui(cfg, poll_seconds=0.01, config_path=path)
    ui.start()
    serve.append(ui)
    c = UiClient(ui.port, ui.host_name)
    assert c.launch(ui.launch_url).status == 303
    return c


@pytest.fixture
def client(serve: list[Ui], cfg: Config, path: Path) -> UiClient:
    return start(serve, cfg, path)


def page(c: UiClient) -> str:
    reply = c.get("/settings")
    assert reply.status == 200
    assert_safe(reply.text)
    return reply.text


def form_values(c: UiClient) -> tuple[str, str]:
    text = page(c)
    csrf = re.search(r'name="csrf" value="([^"]+)"', text)
    pin = re.search(r'name="pin" value="([0-9a-f]{20})"', text)
    assert csrf is not None and pin is not None
    return csrf.group(1), pin.group(1)


def post(
    c: UiClient, route: str, fields: Mapping[str, object] | list[tuple[str, str]], **kw: str
) -> UiResponse:
    from urllib.parse import urlencode

    return c.request(
        "POST",
        route,
        body=urlencode(fields, doseq=True).encode(),
        headers={
            "Origin": c.origin,
            "Sec-Fetch-Site": "same-origin",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        | kw,
    )


SECTION_FIELDS = {
    "schedule": {"mode", "time", "takeover"},
    "provider": {"choice"},
    "reading": {"vision", "ocr", "semantic"},
    "duplicates": {"duplicates"},
    "names": {"keep_names"},
    "costs": {"per_run", "per_day", "day_amount"},
    "notifications": {"notify"},
    "language": {"language"},
}
"""The page's one form, by the section each of its fields is shown in."""
ACTION_ROUTES = {
    "category-remove": "/settings/category-remove",
    "input-add": "/settings/input-add",
    "input-remove": "/settings/input-remove",
}
"""What stays an action with its own form and route."""


def main_form(text: str) -> list[tuple[str, str]]:
    """What the page's one form sends with nobody touching it."""
    (fields,) = [f for a, f in page_forms(text) if a.get("id") == "settings"]
    return fields


def category_index(fields: list[tuple[str, str]], name: str) -> int | None:
    found = [k for k, v in fields if k.endswith(".category") and v == name]
    return int(found[0].split(".")[1]) if found else None


def section_form(
    text: str, section: str, fields: Mapping[str, str | list[str]]
) -> list[tuple[str, str]]:
    """The page's one form as a browser sends it after the user changed ``section`` to
    ``fields`` and touched nothing else (a box left out of ``fields`` is unticked)."""
    base = main_form(text)
    given = dict(fields)
    if section == "category-edit":
        name = str(given.pop("category"))
        i = category_index(base, name)
        prefix = f"cat.{0 if i is None else i}."
        base = [(k, v) for k, v in base if not k.startswith(prefix)]
        given = {prefix + k: v for k, v in given.items()} | {f"{prefix}category": name}
    elif section == "category-add":
        base = [(k, v) for k, v in base if not k.startswith("new.")]
        given = {f"new.{k}": v for k, v in given.items()}
    else:
        names = SECTION_FIELDS[section]
        base = [(k, v) for k, v in base if k not in names]
    out = list(base)
    for k, v in given.items():
        out += [(k, x) for x in (v if isinstance(v, list) else [v])]
    return out


def change(
    c: UiClient,
    section: str,
    route: str = "/settings/save",
    pin: str | None = None,
    **fields: str | list[str],
) -> str:
    """Change one section as a person does on the page, follow the redirect; the page's
    text. A value section goes through the page's one form and its one Save (the other
    sections sent as shown); an action through its own form and route."""
    text = page(c)
    csrf, shown_pin = form_values(c)
    if section in ACTION_ROUTES:
        body: list[tuple[str, str]] = [("csrf", csrf), ("pin", pin or shown_pin)]
        for k, v in fields.items():
            body += [(k, x) for x in (v if isinstance(v, list) else [v])]
        reply = post(c, ACTION_ROUTES[section], body)
    else:
        body = section_form(text, section, fields)
        if pin is not None:
            body = [(k, pin if k == "pin" else v) for k, v in body]
        reply = post(c, "/settings/save", body)
    assert reply.status == 303, (reply.status, reply.text)
    location = reply.headers["Location"]
    assert re.fullmatch(r"/settings\?n=[A-Za-z0-9_-]{16}(#o-[a-z]+)?", location), location
    result = c.get(location.split("#", 1)[0])
    assert result.status == 200
    assert_safe(result.text)
    return result.text


def on_disk(path: Path) -> dict[str, object]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    load_config(path)  # and still valid
    return data


def comments(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if "#" in line]


def unchanged(path: Path, before: bytes) -> None:
    assert path.read_bytes() == before
    assert config_edit.backups(path) == []


READING = {"ocr": "1"}  # the reading form as shown: OCR on, the rest off


# --- the page --------------------------------------------------------------------------


def test_the_page_shows_every_section_and_the_menu_links_it(client: UiClient) -> None:
    text = page(client)
    for title in (
        "When to organize",
        "Who classifies",
        "What flib reads and sends",
        "Folders",
        "Categories",
        "Cost caps",
        "Notifications",
        "Language",
        "Everything else",
    ):
        assert f">{title}</h2>" in text, title
    assert 'href="/settings" aria-current="page"' in text
    assert "coming soon" not in text
    assert "~/.config/file-librarian/config.yaml" in text
    assert "<code>flib doctor</code>" in text
    for path in ("/status", "/review", "/search", "/activity"):
        assert '<a href="/settings" data-text="Settings">Settings</a>' in client.get(path).text


def test_flib_ui_can_open_on_settings() -> None:
    assert "settings" in ui_server.PAGES


def test_every_form_carries_the_pin_and_the_csrf_token(client: UiClient, path: Path) -> None:
    text = page(client)
    forms = page_forms(text)
    pin = config_edit.pin(path.read_bytes())
    actions = [a["action"] for a, _ in forms if a.get("action", "").startswith("/settings/")]
    # One form for every value; the actions apart, each its own small form.
    assert actions.count("/settings/save") == 1
    assert {"/settings/open", "/settings/category-remove"} <= set(actions)
    for attrs, fields in forms:
        if not attrs.get("action", "").startswith("/settings/"):
            continue
        assert "csrf" in dict(fields), attrs
        if attrs["action"] != "/settings/open":
            assert ("pin", pin) in fields, attrs


def test_enter_in_any_field_submits_the_one_save(client: UiClient) -> None:
    """Enter in a field submits its form's first submit button: in the page's one form
    that is Save and only Save. Every action button inside it names its own form."""
    text = page(client)
    main = text.split('id="settings"', 1)[1].split("</form>", 1)[0]
    buttons = re.findall(r"<button\b[^>]*>", main)
    own = [b for b in buttons if " form=" not in b and 'type="submit"' in b]
    assert own == ['<button type="submit" class="primary">'], own
    # Discard is the form's own reset (it works with no script); no other kind.
    assert [b for b in buttons if 'type="submit"' not in b] == [
        '<button type="reset" class="small quiet">'
    ]
    assert main.count("<form") == 0  # no form inside the form
    for target in re.findall(r' form="([^"]+)"', main):
        assert re.search(rf'<form [^>]*id="{target}"', text), target  # its own form exists


def test_every_label_is_tied_to_its_control(client: UiClient) -> None:
    text = page(client)
    for control in re.findall(r"<(?:input|select)\b[^>]*>", text):
        if 'type="hidden"' in control:
            continue
        name = re.search(r'name="([^"]+)"', control)
        assert name is not None, control
        before = text[: text.index(control)]
        assert before.rfind("<label") > before.rfind("</label>"), control  # inside a label


def test_settings_need_the_session(client: UiClient) -> None:
    for where in ("/settings", "/settings/restore"):
        assert UiClient(client.port, client.name).get(where).status == 403


def test_the_address_takes_nothing_else(client: UiClient) -> None:
    for query in ("?x=1", "?n=a&n=b", "?path=/etc"):
        assert client.get(f"/settings{query}").status == 400
    assert client.get("/settings/restore?x=1").status == 400


def test_an_outcome_no_longer_kept_says_so(client: UiClient) -> None:
    assert "no longer kept" in client.get("/settings?n=AAAAAAAAAAAAAAAA").text


def test_without_its_file_the_page_only_reads(serve: list[Ui], cfg: Config, path: Path) -> None:
    c = start(serve, cfg, None)
    text = page(c)
    assert "does not know its configuration file" in text and "settings-form" not in text
    csrf = re.search(r'name="csrf" value="([^"]+)"', text)
    assert csrf is not None
    before = path.read_bytes()
    reply = post(
        c, "/settings/save", {"csrf": csrf.group(1), "section": "reading", "pin": "0" * 20}
    )
    assert reply.status == 303
    assert "does not know its configuration file" in c.get(reply.headers["Location"]).text
    assert "does not know" in c.get("/settings/restore").text
    reply = post(c, "/settings/open", {"csrf": csrf.group(1)})
    assert "does not know" in c.get(reply.headers["Location"].split("#")[0]).text
    unchanged(path, before)


def test_an_invalid_file_is_shown_with_the_field_and_why(client: UiClient, path: Path) -> None:
    path.write_text(path.read_text(encoding="utf-8").replace('"12:30"', '"25:99"'), "utf-8")
    text = page(client)
    assert "cannot be used" in text
    assert "schedule.time" in text and "valid 24-hour time" in text
    assert "settings-form" not in text  # nothing to change but the file itself
    path.write_text("a: [1\n", encoding="utf-8")
    assert "not valid YAML (line 2" in page(client)
    path.write_bytes(b"\xff\xfe")
    assert "not UTF-8" in page(client)
    path.unlink()
    assert "There is no configuration file there" in page(client)


# --- each setting, end to end ----------------------------------------------------------


def test_vision_on_is_saved_with_comments_kept_and_a_backup(
    client: UiClient, path: Path, serve: list[Ui]
) -> None:
    before = path.read_bytes()
    kept = comments(path)
    text = change(client, "reading", vision="1", ocr="1")
    assert "Saved." in text and "Images to the model (vision)" in text and "off → on" in text
    assert "Restore the previous settings" in text
    assert on_disk(path)["vision"] == {"enabled": True}
    assert "  enabled: true  # images stay here" in path.read_text(encoding="utf-8")
    assert [c for c in kept if "images stay here" not in c] == [
        c for c in comments(path) if "images stay here" not in c
    ]
    (backup,) = config_edit.backups(path)
    assert backup.read_bytes() == before
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 == stat.S_IMODE(backup.stat().st_mode)
    assert serve[0].config.vision.enabled  # the server goes on with what it saved


def test_ocr_and_search_by_meaning(client: UiClient, path: Path) -> None:
    change(client, "reading", semantic="1")
    data = on_disk(path)
    assert data["ocr"] == {"enabled": False}
    assert data["search"] == {"semantic": {"enabled": True}}
    assert data["vision"] == {"enabled": False}


def test_saving_what_is_already_there_writes_nothing(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    assert str(settings.NOTHING) in text_of(change(client, "reading", **READING))
    unchanged(path, before)


def test_the_provider_is_a_fixed_choice(client: UiClient, path: Path) -> None:
    text = page(client)
    # One radio per provider, its privacy note under it (#126 pass 2).
    labels = re.findall(
        r'<input type="radio" name="choice" value="(\d+)"[^>]*><span>([^<]+)</span>', text
    )
    offered = dict(labels)
    assert offered["0"] == "Demo mode (no AI, sample results)"
    anthropic = next(k for k, v in offered.items() if v.endswith("via the Anthropic API"))
    assert "Gemma 4, on this Mac" in offered.values()  # the name; the id beside it
    assert '<code class="model-id">gemma4:e4b</code>' in text
    assert not any("OpenAI" in v for v in offered.values())  # the file names no server
    assert 'name="base_url"' not in text and 'type="url"' not in text
    text = change(client, "provider", choice=anthropic)
    assert "Who classifies" in text and "fake → anthropic" in text
    data = on_disk(path)
    assert data["provider"] == {"name": "anthropic", "model": "claude-haiku-5-5"}
    assert '  name: "anthropic"  # offline' in path.read_text(encoding="utf-8")
    assert "Anthropic API key: not set" in page(client)


def test_by_type_can_be_chosen_and_left_for_an_ai(client: UiClient, path: Path) -> None:
    def offered(text: str) -> dict[str, str]:
        found = re.findall(r'name="choice" value="(\d+)"[^>]*><span>([^<]+)<', text)
        return {label: value for value, label in found}

    text = change(client, "provider", choice=offered(page(client))["By type (no AI)"])
    assert load_config(path).provider.name == "by-type"
    assert "Files are sorted by extension and keep their names" in text_of(text)
    # A file written by `flib init --by-type` names no model: leaving adds the AI's.
    written = path.read_text(encoding="utf-8")
    path.write_text(re.sub(r"\n  model: [^\n]*", "", written, count=1), encoding="utf-8")
    label = next(k for k in offered(page(client)) if "Anthropic" in k)
    change(client, "provider", choice=offered(page(client))[label])
    provider = load_config(path).provider
    assert (provider.name, provider.model) == ("anthropic", "claude-haiku-5-5")


def test_a_provider_choice_the_page_never_offered_is_refused(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    csrf, pin = form_values(client)
    for value in ("99", "-1", "anthropic", "", "1e3", "\u0661"):  # the last: Arabic-Indic 1
        fields = {"csrf": csrf, "pin": pin, "section": "provider", "choice": value}
        assert post(client, "/settings/save", fields).status == 400, value
    unchanged(path, before)


def test_ollama_is_offered_only_on_this_mac_and_a_server_only_as_the_file_has_it(
    tmp_path: Path, downloads: Path
) -> None:
    from file_librarian.config import parse_config

    remote = parse_config(
        {
            "inputs": [str(downloads)],
            "provider": {
                "name": "openai-compat",
                "model": "m",
                "base_url": "https://api.example.com/v1/route-SECRET",
            },
        }
    )
    labels = [c.label for c in settings.provider_choices(remote)]
    assert labels[0] == "m, via the API at api.example.com"  # an id it cannot read: as is
    assert not any("Ollama" in label for label in labels)
    assert "route-SECRET" not in " ".join(labels) + settings.leaves(remote)
    assert settings.leaves(remote).endswith("go to api.example.com.")
    local = parse_config(
        {
            "inputs": [str(downloads)],
            "provider": {"name": "ollama", "model": "m", "base_url": "http://127.0.0.1:11434/v1"},
        }
    )
    assert settings.leaves(local) == "Nothing leaves this Mac: the model runs here."
    # Another server is never suggested with a model the page made up.
    assert [c.model for c in settings.provider_choices(remote) if c.name == "openai-compat"] == [
        "m"
    ]
    anthropic = parse_config(
        {
            "inputs": [str(downloads)],
            "provider": {"name": "anthropic", "model": "m", "base_url": "https://h.example/v1"},
        }
    )
    assert not any(c.name == "openai-compat" for c in settings.provider_choices(anthropic))


def test_cost_caps(client: UiClient, path: Path) -> None:
    change(client, "costs", per_run="2.5", per_day="amount", day_amount="4")
    assert on_disk(path)["limits"] == {"max_cost_usd_per_run": 2.5, "max_cost_usd_per_day": 4.0}
    assert "  max_cost_usd_per_run: 2.5  # estimated" in path.read_text(encoding="utf-8")
    change(client, "costs", per_run="", per_day="none")
    assert on_disk(path)["limits"] == {"max_cost_usd_per_run": None, "max_cost_usd_per_day": None}
    assert load_config(path).limits.cost_cap_per_day is None
    change(client, "costs", per_run="1", per_day="default")
    assert on_disk(path)["limits"] == {"max_cost_usd_per_run": 1.0}
    assert load_config(path).limits.cost_cap_per_day == 3.0
    assert "Three times the cap per run" in page(client)


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        ({"per_run": "abc", "per_day": "default"}, "the cap per run must be an amount"),
        ({"per_run": "0", "per_day": "default"}, "the cap per run must be an amount"),
        ({"per_run": "-1", "per_day": "default"}, "the cap per run must be an amount"),
        ({"per_run": "5000", "per_day": "default"}, "the cap per run must be an amount"),
        ({"per_run": "1", "per_day": "amount", "day_amount": ""}, "the daily cap must be"),
        ({"per_run": "1", "per_day": "amount", "day_amount": "1e3"}, "the daily cap must be"),
    ],
)
def test_a_bad_amount_is_said_and_nothing_is_written(
    client: UiClient, path: Path, fields: dict[str, str], says: str
) -> None:
    before = path.read_bytes()
    text = change(client, "costs", **fields)
    assert "Not saved" in text and says in text
    unchanged(path, before)


def test_notifications_is_the_summary_alone(client: UiClient, path: Path) -> None:
    change(client, "notifications")  # the box unticked
    data = on_disk(path)
    assert data["summary"] == {"notify": False} and "due" not in data
    section = page(client)
    section = section[section.index('id="s-notifications"') :].split("</section>", 1)[0]
    assert "Notify me with the periodic summary" in section
    for gone in ('name="remind"', 'name="days"', 'name="kinds"', "due"):
        assert gone not in section, gone


def test_the_reminder_fields_of_an_earlier_page_are_refused(client: UiClient, path: Path) -> None:
    """A Settings page an earlier flib showed (left open in a tab) had the reminder
    fields: its form is not this page's (400), and nothing is written."""
    before = path.read_bytes()
    csrf, pin = form_values(client)
    for extra in ({"remind": "1"}, {"days": "3"}, {"kinds": ["bill"]}):
        fields = {"csrf": csrf, "pin": pin, "notify": "1", **extra}
        assert post(client, "/settings/save", fields).status == 400, extra
    unchanged(path, before)


def test_duplicates(client: UiClient, path: Path) -> None:
    change(client, "duplicates", duplicates="leave")
    assert on_disk(path)["duplicates"] == "leave"


def test_the_language_never_moves_the_library(client: UiClient, path: Path) -> None:
    old = load_config(path)
    text = change(client, "language", language="pt-BR")
    # The page after the change already speaks the new language (#126).
    assert '<html lang="pt-BR">' in text and "Idioma" in text
    assert "English → Português (Brasil)" in text  # each language by its own name
    new = load_config(path)
    assert new.language == "pt-BR"
    assert new.output_root == old.output_root and new.review_folder == old.review_folder
    assert [c.name for c in new.categories] == [c.name for c in old.categories]
    assert new.ocr.languages == old.ocr.languages
    assert new.duplicates_folder == old.duplicates_folder
    assert "# names in English" in path.read_text(encoding="utf-8")  # its comment stays


# --- categories ------------------------------------------------------------------------


def test_a_category_is_added_with_its_hint_and_layout(client: UiClient, path: Path) -> None:
    old = [c.name for c in load_config(path).categories]
    change(client, "category-add", name="Taxes", hint="tax returns", layout="year")
    categories = on_disk(path)["categories"]
    assert isinstance(categories, list)
    assert [c["name"] for c in categories] == [*old, "Taxes"]  # the defaults, written out
    assert categories[-1] == {
        "name": "Taxes",
        "hint": "tax returns",
        "rename": False,
        "layout": "{year}",
    }
    change(client, "category-add", name="Manuals", rename="1", layout="none")
    assert on_disk(path)["categories"][-1] == {"name": "Manuals"}  # type: ignore[index]


@pytest.mark.parametrize(
    ("name", "says"),
    [
        (".hidden", "must not start with &#x27;.&#x27;"),
        ("a/b", "plain folder name"),
        ("Finance", "same folder as"),
        ("finance", "same folder as"),
        ("", "a category needs a name"),
        ("x‮", "invisible characters"),
    ],
)
def test_a_bad_category_name_is_said_with_its_field(
    client: UiClient, path: Path, name: str, says: str
) -> None:
    before = path.read_bytes()
    text = change(client, "category-add", name=name, hint="a hint", layout="none")
    assert says in text, text
    unchanged(path, before)


def test_a_long_or_multiline_hint_is_refused(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    assert "the hint is longer than 300" in change(
        client, "category-add", name="A", hint="x" * 301, layout="none"
    )
    assert "the hint has invisible characters" in change(
        client, "category-add", name="A", hint="a\u0007b", layout="none"
    )
    unchanged(path, before)


def test_keeping_original_names_is_one_box_above_the_categories(
    client: UiClient, path: Path, serve: list[Ui]
) -> None:
    text = page(client)
    assert ("keep_names", "1") not in main_form(text)  # off by default
    assert "Keep original file names" in text_of(text)
    categories = text.split('id="s-categories"', 1)[1]
    assert categories.index('name="keep_names"') < categories.index('name="cat.0.category"')
    before = comments(path)
    saved = change(client, "names", keep_names="1")
    assert "<strong>Keep original file names</strong>: the default → on" in saved
    assert on_disk(path)["naming"] == {"keep_original": True}
    assert comments(path) == before  # only the new key is written
    assert serve[0].config.naming.keep_original
    assert ("keep_names", "1") in main_form(page(client))
    change(client, "names")  # unticked
    assert on_disk(path)["naming"] == {"keep_original": False}
    assert not load_config(path).naming.keep_original


def test_keep_names_is_a_box_or_nothing(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    body = section_form(page(client), "names", {"keep_names": "yes"})
    assert post(client, "/settings/save", body).status == 400
    twice = section_form(page(client), "names", {"keep_names": ["1", "1"]})
    assert post(client, "/settings/save", twice).status == 400
    unchanged(path, before)


def test_a_category_is_edited(client: UiClient, path: Path) -> None:
    change(
        client,
        "category-edit",
        hint_field="1",
        category="Images",
        name="Pictures",
        hint="photos",
        layout="year-month",
    )
    categories = load_config(path).categories
    pictures = next(c for c in categories if c.name == "Pictures")
    assert pictures.hint == "photos" and pictures.layout == "{year}/{month}"
    assert not pictures.rename and all(c.name != "Images" for c in categories)
    change(
        client,
        "category-edit",
        hint_field="1",
        category="Pictures",
        name="Pictures",
        hint="",
        layout="none",
        rename="1",
    )
    written = on_disk(path)["categories"]
    assert isinstance(written, list)
    raw = next(c for c in written if c["name"] == "Pictures")
    assert raw == {"name": "Pictures", "rename": True}


def test_a_category_that_holds_files_is_renamed_only_by_reprocess(
    client: UiClient, cfg: Config, path: Path, downloads: Path
) -> None:
    fill(downloads, cfg, {"bill.pdf": answer("Finance", confidence=0.95)})
    before = path.read_bytes()
    text = change(
        client,
        "category-edit",
        hint_field="1",
        category="Finance",
        name="Money",
        layout="none",
        rename="1",
    )
    assert "was not renamed" in text and "the index has 1 file in it" in text
    assert "<code>flib reprocess --rename-category Finance Money</code>" in text
    text = change(client, "category-remove", category="Finance")
    assert "was not removed" in text and "--remove-category" in text
    unchanged(path, before)
    # Its hint can still change: nothing moves for that.
    change(
        client,
        "category-edit",
        hint_field="1",
        category="Finance",
        name="Finance",
        hint="money",
        layout="none",
        rename="1",
    )
    assert load_config(path).category("Finance").hint == "money"  # type: ignore[union-attr]


def test_a_category_whose_folder_has_files_is_not_renamed(
    client: UiClient, cfg: Config, path: Path
) -> None:
    folder = cfg.output_root / "Images"
    folder.mkdir(parents=True)
    (folder / ".DS_Store").write_bytes(b"")
    change(
        client,
        "category-edit",
        hint_field="1",
        category="Images",
        name="Pics",
        layout="none",
        rename="1",
    )
    assert load_config(path).category("Pics") is not None  # only .DS_Store: empty
    folder = cfg.output_root / "Pics"
    folder.mkdir()
    (folder / "photo.png").write_bytes(b"x")
    before = path.read_bytes()
    text = change(client, "category-remove", category="Pics")
    assert "its folder is not empty" in text
    assert path.read_bytes() == before


def test_an_empty_category_is_removed(client: UiClient, path: Path) -> None:
    change(client, "category-remove", category="Images")
    assert load_config(path).category("Images") is None


def test_a_category_an_input_files_into_is_kept(
    serve: list[Ui], fake_home: Path, downloads: Path
) -> None:
    target = fake_home / "c.yaml"
    target.write_text(
        f"inputs:\n  - path: {json.dumps(str(downloads))}\n    category: Images\n"
        "provider: {name: fake, model: x}\n",
        encoding="utf-8",
    )
    c = start(serve, load_config(target), target)
    text = change(c, "category-remove", category="Images")
    assert "files everything in it" in text
    assert config_edit.backups(target) == []


def test_an_unknown_category_is_stale_and_a_bad_layout_is_refused(
    client: UiClient, path: Path
) -> None:
    before = path.read_bytes()
    assert "changed since" in change(client, "category-remove", category="Nope")
    csrf, pin = form_values(client)
    fields = {
        "csrf": csrf,
        "pin": pin,
        "section": "category-add",
        "name": "A",
        "layout": "{year}/../x",
    }
    assert post(client, "/settings/save", fields).status == 400
    unchanged(path, before)


def test_hostile_category_names_are_text(serve: list[Ui], fake_home: Path, downloads: Path) -> None:
    target = fake_home / "c.yaml"
    target.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        f"categories:\n  - name: {json.dumps(EVIL)}\n    hint: {json.dumps(EVIL)}\n"
        "  - name: Other\n",
        encoding="utf-8",
    )
    c = start(serve, load_config(target), target)
    text = page(c)
    assert "&lt;img src=x onerror=alert(1)&gt; {{csrf}}" in text
    change(
        c,
        "category-edit",
        hint_field="1",
        category=EVIL,
        name=EVIL,
        hint="calm",
        layout="none",
        rename="1",
    )
    assert load_config(target).category(EVIL).hint == "calm"  # type: ignore[union-attr]


# --- folders ---------------------------------------------------------------------------


def test_the_desktop_is_added_with_inits_rules_and_removed(
    client: UiClient, path: Path, fake_home: Path
) -> None:
    (fake_home / "Desktop").mkdir()
    text = page(client)
    assert "Organize Desktop too" in text and "Organize Downloads too" not in text
    change(client, "input-add", folder="desktop")
    inputs = on_disk(path)["inputs"]
    assert isinstance(inputs, list) and inputs[1]["path"] == "~/Desktop"
    config = load_config(path)
    assert config.inputs[1].min_age_days == 7 and config.inputs[1].folders == "ignore"
    assert "# the fake Downloads" in path.read_text(encoding="utf-8")
    assert "Stop organizing" in page(client)
    change(client, "input-remove", index="1")
    assert load_config(path).input_paths == [config.input_paths[0]]
    assert "Stop organizing" not in page(client)  # never the last one


def test_the_last_input_cannot_be_removed(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    assert "at least one input folder" in change(client, "input-remove", index="0")
    csrf, pin = form_values(client)
    for index in ("1", "x", "-1"):
        fields = {"csrf": csrf, "pin": pin, "section": "input-remove", "index": index}
        assert post(client, "/settings/save", fields).status == 400
    # Its own route takes only what its form sends: the old per-section field is refused.
    fields = {"csrf": csrf, "pin": pin, "index": "0", "section": "inputs"}
    assert post(client, "/settings/input-remove", fields).status == 400
    unchanged(path, before)


def test_a_folder_is_never_taken_from_the_form(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    csrf, pin = form_values(client)
    for folder in ("/", "~", "../../etc", "/Users", "documents", ""):
        fields = {"csrf": csrf, "pin": pin, "section": "input-add", "folder": folder, "path": "/"}
        assert post(client, "/settings/save", fields).status == 400, folder
    unchanged(path, before)


def test_a_desktop_that_is_a_link_is_refused(
    client: UiClient, path: Path, fake_home: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (fake_home / "Desktop").symlink_to(elsewhere)
    assert "Desktop can&#x27;t be organized: it is a link" in page(client)
    before = path.read_bytes()
    assert "was not added: it is a link" in change(client, "input-add", folder="desktop")
    unchanged(path, before)


def test_what_may_be_an_input(
    cfg: Config, fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = fake_home / "Library" / "Mail"
    library.mkdir(parents=True)
    hidden = fake_home / ".secret"
    hidden.mkdir()
    afile = fake_home / "notes.txt"
    afile.write_text("x", encoding="utf-8")
    cfg.output_root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    cases = {
        Path("/"): "too broad",
        fake_home: "too broad",
        library: "a system folder",
        hidden: "hidden",
        afile: "not a folder",
        fake_home / "missing": "no such folder",
        cfg.output_root: "the library",
        cfg.input_paths[0]: "an input folder already",
        outside: "outside your home folder",
        Path("relative"): "not a plain folder path",
        Path(f"{fake_home}/a/../b"): "not a plain folder path",
    }
    for folder, says in cases.items():
        why = settings.folder_problem(folder, cfg)
        assert why is not None and says in why, (folder, why)
    good = fake_home / "Desktop"
    good.mkdir()
    assert settings.folder_problem(good, cfg) is None
    monkeypatch.setattr(os, "getuid", lambda: 12345)
    assert settings.folder_problem(good, cfg) == "it is not your folder"


# --- the schedule ----------------------------------------------------------------------


def loaded(state: Path) -> dict[str, str]:
    return json.loads(state.read_text()) if state.exists() else {}


def test_a_daily_schedule_is_installed_and_written(
    client: UiClient, path: Path, fake_launchd: Path
) -> None:
    text = change(client, "schedule", route="/settings/schedule", mode="daily", time="09:15")
    assert "Daily run scheduled at 09:15" in text
    assert "<code>flib doctor</code> checks" in text
    assert on_disk(path)["schedule"] == {"time": "09:15", "mode": "daily"}
    assert '  time: "09:15"  # the daily run' in path.read_text(encoding="utf-8")
    assert scheduler.LABEL in loaded(fake_launchd)
    assert scheduler.status().time == "09:15"
    assert scheduler.scheduled_config() == path.resolve()
    assert 'value="daily" checked' in page(client)


def test_watch_mode_and_off(client: UiClient, path: Path, fake_launchd: Path) -> None:
    text = change(client, "schedule", route="/settings/schedule", mode="watch", time="")
    assert "Watch mode on" in text
    assert set(loaded(fake_launchd)) == {scheduler.WATCH_LABEL}
    assert on_disk(path)["schedule"] == {"time": "12:30", "mode": "watch"}
    change(client, "schedule", route="/settings/schedule", mode="both", time="07:00")
    assert set(loaded(fake_launchd)) == {scheduler.LABEL, scheduler.WATCH_LABEL}
    before = path.read_bytes()
    text = change(client, "schedule", route="/settings/schedule", mode="off", time="07:00")
    assert "The schedule is off" in text
    assert loaded(fake_launchd) == {} and not scheduler.status().installed
    assert path.read_bytes() == before  # off is launchd only, as `flib schedule --remove`
    again = change(client, "schedule", route="/settings/schedule", mode="off")
    assert str(settings.NOTHING) in text_of(again)


def test_adding_an_input_refreshes_watch_mode(
    client: UiClient, path: Path, fake_home: Path
) -> None:
    change(client, "schedule", route="/settings/schedule", mode="watch", time="12:30")
    (fake_home / "Desktop").mkdir()
    text = change(client, "input-add", folder="desktop")
    assert "Watch mode" in text and "now watches these folders" in text
    assert str(fake_home / "Desktop") in scheduler.status().watch_paths


def test_launchd_refusing_is_said_honestly(
    client: UiClient, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_LAUNCHD_FAIL", "bootstrap")
    text = change(client, "schedule", route="/settings/schedule", mode="daily", time="08:00")
    assert "launchd did not take the schedule (the settings were saved)" in text
    assert "<code>flib schedule</code> in Terminal says why" in text
    assert "Restore the previous settings" in text
    assert on_disk(path)["schedule"] == {"time": "08:00", "mode": "daily"}


@pytest.mark.parametrize("fields", [{"mode": "hourly"}, {"mode": "daily", "time": "x"}])
def test_a_bad_schedule_is_refused(client: UiClient, path: Path, fields: dict[str, str]) -> None:
    before = path.read_bytes()
    reply = post(client, "/settings/save", section_form(page(client), "schedule", fields))
    if fields["mode"] == "hourly":
        assert reply.status == 400
    else:
        assert "24-hour time" in client.get(reply.headers["Location"]).text
    unchanged(path, before)
    assert not scheduler.status().installed


def test_the_schedule_warns_about_a_key_only_in_the_environment(
    client: UiClient, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = page(client)
    anthropic = next(
        k
        for k, v in re.findall(r'name="choice" value="(\d+)"[^>]*><span>([^<]+)<', text)
        if "Anthropic" in v
    )
    change(client, "provider", choice=anthropic)
    text = change(client, "schedule", route="/settings/schedule", mode="daily", time="09:00")
    assert "No API key is set" in text
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    text = change(client, "schedule", route="/settings/schedule", mode="daily", time="09:01")
    assert "only in this Terminal" in text and SECRET not in text


# --- one Save for the page -------------------------------------------------------------


def save_with(c: UiClient, changes: dict[str, dict[str, str | list[str]]]) -> str:
    """Change several sections on one page, as a person does, then the one Save."""
    text = page(c)
    body = main_form(text)
    for section, fields in changes.items():
        names = SECTION_FIELDS[section]
        body = [(k, v) for k, v in body if k not in names]
        for k, v in fields.items():
            body += [(k, x) for x in (v if isinstance(v, list) else [v])]
    reply = post(c, "/settings/save", body)
    assert reply.status == 303, (reply.status, reply.text)
    result = c.get(reply.headers["Location"].split("#", 1)[0])
    assert_safe(result.text)
    return result.text


def test_two_sections_are_saved_together_in_one_write(client: UiClient, path: Path) -> None:
    text = save_with(
        client,
        {"reading": {"vision": "1", "ocr": "1"}, "duplicates": {"duplicates": "leave"}},
    )
    data = on_disk(path)
    assert data["vision"] == {"enabled": True} and data["duplicates"] == "leave"
    assert len(config_edit.backups(path)) == 1  # one write, one backup, one Restore step
    assert text.count("Saved.") == 1
    assert "<strong>Images to the model (vision)</strong>: off → on" in text
    assert re.search(r"<strong>Duplicates</strong>: [^<]* → leave", text)


def test_one_bad_value_among_good_ones_writes_nothing(client: UiClient, path: Path) -> None:
    """All or nothing: a refused cap next to good changes elsewhere writes none of them;
    the page says what and where (a link to its section, the problem again there) and
    keeps everything as typed."""
    before = path.read_bytes()
    text = save_with(
        client,
        {
            "reading": {"vision": "1", "ocr": "1"},
            "costs": {"per_run": "abc", "per_day": "amount", "day_amount": "2"},
            "schedule": {"mode": "daily", "time": "25:00"},
        },
    )
    unchanged(path, before)
    assert "Nothing was saved: 2 settings need a look." in text
    assert '<a href="#s-costs">Cost caps</a>' in text  # the summary links each section
    assert '<a href="#s-schedule">When to organize</a>' in text
    costs = text[text.index('id="s-costs"') :].split("</section>", 1)[0]
    assert "the cap per run must be an amount" in costs  # and says it in its section
    fields = dict(main_form(text))
    assert fields["per_run"] == "abc" and fields["day_amount"] == "2"  # as typed
    assert fields["per_day"] == "amount" and fields["time"] == "25:00"
    assert fields["vision"] == "1"  # the good changes are kept on the page too
    again = page(client)  # and only on the page right after it
    assert dict(main_form(again)).get("vision") is None


def test_launchd_refusing_never_undoes_what_was_saved(
    client: UiClient, path: Path, monkeypatch: pytest.MonkeyPatch, fake_launchd: Path
) -> None:
    monkeypatch.setenv("FAKE_LAUNCHD_FAIL", "bootstrap")
    text = save_with(
        client,
        {"reading": {"vision": "1", "ocr": "1"}, "schedule": {"mode": "daily", "time": "08:00"}},
    )
    data = on_disk(path)
    assert data["vision"] == {"enabled": True}  # saved
    assert data["schedule"] == {"time": "08:00", "mode": "daily"}
    assert "launchd did not take the schedule (the settings were saved)" in text  # both said
    assert "<strong>Images to the model (vision)</strong>: off → on" in text
    assert "Restore the previous settings" in text and len(config_edit.backups(path)) == 1


def test_an_unchanged_schedule_never_asks_launchd(
    client: UiClient, path: Path, fake_launchd: Path
) -> None:
    """The schedule as the page showed it is no change: saving another section leaves
    launchd alone (and the file's schedule untouched)."""
    save_with(client, {"duplicates": {"duplicates": "leave"}})
    assert loaded(fake_launchd) == {} and not scheduler.status().installed
    assert on_disk(path)["schedule"] == {"time": "12:30"}


# --- #158: what the page showed is what the Save changes ----------------------


def test_launchd_changed_since_the_page_was_shown_refuses_the_save(
    client: UiClient, path: Path, fake_launchd: Path
) -> None:
    """The page showed no schedule; then `flib schedule` (Terminal, same file) installs
    the daily run. A Save of an unrelated setting from the page still open must not
    remove it as if "off" were asked: the page is stale for the schedule, refused whole,
    and shown again with launchd as it is now (the typed "off" not put back)."""
    body = main_form(page(client))
    assert ("mode", "off") in body
    scheduler.install_for(path, load_config(path), "12:30", "daily")
    before = path.read_bytes()
    body = [(k, "leave" if k == "duplicates" else v) for k, v in body]
    reply = post(client, "/settings/save", body)
    assert reply.status == 303
    text = client.get(reply.headers["Location"].split("#", 1)[0]).text
    unchanged(path, before)
    assert scheduler.status().installed and scheduler.status().mode == "daily"
    schedule = text[text.index('id="s-schedule"') :].split("</section>", 1)[0]
    assert "The schedule changed since this page was shown" in schedule
    fields = dict(main_form(text))
    assert fields["mode"] == "daily"  # launchd as it is, not the "off" that was sent
    assert fields["duplicates"] == "leave"  # the rest as typed
    reply = post(client, "/settings/save", main_form(text))  # saving that page is fine
    assert on_disk(path)["duplicates"] == "leave" and scheduler.status().installed


def test_launchd_unreadable_offers_no_schedule_and_its_save_leaves_launchd_alone(
    client: UiClient, path: Path, fake_launchd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page shown while launchd's state could not be read never shows "off" as if it
    were the state: it has no schedule fields, and its Save never touches launchd."""
    scheduler.install_for(path, load_config(path), "12:30", "daily")
    real = scheduler.status

    def unreadable(*, probe: bool = True) -> scheduler.Status:
        raise scheduler.ScheduleError("transient")

    monkeypatch.setattr(scheduler, "status", unreadable)
    text = page(client)
    monkeypatch.setattr(scheduler, "status", real)
    body = main_form(text)
    assert ("schedule", settings.UNREADABLE) in body
    assert not {"mode", "time", "takeover"} & {k for k, _ in body}
    assert "The schedule cannot change from here until it can." in text_of(text)
    forged = [*body, ("mode", "off")]  # such a page never sends a mode
    assert post(client, "/settings/save", forged).status == 400
    body = [(k, "leave" if k == "duplicates" else v) for k, v in body]
    assert post(client, "/settings/save", body).status == 303
    assert on_disk(path)["duplicates"] == "leave"
    assert scheduler.status().installed and scheduler.status().mode == "daily"


def test_a_refused_save_shown_again_over_a_changed_file_is_not_replayed(
    client: UiClient, path: Path
) -> None:
    """A refused Save's page, reloaded after the file changed by hand: its typed values
    are not put back over the new file (the next Save would undo the hand edit
    unseen); the page says the file changed and shows it as it is."""
    body = [(k, "abc" if k == "per_run" else v) for k, v in main_form(page(client))]
    reply = post(client, "/settings/save", body)
    location = reply.headers["Location"].split("#", 1)[0]
    assert "Nothing was saved" in client.get(location).text  # refused: values kept
    text = path.read_text(encoding="utf-8").replace("run: 1.00", "run: 5.00")
    path.write_text(text, encoding="utf-8")
    again = client.get(location).text
    assert str(settings.STALE).split(":", 1)[0] in text_of(again)
    fields = dict(main_form(again))
    assert fields["per_run"] == "5.00"  # the file, as it is now, not the "abc" typed
    reply = post(client, "/settings/save", [*main_form(again)])
    assert on_disk(path)["limits"] == {"max_cost_usd_per_run": 5.0}


def test_a_new_category_and_a_language_change_in_one_save(
    serve: list[Ui], fake_home: Path, downloads: Path
) -> None:
    """A file without ``categories`` (the language's defaults): a category added, one
    edited, and the language changed in one Save. Both the categories and the language
    write the whole list: the categories' (the defaults with the changes on top) is the
    one written, never silently replaced by the language's unedited copy."""
    path = fake_home / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n",
        encoding="utf-8",
    )
    client = start(serve, load_config(path), path)
    body = main_form(page(client))
    first = next(v for k, v in body if k == "cat.0.category")
    body = [(k, v) for k, v in body if not k.startswith("new.") and k not in ("language",)]
    body = [(k, f"{first} 2" if k == "cat.0.name" else v) for k, v in body]
    body += [("new.name", "Receipts2"), ("new.layout", "none"), ("language", "pt-BR")]
    reply = post(client, "/settings/save", body)
    assert reply.status == 303
    data = on_disk(path)
    categories = data["categories"]
    assert isinstance(categories, list)
    names = [c["name"] for c in categories]
    assert data["language"] == "pt-BR"
    assert names[0] == f"{first} 2" and names[-1] == "Receipts2"
    assert data["output_root"] and data["review_folder"]  # the rest of what it brings


def test_removing_the_schedule_failing_says_the_rest_was_saved(
    client: UiClient, path: Path, fake_launchd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scheduler.install_for(path, load_config(path), "12:30", "daily")

    def refuse() -> None:
        raise scheduler.ScheduleError("busy")

    monkeypatch.setattr(scheduler, "remove", refuse)
    text = save_with(client, {"schedule": {"mode": "off"}, "duplicates": {"duplicates": "leave"}})
    assert on_disk(path)["duplicates"] == "leave"
    assert "The settings were saved.</strong> The schedule could not be removed" in text
    assert "Restore the previous settings" in text


# --- #158 in a real browser: what the page says is unsaved -------------------


def save_bar(text: str) -> str:
    return text[text.index('class="save-bar') :].split("</form>", 1)[0]


def bar_words(text: str) -> str:
    """What the Save bar says (its text, not the words it holds for the script)."""
    found = re.search(r'id="save-state"[^>]*>([^<]*)<', text)
    assert found is not None
    return found.group(1)


def test_a_refused_save_is_unsaved_without_script_and_discard_goes_to_the_file(
    client: UiClient, path: Path
) -> None:
    """A refused Save's page holds what was typed, which is not the file: the page says
    it is unsaved, in how many sections, without any script (the bar's words, its
    state), gives settings.js the file's values to compare each field with, and its
    Discard leads back to the file's values (the page again), not to what was typed (a
    form reset would). A typed field of "Add a category" counts too."""
    plain = page(client)
    assert "data-file" not in plain and 'type="reset"' in save_bar(plain)
    text = save_with(
        client,
        {"costs": {"per_run": "abc", "per_day": "default", "day_amount": ""}},
    )
    assert "Nothing was saved" in text
    bar = save_bar(text)
    assert bar_words(text) == "1 unsaved change in Cost caps" and "is-dirty" in bar
    assert '<a href="/settings" class="button small quiet">Discard</a>' in bar
    assert 'type="reset"' not in bar
    found = re.search(r'data-file="([^"]*)"', text)
    assert found is not None
    values = json.loads(html.unescape(found.group(1)))
    assert values["per_run"] == ["1.00"] and "csrf" not in values and "pin" not in values
    body = main_form(page(client))
    body = [(k, "work things" if k == "cat.0.hint" else v) for k, v in body]
    body = [(k, "x" if k == "per_run" else v) for k, v in body]
    reply = post(client, "/settings/save", body)
    text = client.get(reply.headers["Location"].split("#", 1)[0]).text
    assert bar_words(text) == "2 unsaved changes"
    # A hint for a new category without its name: refused, and the hint is unsaved.
    body = [(k, v) for k, v in main_form(page(client)) if k != "new.hint"]
    reply = post(client, "/settings/save", [*body, ("new.hint", "receipts")])
    text = client.get(reply.headers["Location"].split("#", 1)[0]).text
    assert "a category needs a name" in text
    assert bar_words(text) == "1 unsaved change in Categories"


def test_a_stale_tab_lists_what_was_typed_and_puts_nothing_back(
    client: UiClient, path: Path
) -> None:
    """Two tabs: the second's Save is refused (the file changed since). Nothing of it is
    written or put back in the fields (that would undo the first tab's change unseen),
    and nothing is lost unseen either: where that page and the file now differ is listed,
    read only, in the page's words, with both sides: the server cannot tell a typed value
    from an old shown one, so the file's says which (the other tab's change is there)."""
    text = page(client)
    first = section_form(text, "reading", {"vision": "1", "ocr": "1"})
    second = section_form(text, "costs", {"per_run": "2.5", "per_day": "default"})
    second = [(k, v) for k, v in second if k not in ("duplicates",)] + [("duplicates", "leave")]
    assert post(client, "/settings/save", first).status == 303
    reply = post(client, "/settings/save", second)
    shown = client.get(reply.headers["Location"].split("#", 1)[0]).text
    assert_safe(shown)
    words = text_of(shown)
    assert "changed since this page was shown" in words
    assert "Where this page and the file now differ" in words
    assert (
        "Cost caps · Per run, in USD (empty: no cap): this page had “2.5”, the file now has "
        "“1.00”" in words
    )
    assert "this page had Leave them where they are" in words  # a radio by its words
    assert "(vision): this page had off, the file now has on" in words  # the other tab's
    fields = dict(main_form(shown))
    assert fields["per_run"] != "2.5" and fields["duplicates"] == "move"  # the file's
    assert "duplicates" not in on_disk(path) and on_disk(path)["vision"] == {"enabled": True}


def test_a_category_name_left_empty_is_said_never_silently_blocked(
    client: UiClient, path: Path
) -> None:
    """The name of a category is in a "Change" panel that may be closed: a browser would
    refuse to submit an empty required field it cannot show. The server says it instead,
    in the section, naming the category, with its panel open (and only that one)."""
    text = page(client)
    assert re.search(r'name="cat\.\d+\.name"[^>]*required', text) is None
    before = path.read_bytes()
    body = [(k, "" if k == "cat.0.name" else v) for k, v in main_form(text)]
    reply = post(client, "/settings/save", body)
    shown = client.get(reply.headers["Location"].split("#", 1)[0]).text
    unchanged(path, before)
    categories = shown[shown.index('id="s-categories"') :].split("</section>", 1)[0]
    first = dict(main_form(text))["cat.0.category"]
    assert f"the category {first} needs a name" in categories
    assert len(re.findall(r"<details[^>]* open[ >]", categories)) == 1


def test_the_bar_keeps_its_words_on_a_phone_and_leaving_asks_again() -> None:
    """The bar's words are the live region: never hidden, on a phone either. And a
    Save that did not leave the page (stopped, failed) lets leaving ask again."""
    css = (Path(settings.__file__).parent / "static" / "app.css").read_text(encoding="utf-8")
    assert ".save-bar .meta { display: none" not in css
    script = (Path(settings.__file__).parent / "static" / "settings.js").read_text(encoding="utf-8")
    assert '"pageshow"' in script and "setTimeout" in script


# --- the Settings page's forms and requests, hardened (#158) ------------------------------


def typed_changes(c: UiClient) -> list[tuple[str, str]]:
    """The page's one form with two sections changed, as a person leaves it."""
    body = main_form(page(c))
    body = [(k, "leave" if k == "duplicates" else v) for k, v in body]
    return [(k, "2.50" if k == "per_run" else v) for k, v in body]


def test_a_run_in_progress_keeps_what_was_typed(client: UiClient, path: Path, cfg: Config) -> None:
    """A Save refused as a whole (here a run holds the lock, as watch mode does often):
    the page comes back with what was typed, and says it is unsaved; nothing written."""
    before = path.read_bytes()
    with instance_lock(cfg.database):
        reply = post(client, "/settings/save", typed_changes(client))
    shown = client.get(reply.headers["Location"].split("#", 1)[0]).text
    unchanged(path, before)
    fields = dict(main_form(shown))
    assert fields["duplicates"] == "leave" and fields["per_run"] == "2.50"  # as typed
    assert bar_words(shown) == "2 unsaved changes"  # two fields


@pytest.mark.parametrize("error", [OSError("disk full"), config_edit.Changed("raced")])
def test_a_write_that_fails_keeps_what_was_typed(
    client: UiClient, path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """The write itself refused (a full disk; the file changed in the last instant): the
    typed values come back, on the page if the file is the same, listed if not."""
    before = path.read_bytes()

    def refuse(*_: object, **__: object) -> Path:
        raise error

    monkeypatch.setattr(config_edit, "write", refuse)
    reply = post(client, "/settings/save", typed_changes(client))
    shown = client.get(reply.headers["Location"].split("#", 1)[0]).text
    unchanged(path, before)
    assert dict(main_form(shown))["duplicates"] == "leave"  # the same file: on the page


def test_launchd_changed_while_saving_is_left_alone_and_said(
    client: UiClient, path: Path, fake_launchd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``flib schedule`` takes no lock: launchd may change between the start of a Save
    and its call to launchd. It is checked again right before: the settings stay
    saved, launchd is left as it is now, and the page says so."""
    real = config_edit.write

    def write_then_schedule(*args: object, **kwargs: object) -> Path:
        written = real(*args, **kwargs)  # type: ignore[arg-type]
        scheduler.install_for(path, load_config(path), "09:00", "daily")  # in Terminal
        return written

    monkeypatch.setattr(config_edit, "write", write_then_schedule)
    text = save_with(client, {"schedule": {"mode": "watch"}, "duplicates": {"duplicates": "leave"}})
    assert on_disk(path)["duplicates"] == "leave"  # saved
    assert "the schedule changed while they were" in text
    state = scheduler.status()
    assert state.mode == "daily" and state.time == "09:00"  # as Terminal left it


def test_a_stale_list_names_categories_by_name_not_by_place(
    serve: list[Ui], fake_home: Path, downloads: Path
) -> None:
    """The file reordered by hand after the page was shown: what was typed for a
    category is named by that category, not by whichever is now at its place; one
    removed since is said to be gone; one added since is not listed."""
    path = fake_home / "config.yaml"
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        "categories:\n  - name: Alpha\n  - name: Beta\n  - name: Gamma\n",
        encoding="utf-8",
    )
    client = start(serve, load_config(path), path)
    body = main_form(page(client))
    body = [(k, "alpha things" if k == "cat.0.hint" else v) for k, v in body]
    body = [(k, "gamma things" if k == "cat.2.hint" else v) for k, v in body]
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "  - name: Alpha\n  - name: Beta\n  - name: Gamma\n",
            "  - name: Beta\n  - name: Alpha\n  - name: Delta\n",  # Delta: new
        ),
        encoding="utf-8",
    )
    reply = post(client, "/settings/save", body)
    words = text_of(client.get(reply.headers["Location"].split("#", 1)[0]).text)
    assert "Categories · Alpha: Hint for flib" in words and "“alpha things”" in words
    assert "Beta: Hint" not in words
    assert "Gamma (no longer in the file)" in words and "“gamma things”" in words
    listed = words.split("Where this page", 1)[1].split("When to organize", 1)[0]
    assert "Delta" not in listed  # added since: the typed page never had it, nothing to say


def test_a_file_made_invalid_since_still_lists_what_was_typed(client: UiClient, path: Path) -> None:
    """A refused Save, then the file is broken by hand before the page is reloaded: the
    page cannot show the form, but it still lists what was typed (named by the
    configuration in effect), never dropping it unseen."""
    body = [(k, "abc" if k == "per_run" else v) for k, v in typed_changes(client)]
    reply = post(client, "/settings/save", body)
    location = reply.headers["Location"].split("#", 1)[0]
    path.write_text("inputs: [unclosed\n", encoding="utf-8")
    words = text_of(client.get(location).text)
    assert "Where this page and the file now differ" in words
    assert "Leave them where they are" in words and "“abc”" in words


def test_after_a_stale_schedule_the_schedule_is_not_the_persons_change(
    client: UiClient, path: Path, fake_launchd: Path
) -> None:
    """A Save refused because launchd changed since: the schedule the page showed was
    never the person's change, so it is not counted as unsaved; the rest is."""
    body = [(k, "leave" if k == "duplicates" else v) for k, v in main_form(page(client))]
    scheduler.install_for(path, load_config(path), "12:30", "daily")
    reply = post(client, "/settings/save", body)
    shown = client.get(reply.headers["Location"].split("#", 1)[0]).text
    assert "The schedule changed since this page was shown" in text_of(shown)
    assert bar_words(shown) == "1 unsaved change in Folders"  # Folders only, named


NOT_PLISTS = [
    b"\x00 not a plist <<<",  # not a plist at all (ValueError)
    b'<?xml version="1.0"?><plist version="1.0"><dict><key>Label</key>',  # cut short (Expat)
    b'<?xml version="1.0"?><plist version="1.0"><dict><key>Label</key><string>x</string>'
    b"<key>EnvironmentVariables</key><array/></dict></plist>",  # not the shape flib writes
]
"""Agents' files under flib's name it cannot read, each in its own way."""


@pytest.mark.parametrize("data", NOT_PLISTS)
def test_a_launch_agent_that_is_not_a_plist_is_unreadable_not_a_failed_page(
    client: UiClient, path: Path, fake_launchd: Path, data: bytes
) -> None:
    """Anything in ~/Library/LaunchAgents under flib's name that cannot be read is
    "launchd cannot be read now": the page works, without a schedule to change, and its
    Save leaves launchd alone; the Status page says it too, never fails."""
    scheduler.plist_path(scheduler.LABEL).parent.mkdir(parents=True, exist_ok=True)
    scheduler.plist_path(scheduler.LABEL).write_bytes(data)
    text = page(client)
    assert "The state of launchd cannot be read now" in text_of(text)
    assert ("schedule", settings.UNREADABLE) in main_form(text)
    body = [(k, "leave" if k == "duplicates" else v) for k, v in main_form(text)]
    assert post(client, "/settings/save", body).status == 303
    assert on_disk(path)["duplicates"] == "leave"
    assert scheduler.plist_path(scheduler.LABEL).read_bytes() == data  # never touched
    assert client.get("/api/v1/status").status == 200


# --- a double-clicked Save ---------------------------------------------------------------


def test_a_save_sent_twice_is_answered_with_the_first_ones_outcome(
    client: UiClient, path: Path
) -> None:
    """A double click sends the same Save twice; the second carries the pin the first
    changed. It is recognised as the repeat (same session, same pin, same fields) and
    sent to the first one's outcome: "Saved.", not "the file changed since". Written
    once."""
    body = typed_changes(client)
    first = post(client, "/settings/save", body)
    second = post(client, "/settings/save", body)
    assert first.status == second.status == 303
    assert second.headers["Location"] == first.headers["Location"]
    shown = client.get(second.headers["Location"].split("#", 1)[0]).text
    assert "Saved." in text_of(shown) and "changed since" not in text_of(shown)
    assert len(config_edit.backups(path)) == 1


def test_a_repeat_is_found_when_the_first_reply_could_not_be_sent(
    client: UiClient, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A browser that goes on with the second click drops the first request: its reply
    cannot be written. The first Save is noted before its reply, so the second still
    finds it."""
    real = ui_server._Handler._redirect
    calls: list[str] = []

    def gone_once(self: ui_server._Handler, location: str) -> None:
        calls.append(location)
        if len(calls) == 1:
            raise BrokenPipeError("the browser went on")  # as a closed connection does
        real(self, location)

    monkeypatch.setattr(ui_server._Handler, "_redirect", gone_once)
    body = typed_changes(client)
    with contextlib.suppress(OSError, ValueError):
        post(client, "/settings/save", body)
    second = post(client, "/settings/save", body)
    assert second.headers["Location"] == calls[0]
    assert "Saved." in text_of(client.get(calls[0].split("#", 1)[0]).text)
    assert len(config_edit.backups(path)) == 1


def test_a_save_sent_twice_at_once_is_one_save(client: UiClient, path: Path) -> None:
    """Both at the same moment: one waits for the other (never "a run is in progress"
    from the lock the first holds), then is its repeat."""
    body = typed_changes(client)
    replies: list[UiResponse] = []

    def send() -> None:
        replies.append(post(client, "/settings/save", body))

    threads = [threading.Thread(target=send) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [r.status for r in replies] == [303, 303]
    assert replies[0].headers["Location"] == replies[1].headers["Location"]
    assert len(config_edit.backups(path)) == 1


@pytest.mark.parametrize("field", ["duplicates", "per_run", "csrf"])
def test_a_save_that_differs_in_any_field_is_not_a_repeat(
    client: UiClient, path: Path, field: str
) -> None:
    """Any field different (a value, even the token) is another Save: against the pin
    the first one changed, it is refused as stale, never answered as the first."""
    body = typed_changes(client)
    first = post(client, "/settings/save", body)
    other = {"duplicates": "move", "per_run": "3.00", "csrf": "x" * 43}[field]
    changed = [(k, other if k == field else v) for k, v in body]
    second = post(client, "/settings/save", changed)
    if field == "csrf":
        assert second.status == 403  # a token not the session's: refused before anything
        return
    assert second.headers["Location"] != first.headers["Location"]
    shown = text_of(client.get(second.headers["Location"].split("#", 1)[0]).text)
    assert "changed since this page was shown" in shown
    assert len(config_edit.backups(path)) == 1


def test_a_repeat_after_the_file_changed_is_not_answered_as_saved(
    client: UiClient, path: Path
) -> None:
    """The same Save again after the file changed since it was written (an edit by
    hand, Restore): not the first one's "Saved.", but stale like any old page."""
    body = typed_changes(client)
    first = post(client, "/settings/save", body)
    path.write_text(path.read_text(encoding="utf-8") + "# by hand\n", encoding="utf-8")
    second = post(client, "/settings/save", body)
    assert second.headers["Location"] != first.headers["Location"]
    shown = text_of(client.get(second.headers["Location"].split("#", 1)[0]).text)
    assert "changed since this page was shown" in shown


def test_every_section_at_once_is_not_a_false_collision(
    client: UiClient, path: Path, fake_launchd: Path
) -> None:
    """Every section changed in one Save, the language and a category among them: no
    two of its edits reach the same setting, so it is saved whole."""
    body = main_form(page(client))
    i = next(k.split(".")[1] for k, v in body if k.endswith(".category") and v == "Other")
    drop = set().union(*SECTION_FIELDS.values())
    body = [(k, v) for k, v in body if k not in drop and not k.startswith("new.")]
    body = [(k, v) for k, v in body if not k.startswith(f"cat.{i}.") or k.endswith("category")]
    body += [
        ("mode", "daily"), ("time", "07:15"), ("choice", "0"), ("vision", "1"),
        ("semantic", "1"), ("duplicates", "leave"), ("keep_names", "1"), ("per_run", "2"),
        ("per_day", "amount"),
        ("day_amount", "5"), ("notify", "1"), ("language", "pt-BR"),
        (f"cat.{i}.name", "Misc"), (f"cat.{i}.hint", "anything"),
        (f"cat.{i}.hint_field", "1"), (f"cat.{i}.layout", "none"),
        ("new.name", "Receipts2"), ("new.hint", "shop receipts"), ("new.layout", "none"),
    ]  # fmt: skip
    reply = post(client, "/settings/save", body)
    assert reply.status == 303
    data = on_disk(path)
    assert data["duplicates"] == "leave" and data["language"] == "pt-BR"
    assert data["naming"] == {"keep_original": True}
    categories = data["categories"]
    assert isinstance(categories, list)
    names = [c["name"] for c in categories]
    assert "Misc" in names and "Receipts2" in names
    assert data["schedule"] == {"time": "07:15", "mode": "daily"}
    assert loaded(fake_launchd)


def test_an_empty_new_category_is_no_change(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    text = change(client, "category-add", name="", hint="", layout="none")
    assert str(settings.NOTHING) in text_of(text)
    unchanged(path, before)


def test_the_old_routes_are_gone(client: UiClient, path: Path) -> None:
    """One way to save: the per-section schedule route is gone (404), and an old
    per-section form is not the page's form (400)."""
    before = path.read_bytes()
    body = section_form(page(client), "schedule", {"mode": "daily", "time": "09:00"})
    assert post(client, "/settings/schedule", body).status == 404
    assert post(client, "/settings/save", [*body, ("section", "schedule")]).status == 400
    unchanged(path, before)


@pytest.mark.parametrize(
    ("count", "letter", "hint_letter"),
    [(100, "a", "a"), (100, "é", "é"), (100, "請", "請"), (163, "請", "\U0001f4c4")],
)
def test_the_whole_form_fits_the_servers_limits(
    path: Path, downloads: Path, count: int, letter: str, hint_letter: str
) -> None:
    """One Save posts every field of the page: as many categories as the field cap lets
    the form hold (163), with the longest names in three-byte letters and the longest
    hints in four-byte characters (twelve bytes each once percent-encoded), still fit
    a request the server reads (body and field count). With 100 categories and
    Japanese hints it once did not (the scale study)."""
    from urllib.parse import urlencode

    hint = hint_letter * settings.MAX_HINT
    entries = "".join(
        f"  - name: {json.dumps(letter * (60 - len(str(i))) + str(i))}\n    hint: {hint}\n"
        for i in range(count)
    )
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        f"categories:\n{entries}",
        encoding="utf-8",
    )
    code, body = settings.settings_page(path, "token", None, gone=False)
    assert code == 200
    fields = main_form(body.decode("utf-8"))
    assert len(fields) <= ui_server.MAX_FORM_FIELDS
    assert len(urlencode(fields).encode()) <= ui_server.body_limit(ui_server.SAVE_ROUTE)


def test_a_save_with_100_categories_and_japanese_hints_is_saved(
    serve: list[Ui], path: Path, downloads: Path
) -> None:
    """113 KB once percent-encoded: more than any other form may send, a Save's own."""
    hint = "請求書と契約書の保管" * 12
    entries = "".join(f"  - name: C{i}\n    hint: {hint}{i}\n" for i in range(100))
    path.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        f"categories:\n{entries}",
        encoding="utf-8",
    )
    c = start(serve, load_config(path), path)
    body = main_form(page(c))
    body = [(k, "08:15" if k == "time" else v) for k, v in body]
    from urllib.parse import urlencode

    assert len(urlencode(body).encode()) > ui_server.MAX_BODY
    reply = post(c, "/settings/save", body)
    assert reply.status == 303, (reply.status, reply.text[:300])
    saved = load_config(path)
    assert len(saved.categories) == 100 and saved.categories[7].hint == f"{hint}7"


def test_a_body_over_the_limit_gets_a_page_that_says_what_to_do(client: UiClient) -> None:
    """Never a bare "Bad Request": a browser is told nothing changed and what to do."""
    cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())

    def head(route: str, length: int) -> bytes:
        # Refused before the body is read: the head alone gets the answer.
        return (
            f"POST {route} HTTP/1.1\r\nHost: {client.name}:{client.port}\r\n"
            f"Origin: {client.origin}\r\nSec-Fetch-Site: same-origin\r\nCookie: {cookie}\r\n"
            f"Accept: text/html\r\nContent-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {length}\r\n\r\n"
        ).encode()

    reply = client.raw(head("/settings/save", ui_server.SETTINGS_MAX_BODY + 1))
    assert reply.startswith(b"HTTP/1.0 413 ")
    text = reply.decode("utf-8")
    assert "Too much to send at once" in text
    assert "nothing was changed" in text and "shorten" in text
    # Any other form keeps the smaller limit.
    assert client.raw(head("/search", ui_server.MAX_BODY + 1)).startswith(b"HTTP/1.0 413 ")


def test_a_category_named_otherwise_than_shown_is_refused(client: UiClient, path: Path) -> None:
    """The form names each category again: a form that puts another name in front of a
    category's fields (a forged or confused one) changes nothing."""
    before = path.read_bytes()
    fields = [
        (k, "Somewhere" if k == "cat.0.category" else ("Renamed" if k == "cat.0.name" else v))
        for k, v in main_form(page(client))
    ]
    reply = post(client, "/settings/save", fields)
    text = client.get(reply.headers["Location"]).text
    assert "changed since this page was shown" in text
    unchanged(path, before)


def test_a_refused_save_keeps_no_token(path: Path) -> None:
    """What a refused Save keeps to show again is what was typed: never the session's
    token or the file's pin."""
    from tests.unit.test_i18n_settings import as_posted, page_text

    form = as_posted(
        section_form(page_text(path), "costs", {"per_run": "abc", "per_day": "default"})
    )
    form["csrf"] = ["the-token"]
    outcome, saved = settings.save(load_config(path), path, form)
    assert saved is None and outcome.errors
    kept = dict(outcome.form)
    assert "csrf" not in kept and "pin" not in kept and kept["per_run"] == "abc"


# --- the page's one script (settings.js): an enhancement, never a requirement ----------

SCRIPT = Path(settings.__file__).parent / "static" / "settings.js"


def test_the_page_works_with_no_script(client: UiClient, path: Path) -> None:
    """Nothing on the page waits for the script: the bar, its words, Save and Discard
    are in the HTML, visible; the script only adds state. (Every other test here posts
    the form as a page with no script would.)"""
    text = page(client)
    assert '<script src="/static/settings.js" defer></script>' in text
    bar = text.split('class="save-bar"', 1)[1].split("</div></div>", 1)[0]
    assert " hidden" not in bar and "disabled" not in bar
    assert ">Save changes</button>" in bar and ">Discard</button>" in bar
    assert 'class="primary"' in bar  # Save is the primary, with or without the script
    change(client, "reading", vision="1", ocr="1")
    assert on_disk(path)["vision"] == {"enabled": True}


def test_only_the_settings_page_loads_a_script_of_its_own(client: UiClient) -> None:
    for where in ("/review", "/search", "/activity", "/settings/restore"):
        assert "<script" not in client.get(where).text, where


def test_the_script_holds_no_words_and_no_sink() -> None:
    """What a page script may do (docs/architecture.md): read form values, toggle classes
    and attributes, set text with textContent, make plain elements. Its words come from
    the page."""
    code = re.sub(r"//[^\n]*", "", SCRIPT.read_text(encoding="utf-8"))
    for banned in (
        "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
        "Function(", "setTimeout(\"", "fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket",
        "EventSource", "localStorage", "sessionStorage", "indexedDB", "document.cookie",
        ".submit(", "requestSubmit", ".value =", ".checked =", "csrf", "pin", "import(",
    ):  # fmt: skip
        assert banned not in code, banned
    strings = re.findall(r'"([^"\n]*)"', code.replace('"use strict"', ""))
    words = [s for s in strings if re.search(r"[A-Za-z]{3,} [A-Za-z]{3,}", s)]
    assert words == [], words  # no sentence of its own: they come from data attributes


def test_the_scripts_words_are_in_the_pages_language(path: Path) -> None:
    from tests.unit.test_i18n_settings import page_text

    with i18n.using("pt-BR"):
        text = page_text(path)
    assert 'data-dirty-other="{count} alterações não salvas"' in text
    assert 'data-changed="(alterada)"' in text and 'aria-live="polite"' in text


# --- what never happens ----------------------------------------------------------------


def test_a_file_changed_since_the_page_is_never_overwritten(client: UiClient, path: Path) -> None:
    fields = section_form(page(client), "reading", {"vision": "1", "ocr": "1"})
    hand = path.read_text(encoding="utf-8") + "# edited by hand\n"
    path.write_text(hand, encoding="utf-8")
    reply = post(client, "/settings/save", fields)
    assert reply.status == 303
    text = client.get(reply.headers["Location"]).text
    assert "changed since this page was shown" in text and "Nothing was saved" in text
    assert path.read_text(encoding="utf-8") == hand
    assert config_edit.backups(path) == []
    assert config_edit.pin(hand.encode()) in text  # the page now has the new state


def test_two_tabs_the_second_is_refused(client: UiClient, path: Path) -> None:
    text = page(client)  # two tabs: the same page, each changing its own section
    first = section_form(text, "reading", {"vision": "1", "ocr": "1"})
    second = section_form(text, "duplicates", {"duplicates": "leave"})
    assert post(client, "/settings/save", first).status == 303
    reply = post(client, "/settings/save", second)
    assert "changed since" in client.get(reply.headers["Location"]).text
    data = on_disk(path)
    assert data["vision"] == {"enabled": True} and "duplicates" not in data
    assert len(config_edit.backups(path)) == 1


def test_a_run_in_progress_holds_every_change(client: UiClient, cfg: Config, path: Path) -> None:
    before = path.read_bytes()
    with instance_lock(cfg.database):
        text = change(client, "reading", vision="1", ocr="1")
        assert "A flib run, or another change, is going on now" in text
        text = change(client, "schedule", route="/settings/schedule", mode="daily", time="09:00")
        assert "going on now" in text
    unchanged(path, before)
    assert not scheduler.status().installed


def test_reload_back_and_forward_never_change_again(client: UiClient, path: Path) -> None:
    fields = section_form(page(client), "reading", {"vision": "1", "ocr": "1"})
    location = post(client, "/settings/save", fields).headers["Location"]
    after = path.read_bytes()
    for _ in range(3):
        assert client.get(location.split("#")[0]).status == 200
        assert client.get("/settings").status == 200
    assert path.read_bytes() == after and len(config_edit.backups(path)) == 1


def test_getting_every_page_changes_nothing(
    client: UiClient, path: Path, fake_launchd: Path
) -> None:
    folder = path.parent
    before = sorted((p.name, p.read_bytes()) for p in folder.iterdir())
    for where in ("/settings", "/settings/restore", "/settings?n=AAAAAAAAAAAAAAAA"):
        assert client.get(where).status == 200
    assert sorted((p.name, p.read_bytes()) for p in folder.iterdir()) == before
    assert loaded(fake_launchd) == {}


def test_a_forged_post_changes_nothing(client: UiClient, path: Path) -> None:
    before = path.read_bytes()
    good = dict(section_form(page(client), "reading", {"vision": "1"}))
    routes = (
        "/settings/save",
        "/settings/category-remove",
        "/settings/input-add",
        "/settings/input-remove",
        "/settings/restore",
        "/settings/open",
    )
    for route in routes:
        assert post(client, route, good, Origin="http://evil.example").status == 403
        assert post(client, route, good, **{"Sec-Fetch-Site": "same-site"}).status == 403
        assert post(client, route, good | {"csrf": "x"}).status == 403
        assert post(UiClient(client.port, client.name), route, good).status == 403
    unchanged(path, before)
    for route in routes:
        assert route in ui_server.POST_ROUTES
    assert "/settings/schedule" not in ui_server.POST_ROUTES  # no second way to save


@pytest.mark.parametrize(
    "extra",
    [
        [("section", "reading")],  # the old per-section form: not the page's any more
        [("nope", "1")],
        [("pin", "short")],
        [("vision", "yes")],
        [("vision", "1"), ("vision", "1")],
        [("duplicates", "delete")],
        [("language", "xx")],
        [("per_day", "sometimes")],
        [("mode", "hourly")],
        # the reminder fields of an earlier page: none is this page's now
        [("kinds", "bill"), ("kinds", "bill")],
        [("kinds", "nonsense")],
        [("remind", "1")],
        [("days", "3")],
        [("cat.99.name", "x")],
        [("cat.0.colour", "red")],
        [("cat.x.name", "x")],
        [("choice", "99")],
    ],
)
def test_a_form_the_page_never_sends_is_400(
    client: UiClient, path: Path, extra: list[tuple[str, str]]
) -> None:
    """The page's one form with a field it never sends, or one it sends once sent twice,
    or a value outside its fixed choices: 400, nothing written."""
    before = path.read_bytes()
    names = {k for k, _ in extra}
    body = [(k, v) for k, v in main_form(page(client)) if k not in names]
    if not any(k == "csrf" for k, _ in body):
        body.append(("csrf", form_values(client)[0]))
    assert post(client, "/settings/save", body + extra).status == 400
    unchanged(path, before)


def test_a_linked_file_is_never_replaced(
    serve: list[Ui], cfg: Config, path: Path, tmp_path: Path
) -> None:
    link = tmp_path / "linked.yaml"
    link.symlink_to(path)
    c = start(serve, cfg, link)
    before = path.read_bytes()
    text = change(c, "reading", vision="1", ocr="1")
    assert "symbolic link" in text and "Not saved" in text
    assert link.is_symlink() and path.read_bytes() == before


def test_an_unknown_key_is_named_and_nothing_can_be_changed(
    serve: list[Ui], cfg: Config, fake_home: Path, downloads: Path
) -> None:
    target = fake_home / "c.yaml"
    target.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        "visoin: {enabled: true}\n",
        encoding="utf-8",
    )
    c = start(serve, cfg, target)
    text = page(c)
    assert "cannot be used" in text and "visoin" in text and "settings-form" not in text


def test_aliases_are_refused_not_half_done(
    serve: list[Ui], fake_home: Path, downloads: Path
) -> None:
    target = fake_home / "c.yaml"
    target.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        "vision: &v {enabled: false}\nocr: {enabled: true}\nsearch: {semantic: *v}\n",
        encoding="utf-8",
    )
    c = start(serve, load_config(target), target)
    before = target.read_bytes()
    text = change(c, "reading", vision="1", ocr="1")
    assert "aliases" in text and "Change it in the configuration file instead" in text
    assert target.read_bytes() == before


def test_another_database_is_refused(
    serve: list[Ui], cfg: Config, path: Path, fake_home: Path
) -> None:
    c = start(serve, cfg, path)
    path.write_text(
        path.read_text(encoding="utf-8") + f"database: {json.dumps(str(fake_home / 'other.db'))}\n",
        "utf-8",
    )
    before = path.read_bytes()
    assert "another database" in change(c, "reading", vision="1", ocr="1")
    assert path.read_bytes() == before


# --- secrets ---------------------------------------------------------------------------


def test_the_api_key_never_reaches_any_byte(
    serve: list[Ui], fake_home: Path, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keychain.write(SECRET, keychain.ACCOUNT)
    keychain.write(SECRET + "-compat", keychain.OPENAI_COMPAT_ACCOUNT)
    keychain.write(SECRET + "-embed", keychain.EMBEDDINGS_ACCOUNT)
    monkeypatch.setenv("FLIB_EMBEDDINGS_API_KEY", SECRET + "-env")
    env_file = fake_home / ".env"
    env_file.write_text(f"ANTHROPIC_API_KEY={SECRET}-file\n", encoding="utf-8")
    env_file.chmod(0o600)
    target = fake_home / "c.yaml"
    target.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\n"
        f"provider:\n  name: anthropic\n  model: m\n  env_file: {json.dumps(str(env_file))}\n"
        "  base_url: https://api.example.com/v1/path-SECRET\n"
        "search:\n  semantic:\n    base_url: https://embed.example.com/v1/embed-SECRET\n",
        encoding="utf-8",
    )
    c = start(serve, load_config(target), target)
    replies = [c.get("/settings"), c.get("/settings/restore")]
    for section, fields in (
        ("reading", {"vision": "1", "ocr": "1", "semantic": "1"}),
        ("costs", {"per_run": "zz", "per_day": "default"}),
    ):
        reply = post(c, "/settings/save", section_form(page(c), section, fields))
        replies += [reply, c.get(reply.headers["Location"].split("#")[0])]
    csrf, _ = form_values(c)
    replies += [
        c.get("/settings/restore"),
        c.get("/settings?x=1"),
        post(c, "/settings/save", {"csrf": csrf}),
    ]
    schedule = section_form(page(c), "schedule", {"mode": "daily", "time": "09:00"})
    replies += [post(c, "/settings/save", schedule)]
    replies += [c.get("/settings"), c.get("/status"), c.get("/api/v1/status")]
    for reply in replies:
        raw = bytes(reply.body) + str(reply.headers).encode()
        assert SECRET.encode() not in raw
        assert b"path-SECRET" not in raw and b"embed-SECRET" not in raw
    text = c.get("/settings").text
    assert "Anthropic API key: set (in the Keychain)" in text
    assert "embed.example.com" in text


def test_a_key_is_said_set_or_not_and_never_shown(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from file_librarian.config import parse_config

    provider = parse_config(
        {"inputs": [str(downloads)], "provider": {"name": "anthropic", "model": "m"}}
    ).provider
    assert settings.key_state(provider) == (
        "Anthropic API key: not set. `flib key set` in Terminal saves it in the Keychain."
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    assert settings.key_state(provider) == "Anthropic API key: set (in the environment)."
    fake = parse_config({"inputs": [str(downloads)], "provider": {"name": "fake", "model": "m"}})
    assert settings.key_state(fake.provider) is None


def test_addresses_show_their_host_only() -> None:
    assert (
        settings.host_of("https://user@api.example.com:8443/v1/abc?k=SECRET")
        == "api.example.com:8443"
    )
    assert settings.host_of("http://[::1") == "an address in the file"
    assert settings.describe("provider.base_url", "https://h.example/x-SECRET") == "h.example"


# --- restore ---------------------------------------------------------------------------


def test_restore_the_previous_settings(client: UiClient, path: Path) -> None:
    original = path.read_bytes()
    change(client, "reading", vision="1", ocr="1")
    changed = path.read_bytes()
    confirm = client.get("/settings/restore")
    assert confirm.status == 200
    assert_safe(confirm.text)
    assert "Images to the model (vision)" in confirm.text and "on → off" in confirm.text
    assert path.read_bytes() == changed  # the confirmation changes nothing
    found = dict(re.findall(r'name="(pin|backup)" value="([0-9a-f]+)"', confirm.text))
    csrf = re.search(r'name="csrf" value="([^"]+)"', confirm.text)
    assert csrf is not None
    reply = post(client, "/settings/restore", {"csrf": csrf.group(1)} | found)
    assert reply.status == 303
    text = client.get(reply.headers["Location"]).text
    assert "The previous settings are back" in text
    assert path.read_bytes() == original
    assert config_edit.backups(path)[0].read_bytes() == changed  # undoable the same way
    # The same confirmation posted again: the file changed since, refused.
    reply = post(client, "/settings/restore", {"csrf": csrf.group(1)} | found)
    assert "changed since" in client.get(reply.headers["Location"]).text
    assert path.read_bytes() == original


def test_restore_is_drawn_over_the_settings_page(client: UiClient) -> None:
    """The confirmation over Settings: that page inert underneath, its forms without a
    token, so its Save could only be refused; the card a modal dialog."""
    change(client, "reading", vision="1", ocr="1")
    confirm = client.get("/settings/restore").text
    behind = behind_of(confirm)
    assert behind.startswith('<div class="behind" inert aria-hidden="true">')
    assert "<h1>Settings</h1>" in behind and "Save changes" in behind
    assert set(re.findall(r'name="csrf" value="([^"]*)"', behind)) == {""}
    card = dialog_of(confirm)
    assert 'role="dialog" aria-modal="true"' in card and "autofocus" in card
    assert '<a href="/settings" class="button">Cancel</a>' in card
    assert "settings.js" not in confirm  # the page's script is not loaded under a dialog


def test_restore_refuses_a_backup_that_changed_or_is_invalid(client: UiClient, path: Path) -> None:
    assert "no backup to restore" in client.get("/settings/restore").text
    change(client, "reading", vision="1", ocr="1")
    confirm = client.get("/settings/restore").text
    found = dict(re.findall(r'name="(pin|backup)" value="([0-9a-f]+)"', confirm))
    csrf = re.search(r'name="csrf" value="([^"]+)"', confirm)
    assert csrf is not None
    (backup,) = config_edit.backups(path)
    backup.write_text("a: [1\n", encoding="utf-8")
    assert "latest backup cannot be used" in client.get("/settings/restore").text
    current = path.read_bytes()
    reply = post(client, "/settings/restore", {"csrf": csrf.group(1)} | found)
    assert "backup changed since" in client.get(reply.headers["Location"]).text
    assert path.read_bytes() == current
    for bad in ({"backup": "x"}, {"pin": "y"}):
        assert (
            post(client, "/settings/restore", {"csrf": csrf.group(1)} | found | bad).status == 400
        )


# --- open in an editor -----------------------------------------------------------------


def test_open_in_a_text_editor_opens_the_servers_own_path(
    client: UiClient, path: Path, fake_browser: Path
) -> None:
    csrf, _ = form_values(client)
    reply = post(client, "/settings/open", {"csrf": csrf, "path": "/etc/passwd"})
    assert reply.status == 303 and reply.headers["Location"].endswith("#o-file")
    text = client.get(reply.headers["Location"].split("#")[0]).text
    assert "Opened in your text editor" in text
    assert text.index("Opened in your text editor") > text.index('id="s-file"')
    calls = opened(fake_browser)
    assert calls[-1][-4:] == ["-t", "--", str(path)] or calls[-1][-3:] == ["-t", "--", str(path)]


def test_when_the_editor_cannot_open_it_the_page_says_so(
    client: UiClient, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_OPEN_FAIL", "1")
    csrf, _ = form_values(client)

    def opened_page() -> str:
        reply = post(client, "/settings/open", {"csrf": csrf})
        assert reply.status == 303
        return client.get(reply.headers["Location"].split("#")[0]).text

    assert "macOS could not open it" in opened_page()
    path.unlink()
    path.mkdir()
    assert "not a plain file" in opened_page()
    path.rmdir()
    assert "no configuration file there" in opened_page()


def test_the_last_category_is_never_removed(
    serve: list[Ui], fake_home: Path, downloads: Path
) -> None:
    target = fake_home / "c.yaml"
    target.write_text(
        f"inputs: [{json.dumps(str(downloads))}]\nprovider: {{name: fake, model: x}}\n"
        "categories:\n  - name: Only\n",
        encoding="utf-8",
    )
    c = start(serve, load_config(target), target)
    assert "at least one category" in change(c, "category-remove", category="Only")
    assert config_edit.backups(target) == []


def test_restore_refuses_a_backup_naming_another_database(
    client: UiClient, path: Path, fake_home: Path
) -> None:
    change(client, "reading", vision="1", ocr="1")
    (backup,) = config_edit.backups(path)
    other = f"database: {json.dumps(str(fake_home / 'other.db'))}\n"
    backup.write_text(backup.read_text(encoding="utf-8") + other, encoding="utf-8")
    confirm = client.get("/settings/restore").text
    found = dict(re.findall(r'name="(pin|backup)" value="([0-9a-f]+)"', confirm))
    csrf, _ = form_values(client)
    current = path.read_bytes()
    reply = post(client, "/settings/restore", {"csrf": csrf} | found)
    assert "another database" in client.get(reply.headers["Location"]).text
    assert path.read_bytes() == current


def test_settings_confirmations_are_cards_with_the_main_button_last(
    client: UiClient, path: Path
) -> None:
    """Restore: the centred card every confirmation uses, Cancel first and the main
    button on the right, as on every confirmation and result page."""
    save_with(client, {"duplicates": {"duplicates": "leave"}})  # a backup to restore
    text = client.get("/settings/restore").text
    card = text[text.index('<section class="confirm-card">') :].split("</section>", 1)[0]
    assert card.index(">Cancel</a>") < card.index('class="primary"')


def test_each_section_says_its_commands_once_folded_at_its_end(client: UiClient) -> None:
    """No "In Terminal" lines through the sections: one folded "From Terminal" list at
    the end of a section, each command beside what it does."""
    text = page(client)
    assert 'class="terminal"' not in text.split('id="settings"', 1)[1]
    for section in re.findall(r'<section class="settings".*?</section>', text, re.S):
        assert section.count('class="fold terminals"') <= 1
        if "terminals" in section:
            assert section.rindex("</details>") > section.rindex("</div>") - 400
    provider = text[text.index('id="s-provider"') :].split("</section>", 1)[0]
    rows = re.findall(r"<dt><code>([^<]+)</code></dt><dd>([^<]+)</dd>", provider)
    assert [c for c, _ in rows] == ["flib key set", "flib reprocess"]
    assert rows[0][1].startswith("Saves a key")


def test_the_save_bar_is_one_primary_save_and_a_quiet_discard(client: UiClient) -> None:
    """Save is always the solid primary, Discard quiet; with nothing changed the bar
    says nothing (how Save works is said once, in the page's lead)."""
    text = page(client)
    bar = save_bar(text)
    assert '<button type="submit" class="primary">Save changes</button>' in bar
    assert '<button type="reset" class="small quiet">Discard</button>' in bar
    assert bar_words(text) == ""
    assert "“Save changes” saves every change together, or none." in text
    assert "Used only when flib runs every day." in text  # the time says when it counts
    script = (Path(settings.__file__).parent / "static" / "settings.js").read_text("utf-8")
    assert "IntersectionObserver" in script and '"aria-current", "location"' in script


def test_the_save_bar_announces_in_a_region_that_is_never_hidden(client: UiClient) -> None:
    """The bar hides while nothing changed (with the script); what it says is also in a
    live region outside it, so a screen reader hears "1 unsaved change" when it appears."""
    text = client.get("/settings").text
    assert '<p class="sr-only" id="save-said" aria-live="polite"></p>' in text
    state = re.search(r'<p class="meta" id="save-state"[^>]*>', text)
    assert state is not None and "aria-live" not in state.group(0)
    assert 'data-dirty-one="1 unsaved change"' in text
    assert 'data-dirty-other="{count} unsaved changes"' in text
    # when every change is in one section, the script names it
    assert 'data-dirty-one-in="1 unsaved change in {section}"' in text
    assert 'data-dirty-other-in="{count} unsaved changes in {section}"' in text
    # outside the bar (hidden while clean), right after it
    assert re.search(r'</div></div><p class="sr-only" id="save-said"', text)
    with i18n.using("pt-BR"):
        words = i18n.t("settings.unsaved_many", count="{count}")
        assert words.text() == "{count} alterações não salvas"


def test_a_refused_save_keeps_its_bar_unless_the_files_values_were_read() -> None:
    """settings.js: a bar served dirty is hidden only when the file's values parsed; a
    page shown again from the history is compared again."""
    script = (Path(settings.__file__).parent / "static" / "settings.js").read_text("utf-8")
    assert 'const trusted = !bar.classList.contains("is-dirty") || file !== null;' in script
    assert "if (!dirty && !trusted) {" in script
    show = script[script.index('addEventListener("pageshow"') :].split("});", 1)[0]
    assert "update();" in show
