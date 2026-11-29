# file-librarian

<img src="src/file_librarian/assets/icon-1024.png" alt="file-librarian icon: an orange cat shelved between book spines" width="96">

Keeps your Mac's Downloads folder organized, whatever lands in it. Once a day,
or as files arrive, `flib` reads each new file, gives it a descriptive name,
moves it into a category folder and writes a searchable description to a local
SQLite index. **The AI only decides; deterministic code moves files**, nothing
is deleted or overwritten, and every run can be undone.

`untitled.docx` becomes `Contracts/2026-11-28_northbeam-statement-of-work.docx`;
screenshots go to `Images`, disk images to `Installers`, receipts to
`Finance`. Months later, `flib search "api migration"` finds that statement of
work by what the AI read in it.

**Documentation: [luizpereiradev.github.io/file-librarian](https://luizpereiradev.github.io/file-librarian/)**
([em português](https://luizpereiradev.github.io/file-librarian/pt-BR/))

![The Review page of flib ui: photos the AI was not sure about, grouped under one
suggestion, with Accept all](docs/assets/screenshots/en/review.webp)

> **Status: alpha, getting ready for v0.1.0.** Everything documented is
> implemented and tested. The first release is tagged after two weeks of daily
> use ([#24](https://github.com/luizpereiradev/file-librarian/issues/24)); until
> then, Homebrew installs the latest pre-release. macOS only.

## What it does

- **Organizes any kind of file:** photos and screenshots, contracts, study
  notes, installers, spreadsheets, receipts. Each one goes to a category from
  your own list and, when its content says what it is, gets a descriptive
  name. Files the AI is not sure about wait in a review folder for you.
- **Runs by itself,** daily or as files arrive. A cat in the menu bar says
  when something needs you, and `flib ui` opens a local web interface to
  review, search and undo.
- **Finds files again** by the words of their name and of the description
  the AI wrote after reading them (`flib search`), or by meaning if you turn
  that on.
- **Works with Claude:** `flib mcp` is an MCP server, so Claude (or any MCP
  client) can find files for you and show where one is and where it came
  from. The assistant only asks: moving a file or undoing is an opt-in
  (`mcp.read_only: false`), with its risks stated. It gets paths, metadata
  and the AI's descriptions, never file content.
  See [Use it from Claude](https://luizpereiradev.github.io/file-librarian/mcp/).
- **Extras for bills and other documents:** when a document states an amount
  or a date, flib keeps it, so `flib search` finds it by those facts and
  `flib search --sum --by issuer` adds up what you paid.

## Install

On the current macOS, with [Homebrew](https://brew.sh):

```sh
brew install luizpereiradev/tap/flib
flib init                 # a few questions, a trial on copies of your files, the daily run
flib simulate             # shows what it would do, without moving anything
                          # (it classifies for real: excerpts go to your provider)
```

It installs the version the [tap](https://github.com/luizpereiradev/homebrew-tap)
points to (`brew info flib` says which, and whether it is a pre-release), with
exactly the dependency versions of that release's `uv.lock` and the MCP
server included. To update: `brew upgrade flib`, then `flib schedule
--refresh`. More in [Getting started](https://luizpereiradev.github.io/file-librarian/getting-started/#install).

From source, with [uv](https://docs.astral.sh/uv/) 0.13+ (`brew install uv`):

```sh
git clone https://github.com/luizpereiradev/file-librarian.git && cd file-librarian
./scripts/install.sh
```

Or try it first on a fictional library, offline: `uv sync && uv run python -m
scripts.demo /tmp/flib-demo`.

## What leaves your Mac

- **To the AI provider you choose:** each new file's name, metadata and at most
  4,000 characters of its text; with Ollama and a model on this Mac, nothing
  at all (an Ollama cloud model or a `base_url` elsewhere sends it on).
- **Never:** files with credential names or secrets (left in place, never sent;
  the scan reads [what flib reads of a file](docs/privacy.md#what-the-secret-scan-covers),
  and a file it cannot read goes to review), your index, logs and undo history.
- **Only if you turn them on:** semantic search and the MCP server.

## Read more

| | |
| --- | --- |
| [Getting started](https://luizpereiradev.github.io/file-librarian/getting-started/) | requirements, install, `flib init`, the daily run, the menu bar cat |
| [Daily use](https://luizpereiradev.github.io/file-librarian/daily-use/) | review, search, activity and undo, watch mode, `flib ui`, bills and amounts |
| [Privacy and safety](https://luizpereiradev.github.io/file-librarian/privacy/) | what is sent where, sensitive files, fully local with Ollama, how undo protects files |
| [Use it from Claude](https://luizpereiradev.github.io/file-librarian/mcp/) | the MCP server: what an assistant can ask and do, and how to add it to Claude Code or Claude Desktop |
| [Providers](https://luizpereiradev.github.io/file-librarian/providers/) | Anthropic, Claude Code, Ollama, any OpenAI-compatible API; costs and caps |
| [Configuration](https://luizpereiradev.github.io/file-librarian/configuration/) and [CLI](https://luizpereiradev.github.io/file-librarian/cli/) | every option and every command |
| [Troubleshooting](https://luizpereiradev.github.io/file-librarian/troubleshooting/) | `flib doctor`, permissions, locked-Mac runs |

The site is built from [`docs/`](docs/); the pages read fine on GitHub too.

## Contributing

Start with [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/architecture.md](docs/architecture.md). `uv run pytest` runs the whole
suite offline. Report vulnerabilities privately, as [SECURITY.md](SECURITY.md)
describes. Changes are in the [CHANGELOG](CHANGELOG.md).

## License

[MIT](LICENSE). The icon artwork (`src/file_librarian/assets/icon-1024.png`)
was AI-generated for this project.
