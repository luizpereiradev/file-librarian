"""Whether a configuration keeps everything on this Mac, and if not, what leaves it (#92).

``flib check-config`` and ``flib doctor`` print the answer as "fully local:
yes" or "fully local: no", followed by one line per thing that leaves.

What can leave, by setting:

- ``provider``: the classification request (file name, metadata and the
  text excerpt; with ``vision.enabled``, images and scanned pages too) goes to
  Anthropic for ``anthropic`` and ``claude-code``, and to ``provider.base_url``
  for ``openai-compat`` and ``ollama`` unless that is a loopback address
  and the model is not an Ollama cloud model (``*:cloud``, ``*-cloud``): Ollama
  on this Mac forwards those to ollama.com.
- ``search.semantic``: the index's text (names, categories, tags,
  descriptions) and every semantic query go to ``search.semantic.base_url``,
  unless it is a loopback address (and the model is not a cloud model).

Never anything else: text recognition (``ocr``) runs on macOS's own engine,
the index and logs stay in flib's folder, and the MCP server talks only to the
app that started it.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from file_librarian.config import OLLAMA_CLOUD_HOST, Config, is_cloud_model, is_loopback_url
from file_librarian.i18n import english, t


@dataclass(frozen=True, slots=True)
class Leaves:
    what: str
    """What leaves the Mac, as a phrase."""
    where: str
    """Where it goes: a company, or a server's host name."""


def host(url: str) -> str:
    return urlsplit(url).hostname or url


def what_leaves(config: Config) -> list[Leaves]:
    """Everything this configuration sends off this Mac; empty when nothing does."""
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
        if where is not None:
            found.append(Leaves(classify, where))
    semantic = config.search.semantic
    if semantic.enabled:
        where = remote_host(semantic.base_url, semantic.model)
        if where is not None:
            found.append(Leaves(t("term.local.index"), where))
    return found


def remote_host(url: str, model: str) -> str | None:
    """Where a request to ``url`` for ``model`` really goes, when not this Mac: the
    server's host, or ollama.com for an Ollama cloud model served through this Mac."""
    if not is_loopback_url(url):
        return host(url)
    if is_cloud_model(model):
        return t("term.local.ollama_cloud", host=OLLAMA_CLOUD_HOST)
    return None


def summary_lines(config: Config, *, hosts: bool = True) -> list[str]:
    """``fully local: yes|no`` and one line per thing that leaves; ``hosts=False``
    writes "a remote server" instead of a host name (for ``flib doctor``)."""
    leaving = what_leaves(config)
    if not leaving:
        return [t("term.local.yes")]
    lines: list[str] = [t("term.local.no")]
    for item in leaving:
        where = item.where
        if not hosts and "Anthropic" not in english(where):
            where = t("term.local.remote")
        lines.append(t("term.local.leaves", what=item.what, where=where))
    return lines
