<!-- video: to be added when published -->

# file-librarian

<img src="src/file_librarian/assets/icon-1024.png" alt="file-librarian icon: an orange cat shelved between book spines" width="96">

Organizes what lands in your Mac's Downloads folder, whatever kind of file.
Once a day, or as files arrive, `flib` reads each new file, gives it a
descriptive name, moves it into a category folder and writes a searchable
description to a local SQLite index. **The AI only decides; deterministic code
moves files**, nothing is deleted or overwritten, and every run can be undone.

`untitled.docx` becomes `Contracts/2026-11-28_northbeam-statement-of-work.docx`;
screenshots go to `Images`, disk images to `Installers`, receipts to
`Finance`. Months later, `flib search "api migration"` finds that statement of
work by what the AI read in it.

- **Runs on** Apple silicon Macs, tested on macOS 15 Sequoia and macOS 26 Tahoe.
- **Runs fully on your Mac** with Ollama and a model on this Mac (not an Ollama
  cloud model). Otherwise each new file's name, metadata and up to 4,000
  characters of its text go to the provider you choose
  ([what leaves your Mac](https://luizpereiradev.github.io/file-librarian/privacy/#what-leaves-your-mac)).
- **Costs,** on the default hosted model, about US$0.07 for 150 sample downloads
  ([measured](https://luizpereiradev.github.io/file-librarian/quality/#baselines),
  text only); each run is capped at US$1 by default.
- **Status:** pre-release, built by one person so far. Feedback
  is welcome in [issues](https://github.com/luizpereiradev/file-librarian/issues).

**Documentation: [luizpereiradev.github.io/file-librarian](https://luizpereiradev.github.io/file-librarian/)**
([em português](https://luizpereiradev.github.io/file-librarian/pt-BR/))

![The Review page of flib ui: photos the AI was not sure about, grouped under one
suggestion, with Accept all](docs/assets/screenshots/en/review.webp)

> **Pre-release of v0.1.0.** Homebrew installs the latest release candidate
> (`flib --version` prints it, such as `0.1.0rc3`); v0.1.0 is tagged after two
> weeks of daily use ([#24](https://github.com/luizpereiradev/file-librarian/issues/24)).
> Report a security issue privately, as [SECURITY.md](SECURITY.md) describes.

## What it does

- **Organizes any kind of file:** photos and screenshots, contracts, study
  notes, installers, spreadsheets, receipts, each into a category from your
  own list, with a descriptive name when its content says what it is. Files
  the AI is not sure about wait in a review folder for you.
- **Runs by itself,** daily or as files arrive. A cat in the menu bar says
  when something needs you; `flib ui` opens a local web interface to review,
  search and undo.
- **Finds files again** by their names and the description the AI wrote
  (`flib search`), or by meaning if you turn that on. When a document states
  an amount or a date, flib keeps it, so you can search and add up by it.
- **Works with Claude:** `flib mcp` lets Claude (or any MCP client) find
  files for you, read-only by default. It gets paths, metadata and the AI's
  descriptions, never file content
  ([Use it from Claude](https://luizpereiradev.github.io/file-librarian/mcp/)).

## Install

With [Homebrew](https://brew.sh):

```sh
brew install luizpereiradev/tap/flib
flib init                 # a few questions, a trial on copies of your files, the daily run
flib simulate             # shows what it would do, without moving anything
                          # (it classifies for real: excerpts go to your provider)
```

To update: `brew upgrade flib`, then `flib schedule --refresh`. From source,
with [uv](https://docs.astral.sh/uv/) 0.13+:

```sh
git clone https://github.com/luizpereiradev/file-librarian.git && cd file-librarian
./scripts/install.sh
```

No API key yet? Choose `demo` when `flib init` asks which AI classifies your
files: nothing is sent, every file goes to `Other`, and automatic runs stay
paused ([details](https://luizpereiradev.github.io/file-librarian/getting-started/#first-run-flib-init)).

## What leaves your Mac

- **To the AI provider you choose:** each new file's name, metadata and at most
  4,000 characters of its text; with Ollama and a model on this Mac, nothing
  (an Ollama cloud model or a `base_url` elsewhere sends it on).
- **Never:** files with credential names or secrets (left in place; the scan
  covers [what flib reads of a file](docs/privacy.md#what-the-secret-scan-covers),
  and a file it cannot read goes to review), your index, logs and undo history.
- **Only if you turn them on:** semantic search and the MCP server.

[Privacy and safety](https://luizpereiradev.github.io/file-librarian/privacy/)
has every detail.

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
