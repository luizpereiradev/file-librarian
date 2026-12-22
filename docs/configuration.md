# Configuration

Everything you can tune lives in one YAML file,
`~/.config/file-librarian/config.yaml` (or the path in `$FLIB_CONFIG`, or
`--config PATH`). `flib init` writes a short one; the commented
[`config.example.yaml`](#every-option) at the end of this page lists every
option with its default. Only `provider.model` is required (not even that with
`provider.name: by-type`); everything else has a default. `flib check-config`
validates the file, and an invalid one stops a run before any file is touched.
API keys never go in this file. The interface's [Settings
page](daily-use.md#the-interface) changes the essentials for you, with the
same checks.

## The options you are most likely to change

| Option | Default | What it does |
| --- | --- | --- |
| `language` | `en` | `en` or `pt-BR`: the language of generated names and descriptions, of the default folders (`Organized`/`_Review` or `Organizado`/`_Revisar`) and categories, of the web interface (`flib ui`), the menu bar item, the notifications and what the command line prints for you ([Language](#language)) |
| `inputs` | `[~/Downloads]` | The folders to keep organized; each can have its own rules ([More than one inbox](#more-than-one-inbox)) |
| `output_root` | `~/Downloads/Organized` | Where category folders are created |
| `categories` | 5 in `en`, 15 in `pt-BR`; `flib init` writes 15 into a new configuration in either language, or takes the [folders you already have](#folders-you-already-have) | The closed list the AI chooses from; a list you set replaces the defaults entirely, so list the ones you keep too (`flib check-config` names any default left out); each `hint` steers it, `rename: false` keeps original names, `layout` files into sub-folders ([Sub-folders](#sub-folders-by-year-or-issuer)) |
| `never_send` | `*.pem`, `*.key`, `.env*` in the example | Patterns classified from metadata only ([Sensitive files](privacy.md#sensitive-files-and-never_send)) |
| `limits.confidence_threshold` | `0.7` | Below this, a file goes to review |
| `limits.max_cost_usd_per_run`, `max_cost_usd_per_day`, `max_files_per_run`, `max_files_per_day` | see [Costs and caps](providers.md#costs-and-caps) | What a run, and a day of automatic runs, may spend and send |
| `naming.pattern` | `{date}_{subject}` | New names; see [Names](#names) |
| `naming.keep_original` | `false` | `true` files every file under the name it arrived with: sorted, never renamed ([Keeping the original names](#keeping-the-original-names)) |
| `duplicates` | `move` | `leave` keeps copies where they are ([Duplicates](#duplicates)) |
| `finder_tags.enabled` | `true` | Tag each filed item with its category in Finder ([Finder tags](#finder-tags)) |
| `spotlight.comment` | `true` | Write each filed file's description into its Spotlight comment, so Spotlight finds it by what it is about ([Spotlight comments](#spotlight-comments)) |
| `ocr.enabled` | `true` | Read the text in images and scanned PDFs on your Mac ([OCR](#text-in-images-and-scanned-pdfs-ocr)) |
| `vision.enabled` | `false` | Let the model look at images and scanned PDFs ([Vision](#images-and-scanned-pdfs-vision)) |
| `schedule.time` | `12:30` | When the daily run starts (applied by `flib schedule`) |
| `schedule.mode` | `daily` | `watch` runs as files arrive, `both` does both ([Watch mode](daily-use.md#or-as-files-arrive-watch-mode)) |
| `summary.notify` | `true` | The periodic notification about files waiting for you ([What waits for you](daily-use.md#what-waits-for-you)) |
| `search.semantic.enabled` | `false` | [Search by meaning](daily-use.md#search-by-meaning-optional) |
| `search.text.enabled` | `false` | [Search inside files](daily-use.md#search-inside-files): also match the words in the files, kept as keyed marks on this Mac ([privacy](privacy.md#search-inside-files)) |
| `mcp.read_only` | `true` | The assistant only asks; `false` adds the tools that move, rename and undo, with the risks in [MCP](mcp.md#letting-the-assistant-change-files) |
| `privacy.descriptions` | `redact` | `verbatim` stores descriptions and tags exactly as the AI wrote them ([What the index stores](privacy.md#what-the-index-stores)) |

## Language

`language: pt-BR` puts flib in Brazilian Portuguese: the web interface, the
menu bar item, the notifications and what the commands print, with dates as
`25/11/2026 22:48` and amounts as `R$ 1.234,56`. English is the default, and
the fallback for any value flib does not know.

- A command speaks the language of the configuration it reads, once it has
  read it; if it cannot read it, the error is in English. Notifications follow
  the configuration, never the shell's locale.
- `flib init`, before there is a configuration, speaks the language of the one
  it would replace, else the shell's locale (`LANG`), then the one you choose.
  A Portuguese yes/no question shows `[S/n]` and takes `s`, `sim`, `n`, `não`,
  `y`.
- **These stay English:** `--help` (it matches the [CLI reference](cli.md)),
  `--json` and the MCP server, exit codes, log files, the `flib doctor`
  report, a run launchd started, `flib inspect` and `flib eval`, unexpected
  errors, configuration keys, command and option names, and messages from
  outside flib (a provider's or macOS's error). The CSV export keeps English
  column names and machine values; only its last row, saying the list was
  cut, follows the page.
- File names holding control characters (an escape sequence, a right-to-left
  override) are printed as escapes such as `\x1b`, so they cannot act on the
  terminal; `--json`, the logs and the index keep the real name.

Scripts should read `--json`: its keys, values and messages never change with
the language.

## Folders you already have

If you already keep your files in folders, `flib init` can file into them
instead of creating its own. Point "Where organized files go" at the folder
that holds them, say `~/Documents` with `Contracts`, `Photos`, `Manuals` and
`Notes` in it, and it lists those folders and asks:

- `existing`: they become the categories, plus the catch-all one (`Other`,
  `Outros`) for what fits none of them; a folder that looks like the catch-all,
  in either language, is used for it. flib's other categories are left out.
- `default`: flib's own categories, as when the folder is empty.
- `both`: flib's own categories and your folders.

A folder that looks like one of flib's categories, in either language
(`contracts` for `Contracts`), keeps that category's hint and its `rename`,
with your spelling. When flib's review or duplicates folder is there, or a
folder looks like one of its categories, it looks like a library flib already
filed: the suggested answer is then `both`, so flib's categories that never
got a file (and so have no folder yet) are not lost. Otherwise it is
`existing`. `flib init --categories existing|default|both` answers without
asking; with `--yes`, or without a keyboard to answer, flib's own categories
are kept and it says so in one line.

With [`by-type`](providers.md#no-ai-by-type) (no AI) the categories of the types
of file are always written, whatever the answer: files are sorted into nothing
else. A folder that is already one of them, in either language (`images` or
`Imagens` for `Images`), is used for it with your spelling. After `existing` or
`both`, your other folders stay in the list as categories too, for files you move
there yourself and for an AI later.

What leaves this Mac, what is read and what is left alone:

- **Category names go to the AI.** The folders you take become category
  names, and category names are sent with each file the AI classifies, from
  the trial on, unless the AI runs on this Mac (Ollama, demo) or
  there is none (`by-type`). `flib init` says
  so before you answer. Making the list itself sends nothing.
- Only the names of the folders at the top of that folder are read: at most
  2000 entries, at most 40 offered (it says when a folder holds more, so some
  may be missing). Nothing inside them is listed or opened, and no link inside
  it is followed (a link is listed as skipped).
- A folder that is not one of flib's gets a neutral hint made from its name
  ("files that belong in Photos"). A hint tells the AI what belongs in a
  category, so a better one helps: edit it on the Settings page of `flib ui` or
  in the file.
- The files already in those folders stay as they are: flib does not read,
  index, rename or move them. New files from the folder to organize are filed
  there and renamed with your [naming pattern](#names) (`naming.keep_original:
  true` keeps their names).
- Hidden folders (a leading `.` or `$`), packages and bundles (`*.app`,
  `*.photoslibrary`), folders of software (`node_modules`, `Library`), the
  disk's own folders when it is the disk (`Users`, `Volumes`) and the home
  folder's own when it is the home folder (`Desktop`, `Documents`...) are never
  offered. A name that cannot be a category is listed with the reason and
  skipped: more than 64 characters, an invisible or control character,
  anything but letters (with accents or not), digits, spaces and
  `- & ' + ( ) ,`, a name that looks like flib's own folders (`_Review`,
  `_Duplicates`) or like another folder already taken (`Ph0tos` next to
  `Photos`). Two spellings of one folder never become two categories.

## Finder tags

Each item moved into a category folder also gets the category name as a
Finder tag, so Finder's sidebar and Spotlight (`tag:Contracts`) find it too.
Your own tags are kept, and `flib undo` removes only the tag flib added.

## Spotlight comments

A file filed with a description from the AI (the one-line description
`flib search` shows) also gets that description as its Spotlight comment, so
typing words of it into Spotlight finds the file even when its name says
nothing: a scan saved as `untitled.pdf` turns up for `lease renewal`. The
text is the description exactly as the index keeps it, already through
[`privacy.descriptions`](privacy.md#what-the-index-stores), on one line and at
most 600 characters. A sensitive file, a file or folder whose name (or the
name of an entry inside the folder) looks sensitive, even with
`sensitive.detect_secrets: false`, one whose content is withheld by
`never_send`, a duplicate and a file filed by its input's fixed category
under the name it arrived with or by its type (`by-type`; no AI was asked
about either, so there is no description) get no comment,
and neither does anything filed in demo mode (provider `fake`). A file of
such an input named by its content (`name: content`) has a description and
gets one like any other.

- A comment you wrote is never changed: flib writes one only where there is
  none, and later changes or removes only a comment that is still exactly the
  one it wrote.
- When the description changes (`flib reprocess`, `--scrub-descriptions`),
  the comment follows; `flib undo` puts the earlier one back, and removes it
  when the file leaves the library, back to where it came from. A file that
  may no longer carry its description (it now matches `never_send` or looks
  sensitive) loses flib's comment instead.
- `flib reprocess`, when it classifies files again, also gives a described
  file that has no comment its own: one that just got its first description,
  or whose comment could not be written before. The plan says how many. So a
  flib comment you delete comes back then; write your own in its place, or
  turn the option off, to keep it away.
- `spotlight.comment: false` means flib writes no description anywhere: no
  new comments and no updates. A comment flib already wrote stays while its
  file's description stays the same; when the description changes, or when
  undo would put an earlier one back, that comment is removed rather than
  left saying something the index no longer does. `flib undo` still removes
  comments flib wrote when it moves files back.
- Like a Finder tag, the comment is stored on the file itself, as an extended
  attribute: it goes with the file when it is copied to another Mac disk,
  AirDropped or put in an archive that keeps extended attributes, so whoever
  gets the file can read its description.

## More than one inbox

`inputs` takes plain paths, or a mapping with rules for that folder alone:

```yaml
inputs:
  - ~/Downloads                       # everything at its top level
  - path: ~/Desktop
    only: ["*.pdf", "*.png", "Screenshot*"]   # everything else is left alone
    min_age_days: 7                   # only what has not changed for a week
    folders: ignore
  - path: ~/Pictures/Screenshots     # a folder just for screenshots
    category: Screenshots             # a configured category, never chosen by the AI
    name: content                     # optional: the AI names each by what it shows
                                      # (one call each); without it, no AI and no cost
    layout: "{year}/{month}"
    only: ["Screenshot*.png", "Screen Recording*.mov"]
    folders: ignore
```

The options (`only`, `ignore`, `min_age_days`, a fixed `category` with
`rename`, `name` and `layout`, `folders`, `duplicates`), how age is counted, what is
refused and what `flib init` offers are in
[the guide](guide.md#more-than-one-inbox). `flib check-config` prints each
input with the rules it ends up with. Each input is a separate macOS
permission for the daily run, which `flib schedule` checks one by one.

**Folders other accounts can change.** flib reads an input only when the way
to it is yours. On every run:

- an input reached through a folder another account owns, or inside a folder
  others can write to (unless it is sticky, as `/Users/Shared` is), is not
  read, since that account could swap it for a link to a private folder of
  yours; `flib check-config`, `flib doctor` and the Settings page name that
  folder;
- an input that is a symbolic link is followed only when it is your own link
  in a folder only you can change (a Downloads folder linked to an external
  drive), one link only, to a folder that is not a link and that, with every
  folder on the way, is yours or the system's. The first run records which
  folder that is; if it is ever another one, flib refuses the input until you
  make the link again (`ln -sfn <folder> <link>`). Any other link is never
  read: put the folder it leads to in `inputs` instead;
- only owners and permission bits are read, not ACLs. On a drive that keeps no
  owners (FAT, exFAT, NTFS, or a volume set to ignore ownership) every folder
  looks like yours, so nothing on it is checked this way: any account on this
  Mac can change what is on such a drive. An input whose way cannot be looked
  at (a folder missing, a drive not mounted) is not read, and the run says so.

**Other limits.** A file larger than `limits.max_hash_bytes` (32 GiB) is left
where it is as "too large", and a folder larger than that is not copied to
another volume. A folder name ending like a macOS package (`.app`, `.pkg`,
`.bundle`, `.rtfd`...) would make Finder show it as one item and hide what is
in it: flib never makes such a folder for an issuer (`Acme.app` becomes
`Acme app`), the Settings page refuses one for a new category, and `flib
check-config` warns about one already configured.

## Names

A file is renamed only when the model read its content, its category allows
renaming and the model is sure enough; a generic name (`scan001.pdf`,
`IMG_2041.jpg`) is replaced, a descriptive one keeps its words:

```text
Study guide - 11 tweaks for coding agents.pdf  ->  2026-11-16_study-guide-11-tweaks-for-coding-agents.pdf
scan001.pdf                                    ->  2026-11-26_lease-addendum.pdf
```

flib, not the model, builds the final name from `naming.pattern`
(`{date}_{subject}`); [the guide](guide.md#names) has the rules.

### Keeping the original names

To have files sorted into their categories but never renamed, turn on
`naming.keep_original` (or **Keep original file names** in the Settings
page's Categories):

```yaml
naming:
  keep_original: true
```

Every file then keeps the name it arrived with: no name from the AI, no date
in front, whatever a category's `rename` or a fixed-category input's
`rename: true` or `name: content` says (`flib check-config` warns about those;
no file of such an input is sent). The name
changes only where flib's safety rules require it (a `:` or a control
character becomes `-`, a leading dot goes) and when the name is already
taken in the folder (`report.pdf` becomes `report-2.pdf`); the extension
never changes. The AI still reads each file: its description and tags are
indexed, so `flib search` finds a file by what is in it, not only by its
name. `flib simulate` says "original name kept" for each file it files into
a category (a file that goes to review keeps its name in any case).

A name you give a file yourself (`flib fix --name`, or a new name typed in
Review) is still the name it gets, even after a later move adds `-2` to it.
Files flib already renamed keep their current names; `flib reprocess
--rename` gives them back the names they arrived with ("original name
restored"), files an input's `rename: true` renamed included (those without
asking the AI). It keeps names you corrected and the current extension, and
`flib undo` reverts it like any reprocess.

## Sub-folders by year or issuer

A category is one flat folder unless you give it a `layout`:

```yaml
categories:
  - name: Images
    layout: "{year}"            # Images/2026/…
  - name: Contracts
    layout: "{issuer}"          # Contracts/Acme/…
```

`{year}` and `{month}` come from the document's date (else the download date,
else the day it was filed); `{issuer}` is the organisation the document comes
from, and the same company lands in the same folder (`Acme Inc.`, `ACME` and
`Acme Ltda` join `Acme`). To move what is already organized into a new
layout, without the AI:

```sh
flib reprocess --apply-layout --simulate   # show what would move
flib reprocess --apply-layout              # asks, then moves; flib undo reverts it
```

How names are matched, what happens without an issuer, and files you moved
yourself: [the guide](guide.md#sub-folders-inside-a-category).

## Duplicates

A file with the same content as one flib already filed (the second
`report (1).pdf`, or a re-download of something in `Work`) is moved to
`_Duplicates` (`_Duplicados` in pt-BR) inside the organized folder, under its
own name. It is never deleted, and it is not sent to the AI, so it costs
nothing:

```text
  dup     report (1).pdf  ->  _Duplicates/report (1).pdf  (same content as Work/report.pdf)
```

flib never empties the folder. `duplicates: leave` turns this off, and
`duplicates_folder` renames the folder. How the filed copy is checked first,
undo, search and orphans: [the guide](guide.md#duplicates).

## Text in images and scanned PDFs (OCR)

Screenshots, photographed receipts and scanned PDFs have no text layer. flib
reads their text on your Mac with macOS's own text recognition (the Vision
framework, run through `osascript`, which every Mac has): nothing is
installed, nothing is sent anywhere for it, and it works from the scheduled
run. The recognised text is then the file's text like any document's: it is
scanned for secrets (a screenshot of a password or an API key makes the file
sensitive, and nothing is sent), `never_send` and
`provider.max_chars_per_file` apply, and the file can be renamed. Every
provider benefits, including those that read text only.

```yaml
ocr:
  enabled: true              # on by default
  languages: [pt-BR, en-US]  # default from `language`: en gives [en-US]
  max_pages: 3               # first pages read of a PDF with no text layer (1-20)
  min_chars: 40              # fewer letters and digits than this: a photo, not a document
```

An image with less text than `min_chars` (a photo): with [vision](#images-and-scanned-pdfs-vision) on the model sees it,
otherwise it is classified from its name and metadata. What happens to an
image with enough text depends on whether it is a document:

- a scanned PDF, or an image that is clearly a document (at least 10 lines
  and 300 letters and digits, covering at least a fifth of the picture: a
  scanned or photographed page), sends its text only, even with vision on:
  it is cheaper and went through the secret scan;
- any other image with words in it (a flyer, a poster, a meme, a chat
  screenshot, a photo with a caption, a till receipt on a table) sends the
  image *and* its text when vision is on: the image tells the model what the
  file is, the text helps it read small print. With vision off, or a
  provider that reads no images, the text goes alone, but the model is told
  it was found in a picture, with the picture's size, how many lines and how
  much of it is text, so a flyer is judged as a flyer and not as a broken
  document.

Recognition takes about a quarter
of a second per image or page; the first one on a Mac can take half a minute
while macOS prepares its model. `flib check-config` says whether OCR works
here, and `flib inspect FILE` whether a file's text came from OCR.

## Images and scanned PDFs (vision)

Photos have no text, so by default they are classified from their name and
metadata only and keep their name. Turn vision on to let the model look at
them:

```yaml
vision:
  enabled: true      # off by default
  max_image_px: 1568 # longer side of the image sent, in pixels (256-2576)
  max_pdf_pages: 3   # first pages sent of a PDF with no text layer (1-20)
```

Images (`.jpg`, `.png`, `.heic`, `.webp`, `.gif`, `.tiff`, `.bmp`) are
converted to JPEG and shrunk by macOS's own `sips` (never enlarged), and
their metadata (EXIF, GPS position, camera details) is removed before sending.
A PDF whose pages have no text gets its first `max_pdf_pages` pages cut into a
new PDF, which is sent as a document. Because the model then sees the content,
these files can be renamed like any document (`IMG_4512.HEIC` becomes, say,
`2026-11-02_beach-at-sunset.HEIC`). An image with words in it goes with the
text [OCR](#text-in-images-and-scanned-pdfs-ocr) found in it, unless it is
clearly a document, which goes as text only. If an image cannot be
converted, or the provider cannot read images, the file is classified from
its recognised text, if any, or its metadata, as with vision off.

Which provider reads what: `anthropic` reads images and scanned PDFs;
`ollama` and `openai-compat` read images only, and only with
`provider.vision: true` (set it when the model is a vision model);
`claude-code` reads neither. Answers given with vision are cached apart from
answers without it, so turning it on or off never reuses the other kind.

On the default model a photo or screenshot costs about US$0.0005 and a
three-page scan about US$0.001; see [Costs and caps](providers.md#costs-and-caps).

## Search inside files

`search.text` turns on, and limits, [search inside
files](daily-use.md#search-inside-files):

| Option | Default | What it does |
| --- | --- | --- |
| `enabled` | `false` | Index the words of each filed file, on this Mac, as keyed marks ([what is kept](privacy.md#search-inside-files)) |
| `exclude` | `[]` | Name patterns whose text is never indexed (like `never_send`, which is never read at all) |
| `exclude_categories` | `[]` | Categories whose files' text is never indexed (any case; for a file in review, the category the AI suggested) |
| `max_pages` | `50` | Pages of a PDF `flib reindex` reads (1 to 200); a run reads its usual 20 |
| `backfill_seconds` | `60` | After each run, older files are read for this long (at most 10 in watch mode); `0` leaves them to `flib reindex` |
| `mcp` | `true` | For a later release: the MCP server does not match the text yet, whatever it says |

A pattern or category added later takes the files' text out of the index on
the next run or `flib reindex`.

## Every option

The commented example, as it is in the repository: every option, with its
default and what it does.

```yaml
--8<-- "config.example.yaml"
```
