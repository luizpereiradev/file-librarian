# Use it from Claude (MCP)

`flib mcp` is a local [MCP](https://modelcontextprotocol.io) server over
stdio, so Claude (or any MCP client) can find files in your library for you.
**The assistant only asks.** It searches the index flib keeps and answers
with where each file is now; it cannot move, rename or undo anything unless
you turn that on ([below](#letting-the-assistant-change-files)).

- "Where are the notes from the meeting about moving the job queue?"
- "Find the lease addendum I signed, and tell me which site I downloaded it from."
- "What did flib file this week, and what is waiting for me in review?"

The assistant finds a file by what it is about (its names, category, tags and
the description the AI wrote), and gets back paths and metadata, never
content: to know what a file says, an assistant that reads files with its own
tools (Claude Code, for one) can open it from the path. The server runs only
while the client is open, reads the same database as `flib search`, and uses
no network itself (with semantic search on a remote server, a search by
meaning sends the query there, and `search_files` says so).

| Tool | What it does |
| --- | --- |
| `search_files` | Search with the filters of `flib search` (category, extension, dates, issuer, kind, amount, currency, due date, period); `semantic: true` also by [meaning](daily-use.md#search-by-meaning-optional); duplicates only with `include_duplicates` |
| `get_file` | Everything the index knows about one file: where it is and was, what the AI read, the download host, whether it is only in iCloud, why it is in review, and its last 20 moves, fixes and undos |
| `list_recent` | The files organized most recently, optionally in one category |
| `list_review` | What waits in review, with the AI's confidence and why |
| `get_stats` | Counts by status and category, size filed, the last run, this month's cost ([Costs and caps](providers.md#costs-and-caps)) |
| `summarize_amounts` | Add up the amounts of matching documents per currency, optionally by issuer, month, year, kind or category, like `flib search --sum` |

Details for whoever builds on these tools:

| What | How it comes |
| --- | --- |
| Paging | lists return at most 100 items (20 by default; `summarize_amounts` 50 groups by default, with `groups_total`), with `offset` and `next_offset` (null on the last page) |
| `semantic` on `search_files` | `true` also searches by meaning, `false` by words only even when meaning is the default, unset follows `search.semantic.default` |
| `review_reason` | `low_confidence` (below `limits.confidence_threshold`), `unknown_category` (a category that is not configured), `category_removed`, `moved_by_hand`, `unread` (flib could not read it to check it for secrets); the first two come with the suggested category |
| `undo` result | counts every file moved back or skipped and names the first 50 of each; `listed_all: false` when there were more |
| Costs | estimates per run; a run at unknown prices has no recorded cost, and `get_stats` counts those apart |

- **Sensitive files** are never listed or described, only counted by
  `get_stats`, and their amounts are never added up; every tool answers about
  one as about a path flib never saw.
- **Of a download link** only the host name is given: a full link can itself
  be a key to the file.
- **What comes from a file is marked as such.** Names, descriptions, tags,
  fields, suggested categories and history paths come from downloaded files
  or the AI that read them, and a file can be written to look like
  instructions. Every such value is under a key named `untrusted`, and the
  server tells the assistant to treat it as data, never to act on it.

## Letting the assistant change files

With `mcp.read_only: false` in your configuration, two more tools are offered:

| Tool | What it does |
| --- | --- |
| `recategorize_file` | Move a file to another configured category and/or rename it, like `flib fix`; the name keeps the file's extension |
| `undo` | Revert one run, given its number, or the last move of one file, like `flib undo`; never a `flib reprocess` run, which you undo in the terminal |

In demo mode these work as usual: a fix or an undo through MCP is not an
automatic run, and only automatic runs (the daily run, watch mode) are paused.

```yaml
mcp:
  read_only: false
```

**The risk.** The assistant reads text that strangers wrote: a downloaded file
can carry a description or a name made to talk an assistant into moving files
or undoing a run. flib keeps that text apart and tells the assistant not to
follow it, both tools are marked as changing things (so a client that asks
before such a call asks), and every change is journaled, so `flib undo`
reverts what an assistant did; but whether an assistant follows such text is
up to the assistant. Turn this on only with one that asks you before each
change, and read what it is about to do. The tools refuse to run while a run
is in progress.

`flib mcp` says which mode is on when it starts (in the client's log), and
`flib check-config` and `flib doctor` say it too.

## 1. Enable it

The Homebrew install includes it: go to step 2. From source it is optional
(its SDK adds 16 packages): answer yes when `./scripts/install.sh` asks, or:

```sh
./scripts/install.sh --with-mcp
```

Later updates keep it; `--without-mcp` removes it. Without it, `flib mcp`
says how to enable it.

## 2. Add it to Claude Desktop

`flib.mcpb` is a small extension (an MCP bundle) that starts the flib already
on your Mac:

1. Get `flib.mcpb`: download it from a
   [release](https://github.com/luizpereiradev/file-librarian/releases) that
   lists it among its files, or build it in a clone:
   `uv run python -m scripts.mcpb` writes `dist/flib.mcpb`.
2. Install it as Claude Desktop's documentation describes for a `.mcpb` file:
   [double-click it, or drag it into the app's window](https://claude.com/docs/connectors/building/mcpb#understand-how-users-install-your-mcpb).
   The file is not signed.

The extension holds no copy of flib, only a launcher. It looks for flib where
Homebrew and `./scripts/install.sh` put it: `/opt/homebrew/bin`,
`/usr/local/bin`, then `~/.local/bin`. Two optional settings cover the rest:

| Setting | When to fill it in |
| --- | --- |
| flib program | flib is somewhere else, or you have two and want the other one: the full path `command -v flib` prints |
| flib configuration file | your configuration is not `~/.config/file-librarian/config.yaml`: its full path |

**If you set `$FLIB_CONFIG` only in your shell, fill in the configuration
file setting.** An app does not read your shell's startup files, so without it
flib would look for the default file.

- **It changes nothing about what the assistant may do.** The extension starts
  the same `flib mcp`, which is read-only until you set `mcp.read_only: false`
  in flib's configuration ([above](#letting-the-assistant-change-files)); the
  extension has no setting for it.
- **flib starts with the environment the app gives the extension**, provider
  keys and `FLIB_CONFIG` included, without the variables that make Python, the
  system's loader or Node load other code (`PYTHON*`, `DYLD_*`,
  `NODE_OPTIONS`).
- **flib reads its configuration when it starts**: after changing it, or the
  extension's settings, restart Claude Desktop.
- **Updating flib** needs no new extension: it starts whichever flib is
  installed.
- **If it does not connect**, the launcher says why (flib is not installed, a
  wrong path) on its error output and in its answer to the app. Claude
  Desktop's documentation says [where its logs are](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop).

## Or to Claude Code

```sh
claude mcp add --scope user file-librarian -- "$(command -v flib)" mcp
```

`command -v flib` gives the full path of the `flib` you run:
`/opt/homebrew/bin/flib` with Homebrew, `~/.local/bin/flib` from source.
`flib mcp --print-config claude-code` prints this command with the path
filled in.

## Or by hand, to any client

`flib mcp --print-config` prints what to paste, with the full path of the flib
that runs (and `--config`, when you pass it or use `$FLIB_CONFIG`). It only
prints: no other program's file is changed.

```sh
flib mcp --print-config claude-desktop   # an mcpServers entry
flib mcp --print-config claude-code      # the claude mcp add command
flib mcp --print-config generic          # the command and its arguments, as JSON
```

For Claude Desktop without the extension, add the entry to
`~/Library/Application Support/Claude/claude_desktop_config.json` and restart
it. Desktop does not expand `~` or read your shell's `PATH`, so give the
absolute path that `command -v flib` prints (`/opt/homebrew/bin/flib` with
Homebrew; from source, the one `./scripts/install.sh` printed). Use this or
the extension, not both:

```json
{
  "mcpServers": {
    "file-librarian": {
      "command": "/Users/you/.local/bin/flib",
      "args": ["mcp"]
    }
  }
}
```

Add `"--config", "/path/to/config.yaml"` to `args` if your configuration is
not in the default place.

What an assistant sees, and where it sends it, is in
[Privacy and safety](privacy.md#what-leaves-your-mac).
