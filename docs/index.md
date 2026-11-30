---
title: flib, an organized Downloads folder for your Mac
hide:
  - navigation
---

<!-- video: to be added when published -->

# flib

**flib organizes what lands in your Mac's Downloads folder, whatever kind of
file: an AI reads each new file and picks its category and name, deterministic
code moves it, and a local SQLite index finds it again.**

`untitled.docx` becomes `Contracts/2026-11-28_northbeam-statement-of-work.docx`;
screenshots go to `Images`, disk images to `Installers`, receipts to
`Finance`. Months later, `flib search "api migration"` finds that statement of
work by what the AI read in it.

- **Runs on** Apple silicon Macs, tested on macOS 15 Sequoia and macOS 26 Tahoe.
- **Runs fully on your Mac** with Ollama and a model on this Mac (not an
  [Ollama cloud model](providers.md#a-local-model-with-ollama-ollama)).
  Otherwise each new file's name, metadata and up to 4,000 characters of its
  text go to the provider you choose ([what leaves your Mac](privacy.md#what-leaves-your-mac)).
- **Costs,** on the default hosted model, about US$0.07 for 150 sample
  downloads ([measured](quality.md#baselines), text only); each run is capped
  at US$1 by default ([costs and caps](providers.md#costs-and-caps)).
- **Status:** pre-release, built by one person so far. Feedback
  is welcome in [issues](https://github.com/luizpereiradev/file-librarian/issues).

<div class="flib-strip" markdown>

<figure>
<img src="assets/screenshots/en/menu.webp" alt="The flib cat in the macOS menu bar, its menu open: 5 files to review, 1 failed; Open flib, Review (5), Organize now, Settings, Quit" width="520">
<figcaption>The cat in the menu bar says what needs you.</figcaption>
</figure>

<figure>
<img src="assets/screenshots/en/review.webp" alt="The Review page of flib ui: four photos the AI was not sure about, grouped under one suggestion with Accept all, and a recipe in a category that is not configured" width="720">
<figcaption>Review: accept the AI's suggestion, or correct it.</figcaption>
</figure>

<figure>
<img src="assets/screenshots/en/search.webp" alt="The Search page of flib ui: a search for database finds a database client's disk image in Installers and two PDFs in Study, each with the description the AI wrote" width="720">
<figcaption>Search: by what a file is about, narrowed by filters.</figcaption>
</figure>

</div>

## What it does

- **Organizes any kind of file:** photos and screenshots, contracts, study
  notes, installers, spreadsheets, receipts, each into a category from your
  own list, with a descriptive name when its content says what it is. Files
  the AI is not sure about wait in review for you.
- **Runs by itself,** [daily or as files arrive](daily-use.md#or-as-files-arrive-watch-mode),
  with the cat in the menu bar to say when something needs you and
  [`flib ui`](daily-use.md#the-interface) to review, search and undo.
- **Finds files again** by their names and the description the AI wrote, or
  [by meaning](daily-use.md#search-by-meaning-optional). When a document
  states an amount or a date, flib keeps it, so you can
  [search and add up by it](daily-use.md#amounts-and-dates).
- **Works with Claude:** [`flib mcp`](mcp.md) lets Claude (or any MCP client)
  find files for you, read-only by default. It gets paths, metadata and the
  AI's descriptions, never file content.

## Install

```sh
brew install luizpereiradev/tap/flib
flib init        # a few questions, a trial on copies of your files, the daily run
flib simulate    # what it would do, without moving anything (excerpts go to your provider)
```

[Getting started](getting-started.md) walks through it, and through the
install [from source](getting-started.md#from-source).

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

!!! note "Pre-release of v0.1.0"
    Homebrew installs the latest release candidate (`flib --version` prints
    it, such as `0.1.0rc2`); v0.1.0 is tagged after two weeks of daily use
    ([#24](https://github.com/luizpereiradev/file-librarian/issues/24)).
    Report a security issue privately, as
    [SECURITY.md](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md)
    describes.
