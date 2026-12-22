---
title: flib, an organized Downloads folder for your Mac
hide:
  - navigation
---

# flib

**flib organizes what lands in your Mac's Downloads folder, whatever kind of
file: an AI reads each new file and picks its category and name, deterministic
code moves it, and a local SQLite index finds it again.**

![flib run files six downloads: a CSV to Other, a scanned receipt to Finance, notes to Study, a contract to Contracts, a photo to Images and a disk image to Installers; then the organized folder as a tree](assets/demo/run.gif){ .flib-hero }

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
flib simulate    # what it would do, without moving anything (excerpts go to your provider)
```

[Getting started](getting-started.md) walks through it, and through the
install [from source](getting-started.md#from-source). **No API key needed to
start:** choose [`by-type`](providers.md#no-ai-by-type) in `flib init`, and
files are sorted by type with no AI, and nothing sent.

| | |
| --- | --- |
| 🖥️ **Runs on** | Apple silicon Macs, on the current major release of macOS ([requirements](getting-started.md#requirements)) |
| 🔒 **Fully local** | with Ollama and a model on this Mac (not an [Ollama cloud model](providers.md#a-local-model-with-ollama-ollama)); otherwise an excerpt of each new file goes to the provider you choose ([what leaves your Mac](privacy.md#what-leaves-your-mac)) |
| 💸 **Costs** | about US$0.07 for 150 sample downloads on the default hosted model ([measured](quality.md#baselines), text only); each run is capped at US$1 by default ([costs and caps](providers.md#costs-and-caps)) |
| 🚧 **Status** | pre-release, built by one person so far: Homebrew installs the latest release candidate of v0.1.0. Feedback is welcome in [issues](https://github.com/luizpereiradev/file-librarian/issues); report a security issue privately, as [SECURITY.md](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md) describes |

## What it does

<div class="flib-features" markdown>
<div class="flib-feature" markdown>
<img src="assets/demo/auto.gif" alt="The Settings page of flib ui, choosing to run as files arrive; then the cat in the macOS menu bar with its menu open">
<div markdown>
**🐈 It runs by itself**

[Every day, or the moment a file arrives](daily-use.md#or-as-files-arrive-watch-mode). A cat in the menu bar raises a paw when something needs you. No rules to write: the categories are yours, and `flib init` can take them from [the folders you already have](configuration.md#folders-you-already-have).
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/review.gif" alt="The Review page of flib ui: four photos the AI was not sure about, grouped under one suggestion; one click moves all four to Work">
<div markdown>
**🤔 When it isn't sure, it asks**

A file the AI is unsure about waits in review instead of being filed wrong. [`flib ui`](daily-use.md#the-interface) opens a local page where one click accepts a whole group, or you pick another category.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/undo.gif" alt="A confirmation in flib ui: undo moving four files to Work; they go back to review, and nothing is overwritten">
<div markdown>
**↩️ Undo anything**

One file or a whole run, from the terminal or the page. Every move is written to a journal first; nothing is ever deleted or overwritten.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/search.gif" alt="A terminal: flib search api finds a project folder and a contract that was downloaded as untitled.docx, each with the description the AI wrote">
<div markdown>
**🔎 Find it by what it is**

`flib search` looks in the description the AI wrote, not just the name, so `untitled.docx` turns up when you search for what it was about. Optional: [by meaning](daily-use.md#search-by-meaning-optional), and inside the files' text.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/claude.gif" alt="Claude, with flib connected over MCP, is asked where a scope of work is; it calls flib's search and answers with the file's path and description">
<div markdown>
**💬 Ask Claude where a file is**

[`flib mcp`](mcp.md) lets Claude (or any MCP client) search your library. It gets paths and descriptions, never file content, and it is read-only by default. For Claude Desktop there is an [extension file](mcp.md#2-add-it-to-claude-desktop), `flib.mcpb`.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/category.gif" alt="The Review page offers to add Recipes as a category and move the one file there">
<div markdown>
**🗂️ It grows with you**

When a file fits none of your categories, flib suggests a new one and offers to add it. Prefer your own file names? [`naming.keep_original`](configuration.md#keeping-the-original-names) sorts without renaming.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/private.png" alt="A terminal: flib status reports 5 files in review, 1 file left in place as sensitive, duplicates set aside, and the month's cost">
<div markdown>
**🔐 Careful with what it sends**

Files with credential names or secrets are left where they are and never sent. Before anything goes to a provider that is not on this Mac, flib says what goes where and asks. With Ollama, nothing leaves at all.
</div>
</div>
</div>

## How it works

The AI only decides; deterministic code moves files.

<div class="flib-flow" markdown>
1. **A new file lands** in Downloads. A credential name or a secret inside? It is left in place, never sent.
2. **The AI returns data only:** a category, a name, a description and how sure it is.
3. **Code checks the answer.** In your list and confident: it moves the file, never overwriting. Otherwise the file waits in review for you.
4. **A local index and an undo journal** record it, for `flib search`, `flib undo`, `flib ui` and Claude over MCP.
</div>

## What it promises

- **The AI only decides; code moves files.** Nothing is deleted, nothing is
  overwritten, and every run can be undone, one file or a whole run.
- **What leaves your Mac:** each new file's name, metadata and at most 4,000
  characters of its text, to the provider you choose; with
  [Ollama](providers.md#a-local-model-with-ollama-ollama) and a model on this
  Mac, nothing (an Ollama cloud model or a `base_url` elsewhere sends it on).
  Files with credential names or secrets stay where they are, never sent (the
  scan covers [what flib reads of a file](privacy.md#what-the-secret-scan-covers),
  and a file it cannot read goes to review); your index, logs and undo history
  never leave. Semantic search
  and the MCP server are off until you turn them on.
  [Privacy and safety](privacy.md) has every detail.
- **Nothing is downloaded from iCloud.**
