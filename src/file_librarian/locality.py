"""Whether a configuration keeps everything on this Mac, and if not, what leaves it (#92).

``flib check-config`` and ``flib doctor`` print the answer as "fully local:
yes" or "fully local: no", followed by one line per thing that leaves.

What can leave, by setting:

- ``provider``: the classification request (file name, metadata and the
  text excerpt; with ``vision.enabled``, images and scanned pages too) goes to
  Anthropic for ``anthropic`` and ``claude-code``, and to ``provider.base_url``
  for ``openai-compat`` and ``ollama`` unless that is a loopback address
  and the model is not an Ollama cloud model (``*:cloud``, ``*-cloud``): Ollama
  on this Mac forwards those to ollama.com. A cloud model under another name (a
  copy made with ``FROM …-cloud``) is known only by asking Ollama
  (``forwarded_host``); the commands that may contact it (``flib check-config``,
  ``flib doctor``, ``flib simulate``, the Settings page) pass its answer in.
- ``search.semantic``: the index's text (names, categories, tags,
  descriptions) and every semantic query go to ``search.semantic.base_url``,
  unless it is a loopback address (and the model is not a cloud model).

Never anything else: text recognition (``ocr``) runs on macOS's own engine,
the index and logs stay in flib's folder, and the MCP server talks only to the
app that started it.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from file_librarian.config import (
    OLLAMA_BASE_URL,
    OLLAMA_CLOUD_HOST,
    Config,
    is_cloud_model,
    is_loopback_url,
)
from file_librarian.i18n import Msg, english, t


@dataclass(frozen=True, slots=True)
class Leaves:
    what: str
    """What leaves the Mac, as a phrase."""
    where: str
    """Where it goes: a company, or a server's host name."""


def host(url: str) -> str:
    return urlsplit(url).hostname or url


_ASKED: dict[tuple[str, str], tuple[float, str | None]] = {}
"""What Ollama answered, by (base_url, model), with when: ``forwarded_host``'s cache."""
SETTINGS_MAX_AGE = 60.0
"""How long the Settings page reuses Ollama's answer: it renders often."""


def forwarded_host(config: Config, *, max_age: float = 0.0) -> str | None:
    """Where Ollama on this Mac really runs ``provider.model`` when its name does not
    say (a renamed copy of a cloud model): the host from ``POST /api/show``, or
    ``None`` (another provider, a name that already says cloud, a model that runs
    here, or an Ollama that does not answer). Sends the model's name only, and only to
    the loopback ``base_url``. ``max_age``: reuse an answer this many seconds old (the
    Settings page, ``SETTINGS_MAX_AGE``); 0 asks again."""
    p = config.provider
    url = p.base_url or OLLAMA_BASE_URL
    if p.name != "ollama" or not is_loopback_url(url) or is_cloud_model(p.model):
        return None
    key = (url, p.model)
    kept = _ASKED.get(key)
    now = time.monotonic()
    if max_age > 0 and kept is not None and now - kept[0] < max_age:
        return kept[1]
    from file_librarian.providers import ollama  # the HTTP client, only when needed

    found = ollama.remote_host(p)
    where: str | None = None
    if found is not None:
        name = urlsplit(found if "://" in found else f"//{found}").hostname or found
        where = None if is_loopback_url(f"http://{name}") else name
    _ASKED[key] = (now, where)
    return where


def what_leaves(config: Config, *, forwarded: str | None = None) -> list[Leaves]:
    """Everything this configuration sends off this Mac; empty when nothing does.

    ``forwarded``: what ``forwarded_host`` found, for a caller that asked Ollama."""
    found: list[Leaves] = []
    provider = config.provider
    content = t("term.local.content")
    compat = provider.name in ("openai-compat", "ollama")
    if config.vision.enabled and provider.name == "anthropic":
        content = t("term.local.content_pages")
    elif config.vision.enabled and compat and provider.vision:
        content = t("term.local.content_images")
    classify = t("term.local.to_classify", content=content)
    if provider.name in ("anthropic", "claude-code"):
        via = t("term.local.api" if provider.name == "anthropic" else "term.local.claude_code")
        found.append(Leaves(classify, via))
    elif compat:
        where = remote_host(provider.base_url or "", provider.model)
        if where is None and forwarded is not None:
            where = t("term.local.ollama_cloud", host=forwarded)
        if where is not None:
            found.append(Leaves(classify, where))
    semantic = config.search.semantic
    if semantic.enabled:
        where = remote_host(semantic.base_url, semantic.model)
        if where is not None:
            found.append(Leaves(t("term.local.index"), where))
    return found


def destination(config: Config, forwarded: str | None = None) -> Msg:
    """Where a classification request goes, as ``flib simulate`` and the interface's
    Organize now say it: the company or the host. ``forwarded``: what
    ``forwarded_host`` found (a renamed cloud model)."""
    name = config.provider.name
    if name == "anthropic":
        url = os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
        return t("term.simulate.where.anthropic", host=host(url))
    if name == "claude-code":
        return t("term.simulate.where.claude_code")
    where = host(config.provider.base_url or "")
    if is_cloud_model(config.provider.model):
        where = OLLAMA_CLOUD_HOST  # the daemon on this Mac sends it on
    elif forwarded is not None:
        where = forwarded
    if name == "ollama":
        return t("term.simulate.where.ollama", host=where)
    return t("term.simulate.where.server", host=where)


def remote_host(url: str, model: str) -> str | None:
    """Where a request to ``url`` for ``model`` really goes, when not this Mac: the
    server's host, or ollama.com for an Ollama cloud model served through this Mac."""
    if not is_loopback_url(url):
        return host(url)
    if is_cloud_model(model):
        return t("term.local.ollama_cloud", host=OLLAMA_CLOUD_HOST)
    return None


def summary_lines(config: Config, *, hosts: bool = True, forwarded: str | None = None) -> list[str]:
    """``fully local: yes|no`` and one line per thing that leaves; ``hosts=False``
    writes "a remote server" instead of a host name (for ``flib doctor``);
    ``forwarded`` as for ``what_leaves``."""
    leaving = what_leaves(config, forwarded=forwarded)
    if not leaving:
        return [t("term.local.yes")]
    lines: list[str] = [t("term.local.no")]
    for item in leaving:
        where = item.where
        if not hosts and "Anthropic" not in english(where):
            where = t("term.local.remote")
        lines.append(t("term.local.leaves", what=item.what, where=where))
    return lines
