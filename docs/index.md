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
  notes, installers, spreadsheets, receipts. Each one goes to a category from
  your own list and, when its content says what it is, gets a descriptive
  name. Files the AI is not sure about wait in review for you.
- **Runs by itself,** [daily or as files arrive](daily-use.md#or-as-files-arrive-watch-mode),
  with the cat in the menu bar to say when something needs you and
  [`flib ui`](daily-use.md#the-interface) to review, search and undo in your
  browser.
- **Finds files again** by the words of their name and of the description
  the AI wrote after reading them, or [by meaning](daily-use.md#search-by-meaning-optional)
  if you turn that on.
- **Works with Claude:** `flib mcp` is an MCP server, so Claude (or any MCP
  client) can find files for you and show where one is and where it came
  from. The assistant only asks: moving a file or undoing is an opt-in
  (`mcp.read_only: false`), with its risks stated. It gets paths, metadata
  and the AI's descriptions, never file content.
  [Use it from Claude](mcp.md) sets it up.
- **Extras for bills and other documents:** when a document states an amount
  or a date, flib keeps it, so you can find it by those facts and add up what
  you paid per issuer ([Bills and amounts](daily-use.md#bills-and-amounts)).

## Install

With [Homebrew](https://brew.sh):

```sh
brew install luizpereiradev/tap/flib
flib init
flib simulate
```

`flib init` asks a few questions, tries flib on *copies* of your recent
downloads, and offers the daily run. `flib simulate` then shows what it
would do with your real folder, without moving anything (it does classify
for real: file excerpts go to your provider, at a run's cost).
[Getting started](getting-started.md) walks through it, and through the
install [from source](getting-started.md#from-source) (`git clone` and
`./scripts/install.sh`).

## What leaves your Mac

- **To the AI provider you choose:** each new file's name, metadata and at most
  4,000 characters of its text. With [Ollama](providers.md#a-local-model-with-ollama-ollama)
  and a model on this Mac, nothing at all (an Ollama cloud model, or a
  `base_url` on another machine, sends it on).
- **Never:** files with credential names or secrets in them (they stay where
  they are, unread by any AI; the scan covers [what flib reads of a
  file](privacy.md#what-the-secret-scan-covers), and a file it cannot read
  goes to review), your index, your logs, your undo history.
- **Only if you turn them on:** semantic search and the MCP server, each
  saying what it sends and where. [Privacy and safety](privacy.md) has every detail.

## What it promises

- **The AI only decides; code moves files.** Nothing is deleted, nothing is
  overwritten.
- **Every run can be undone**, one file or a whole run.
- **Secrets stay put**, and nothing is downloaded from iCloud.

!!! tip "Try it without touching your files"
    From a clone, `uv sync && uv run python -m scripts.demo /tmp/flib-demo`
    builds a fictional Downloads folder after a few days of flib, entirely
    offline, and prints the commands to explore it. See
    [Getting started](getting-started.md#try-it-on-a-demo-library).

!!! note "Status: pre-release of v0.1.0, not yet announced"
    Homebrew installs the latest release candidate (`flib --version` prints
    it, such as `0.1.0rc2`); v0.1.0 is tagged after two weeks of daily use
    ([#24](https://github.com/luizpereiradev/file-librarian/issues/24)). CI
    runs lint, type checks and the offline test suite on macOS 15, Python 3.11
    to 3.15. Built and maintained by one person,
    [luizpereiradev](https://github.com/luizpereiradev): report a problem in an
    [issue](https://github.com/luizpereiradev/file-librarian/issues), and a
    security issue privately, as
    [SECURITY.md](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md)
    describes.
