<div align="center">

<img src="src/file_librarian/assets/icon-1024.png" alt="file-librarian icon: an orange cat shelved between book spines" width="112">

# file-librarian

**Your Mac's Downloads folder, organized by itself.**<br>
An AI reads each new file and picks its folder and name. Plain code moves it.
Everything can be undone.

[![CI](https://github.com/luizpereiradev/file-librarian/actions/workflows/ci.yml/badge.svg)](https://github.com/luizpereiradev/file-librarian/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/luizpereiradev/file-librarian?include_prereleases&label=release)](https://github.com/luizpereiradev/file-librarian/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
![macOS, Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-black)

[Documentation](https://luizpereiradev.github.io/file-librarian/) · [Em português](https://luizpereiradev.github.io/file-librarian/pt-BR/) · [Privacy](https://luizpereiradev.github.io/file-librarian/privacy/) · [Use it from Claude](https://luizpereiradev.github.io/file-librarian/mcp/)

<img src="docs/assets/demo/run.gif" alt="flib run files six downloads: a CSV to Other, a scanned receipt to Finance, notes to Study, a contract to Contracts, a photo to Images and a disk image to Installers; then the organized folder as a tree" width="820">

</div>

| In Downloads | | After `flib run` |
| --- | :-: | --- |
| `untitled.docx` | → | `Contracts/2026-11-29_northbeam-statement-of-work.docx` |
| `IMG_3318.jpg` | → | `Images/IMG_3318.jpg` |
| `setup-latest.dmg` | → | `Installers/setup-latest.dmg` |
| `container-networking-notes.pdf` | → | `Study/2026-11-29_container-networking-notes.pdf` |

## Install

```sh
brew install luizpereiradev/tap/flib
flib init        # a few questions, a trial on copies of your files, the daily run
flib simulate    # shows what it would do, without moving anything
                 # (it classifies for real: excerpts go to your provider)
```

**No API key needed to start.** Choose `by-type` when `flib init` asks: files are
sorted by type (images, documents, installers...) and keep their names, with no
AI, no account and nothing leaving your Mac. Turn an AI on
[later](https://luizpereiradev.github.io/file-librarian/providers/#moving-up-to-an-ai)
for better names and categories, or choose `demo` to only look around.

<details>
<summary>Update, or install from source</summary>

To update: `brew upgrade flib`, then `flib schedule --refresh`. From source,
with [uv](https://docs.astral.sh/uv/) 0.13+:

```sh
git clone https://github.com/luizpereiradev/file-librarian.git && cd file-librarian
./scripts/install.sh
```

</details>

| | |
| --- | --- |
| 🖥️ **Runs on** | Apple silicon Macs, on the current major release of macOS |
| 🔒 **Fully local** | with Ollama and a model on this Mac; otherwise an excerpt of each new file goes to the provider you choose ([what leaves your Mac](#what-leaves-your-mac)) |
| 💸 **Costs** | about US$0.07 for 150 sample downloads on the default hosted model ([measured](https://luizpereiradev.github.io/file-librarian/quality/#baselines), text only); each run is capped at US$1 by default |
| 🚧 **Status** | pre-release, built by one person so far: Homebrew installs the latest release candidate of v0.1.0. Feedback is welcome in [issues](https://github.com/luizpereiradev/file-librarian/issues); report a security issue privately, as [SECURITY.md](SECURITY.md) describes |

## What it does

<table>
<tr>
<td width="50%" align="center" valign="middle"><img src="docs/assets/demo/auto.gif" alt="The Settings page of flib ui, choosing to run as files arrive; then the cat in the macOS menu bar with its menu open: 5 files to review, Open flib, Review, Organize now" width="420"></td>
<td width="50%" valign="middle">

### 🐈 It runs by itself

Every day, or the moment a file arrives. A cat in the menu bar raises a paw when something needs you. No rules to write: the categories are yours, and `flib init` can take them from the folders you already have.

</td>
</tr>

<tr>
<td width="50%" valign="middle">

### 🤔 When it isn't sure, it asks

A file the AI is unsure about waits in review instead of being filed wrong. `flib ui` opens a local page where one click accepts a whole group, or you pick another category.

</td>
<td width="50%" align="center" valign="middle"><img src="docs/assets/demo/review.gif" alt="The Review page of flib ui: four photos the AI was not sure about, grouped under one suggestion; one click moves all four to Work" width="420"></td>
</tr>

<tr>
<td width="50%" align="center" valign="middle"><img src="docs/assets/demo/undo.gif" alt="A confirmation in flib ui: undo moving four files to Work; they go back to review, and nothing is overwritten" width="420"></td>
<td width="50%" valign="middle">

### ↩️ Undo anything

One file or a whole run, from the terminal or the page. Every move is written to a journal first; nothing is ever deleted or overwritten.

</td>
</tr>

<tr>
<td width="50%" valign="middle">

### 🔎 Find it by what it is

`flib search` looks in the description the AI wrote, not just the name, so `untitled.docx` turns up when you search for what it was about. Optional: search by meaning, and search inside the files' text.

</td>
<td width="50%" align="center" valign="middle"><img src="docs/assets/demo/search.gif" alt="A terminal: flib search api finds a project folder and a contract that was downloaded as untitled.docx, each with the description the AI wrote" width="420"></td>
</tr>

<tr>
<td width="50%" align="center" valign="middle"><img src="docs/assets/demo/claude.gif" alt="Claude, with flib connected over MCP, is asked where a scope of work is; it calls flib's search and answers with the file's path and description" width="420"></td>
<td width="50%" valign="middle">

### 💬 Ask Claude where a file is

`flib mcp` lets Claude (or any MCP client) search your library. It gets paths and descriptions, never file content, and it is read-only by default. For Claude Desktop there is an extension file, `flib.mcpb` ([how to connect it](https://luizpereiradev.github.io/file-librarian/mcp/)).

</td>
</tr>

<tr>
<td width="50%" valign="middle">

### 🗂️ It grows with you

When a file fits none of your categories, flib suggests a new one and offers to add it. Prefer your own file names? `naming.keep_original` sorts without renaming.

</td>
<td width="50%" align="center" valign="middle"><img src="docs/assets/demo/category.gif" alt="The Review page offers to add Recipes as a category and move the one file there" width="420"></td>
</tr>

<tr>
<td width="50%" align="center" valign="middle"><img src="docs/assets/demo/private.png" alt="A terminal: flib status reports 5 files in review, 1 file left in place as sensitive, duplicates set aside, and the month's cost" width="420"></td>
<td width="50%" valign="middle">

### 🔐 Careful with what it sends

Files with credential names or secrets are left where they are and never sent. Before anything goes to a provider that is not on this Mac, flib says what goes where and asks. With Ollama, nothing leaves at all.

</td>
</tr>

</table>

## How it works

The AI only decides; deterministic code moves files.

```mermaid
flowchart LR
    A["New file in Downloads"] --> B{"Credential name<br>or a secret inside?"}
    B -- yes --> S["Left in place,<br>never sent"]
    B -- no --> C["AI returns data only:<br>category, name,<br>description, confidence"]
    C --> D{"In your list<br>and confident?"}
    D -- yes --> E["Code moves it<br>(never overwrites)"]
    D -- no --> F["Waits in review<br>for you"]
    E --> G[("Local index<br>and undo journal")]
    F --> G
    G --> H["flib search · flib undo<br>flib ui · Claude over MCP"]
```

## What leaves your Mac

| | |
| --- | --- |
| 📤 **To the AI provider you choose** | each new file's name, metadata and at most 4,000 characters of its text; with Ollama and a model on this Mac, nothing (an Ollama cloud model or a `base_url` elsewhere sends it on) |
| 🚫 **Never** | files with credential names or secrets (left in place; the scan covers [what flib reads of a file](docs/privacy.md#what-the-secret-scan-covers), and a file it cannot read goes to review), your index, logs and undo history |
| ⚙️ **Only if you turn them on** | semantic search and the MCP server |

[Privacy and safety](https://luizpereiradev.github.io/file-librarian/privacy/) has every detail.

## Read more

| | |
| --- | --- |
| [Getting started](https://luizpereiradev.github.io/file-librarian/getting-started/) | requirements, install, `flib init`, the daily run, the menu bar cat |
| [Daily use](https://luizpereiradev.github.io/file-librarian/daily-use/) | review, search, undo, watch mode, `flib ui` |
| [Privacy and safety](https://luizpereiradev.github.io/file-librarian/privacy/) | what is sent where, sensitive files, fully local with Ollama, how undo protects files |
| [Use it from Claude](https://luizpereiradev.github.io/file-librarian/mcp/) | the MCP server and how to add it to Claude Code or Claude Desktop |
| [Providers](https://luizpereiradev.github.io/file-librarian/providers/) | Anthropic, Claude Code, Ollama, any OpenAI-compatible API; costs and caps |
| [Configuration](https://luizpereiradev.github.io/file-librarian/configuration/) and [CLI](https://luizpereiradev.github.io/file-librarian/cli/) | every option and every command |
| [Troubleshooting](https://luizpereiradev.github.io/file-librarian/troubleshooting/) | `flib doctor`, permissions, locked-Mac runs |

## Contributing

Start with [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/architecture.md](docs/architecture.md). `uv run pytest` runs the whole
suite offline. Changes are in the [CHANGELOG](CHANGELOG.md).

## License

[MIT](LICENSE). The icon artwork (`src/file_librarian/assets/icon-1024.png`)
was AI-generated for this project.
