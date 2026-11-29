# Use it from Claude (MCP)

`flib mcp` is a local [MCP](https://modelcontextprotocol.io) server over
stdio, so Claude (or any MCP client) can find files in your library for you.
**The assistant only asks.** It searches the index flib keeps and answers
with where each file is now; it cannot move, rename or undo anything unless
you turn that on ([below](#letting-the-assistant-change-files)).

- "Where are the notes from the meeting about moving the job queue?"
- "Find the lease addendum I signed, and tell me which site I downloaded it from."
- "What did flib file this week, and what is waiting for me in review?"

The index holds each file's names, category, tags and the description the AI
wrote after reading it, so the assistant finds a file by what it is about, not
only by its name. It gets back paths and metadata, never content: if you ask
what a file says, an assistant that reads files with its own tools (Claude
Code, for one) can open it from the path.

The server runs only while the client is open and reads the same database as
`flib search`. It uses no network itself, except that with
semantic search on and a remote `search.semantic.base_url`, a search by
meaning sends the query there (the `search_files` tool then says so).

| Tool | What it does |
| --- | --- |
| `search_files` | Search names, descriptions and tags, with the same category, extension, period, issuer, kind, amount, currency, due date and document period filters as `flib search`; `semantic: true` also searches by meaning ([Search by meaning](daily-use.md#search-by-meaning-optional)); duplicates only with `include_duplicates` |
| `get_file` | Everything the index knows about one file: where it is and was, category, description, tags, kind, issuer, amount, dates and period, hash, size, the host names it was downloaded from, whether it is only in iCloud, why it is in review (if it is), and its history (moves, renames, fixes, undos with when each was undone; newest first, last 20) |
| `list_recent` | The files organized most recently, newest first, optionally in one category |
| `list_review` | What waits in the review folder, newest first, with the AI's confidence and why each file is there |
| `get_stats` | Counts by status and by category, total size filed, the last run and its provider cost, and this month's total cost |
| `summarize_amounts` | Add up the amounts of the matching documents per currency, optionally by issuer, month, year, kind or category, like `flib search --sum` ("what did I pay to Power Co in 2026?") |

Every answer is bounded, so no call puts megabytes into the assistant's
context: `search_files`, `list_recent` and `list_review` return at most 100
files (20 unless `limit` says), `summarize_amounts` at most 100 groups (50
unless `limit` says) with `groups_total`; each takes an `offset` and returns
`next_offset` for the next page (null on the last one). `undo` counts every
file it moved back or skipped and names the first 50 of each
(`listed_all: false` when there were more).

A file in review says why it is there: `low_confidence` (the AI's confidence
was below `limits.confidence_threshold`), `unknown_category` (the AI chose a
category you have not configured), `category_removed` (`flib reprocess
--remove-category --to-review`) or `moved_by_hand` (`flib reconcile` found it
in the review folder). The first two come with the category the AI suggested.

Costs are estimates, recorded per run; a run at unknown prices has no recorded
cost rather than a cost of zero, and `get_stats` counts those runs apart
([Costs and caps](providers.md#costs-and-caps)).

Results carry metadata, descriptions and the fields the AI read in each
document, never file content. Sensitive files (left in place, or marked by
`flib reprocess` under rules newer than their filing) are never listed or
described, only counted by `get_stats`, and their amounts are never added up;
every tool, `recategorize_file` and `undo` included, answers about one as
about a path flib never saw. Of where a file was downloaded from, only the site's host name is
given: a full download link can itself be a key to the file.

**What comes from a file is marked as such.** Names, descriptions, tags, the
fields the AI read, the category it suggested and the paths in a file's
history come from files downloaded from the internet, or from the AI that read
them, and a file can be written to look like instructions to an assistant.
Every such value comes under a key named `untrusted`, and the server tells
the assistant to treat it as data and never to act on it.

## Letting the assistant change files

With `mcp.read_only: false` in your configuration, two more tools are offered:

| Tool | What it does |
| --- | --- |
| `recategorize_file` | Move a file to another configured category and/or rename it, like `flib fix`; the name keeps the file's extension |
| `undo` | Revert one run, given its number, or the last move of one file, like `flib undo`; never a `flib reprocess` run, which you undo in the terminal |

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

Installed with Homebrew (`brew install luizpereiradev/tap/flib`), flib
includes it: go to step 2.

From source it is optional, because its SDK adds 16 packages that the rest of
flib does not need. Answer yes when `./scripts/install.sh` asks, or run it
again with the flag:

```sh
./scripts/install.sh --with-mcp
```

Later updates keep it; `--without-mcp` removes it. Without it, `flib mcp`
says how to enable it.

## 2. Add it to Claude Code

```sh
claude mcp add --scope user file-librarian -- "$(command -v flib)" mcp
```

`command -v flib` gives the full path of the `flib` you run:
`/opt/homebrew/bin/flib` with Homebrew, `~/.local/bin/flib` from source.

## Or to Claude Desktop

Add this to
`~/Library/Application Support/Claude/claude_desktop_config.json` and restart
it. Desktop does not expand `~` or read your shell's `PATH`, so give the
absolute path that `command -v flib` prints (`/opt/homebrew/bin/flib` with
Homebrew; from source, the one `./scripts/install.sh` printed):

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
