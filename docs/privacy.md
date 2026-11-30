# Privacy and safety

flib reads your personal files every day, unattended. This page says exactly
what it reads, what leaves your Mac and to whom, what never does, and how it
keeps your files safe. The [architecture](architecture.md) has the full
design.

## What it promises

**The AI only decides. Deterministic code moves files.** The model returns
data (a category, a name, a description); it never gets a path it can act on.
A category outside your list, a malformed answer or a low confidence never
becomes an action: the file goes to the review folder. The organizing commands
keep these guarantees:

- **Nothing is deleted and nothing is overwritten.** The one exception: when
  the destination is on another volume (an external disk), the item is
  copied, the copy is checked against the original's hash, and only then is
  the original removed; extended attributes (download origin, Finder tags),
  permissions and dates go with it. exFAT and FAT drives cannot rename
  without replacing, so flib does not move anything onto them.
- **No other account can steer flib into your folders.** An input reached
  through a folder another account owns or can change is not read, and an
  undo puts an item back only into the very folder it came from, through a
  descriptor of it, also when the copy crosses volumes. On a drive that keeps
  no owners (FAT, exFAT, NTFS, or a volume set to ignore ownership) every
  folder looks like yours, so this check does not apply there and a swapped
  folder on such a drive is not detected: any account on this Mac can change
  what is on it.
- **Every run is recorded and can be undone**, except files you changed or
  moved afterwards, which are skipped and listed.
- **Nothing is downloaded from iCloud.** Files that exist only in the cloud,
  and folders with any such file inside, are skipped and listed until you
  download them. `flib reconcile` and `flib inspect` do not read them either,
  and `flib undo` and `flib fix` leave a filed one where it is, asking you to
  download it in Finder first.
- **Secrets stay put.** Files with credential names or secrets in their
  content are never sent to the AI and never moved; `never_send` patterns
  send only metadata. The scan for secrets reads [what flib reads of a
  file](#what-the-secret-scan-covers); a file it could not read at all goes to
  the review folder instead of being filed.

## What leaves your Mac

The index, the logs and the `flib doctor` report stay on your Mac. What
leaves it depends on the provider and on two optional features.

**For each file classified**, the provider receives:

- its name, extension, size, download date and the address it was
  downloaded from, without the part after `?` or `#`, without a user name,
  and with anything in the path that looks like a token or an identifier
  replaced (`[token]`, `[email]`, `[id number]`...), also one that is a whole
  part of the path between slashes or is percent-encoded twice: a presigned
  download link is a key to the file itself. For a link of a file-sharing site (Dropbox, Box, Google
  Drive, OneDrive, WeTransfer, iCloud…), and for a file matching
  `never_send`, only the site (`https://bank.example`);
- at most `provider.max_chars_per_file` characters of its text (4,000 by
  default), or for a folder, the names of up to 100 files inside it. For an
  e-mail that text starts with its subject, date, the senders' and
  recipients' names and the domains of their addresses (never the part
  before the `@`), and its attachments' names; the body follows as it is,
  like any document's text;
- for an image or a PDF with no text layer, the text
  [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) recognised in it, like any
  document's text. The recognition runs on your Mac; its text is scanned for
  secrets before anything is sent;
- for an image whose text was recognised, its size in pixels, how many lines
  of text it has and how much of it they cover;
- only with `vision.enabled` (off by default): for an image, the image
  itself, shrunk to `vision.max_image_px` and stripped of its metadata,
  unless OCR found it to be a page of text (then the text alone goes); for a
  PDF with no text layer, its first `vision.max_pdf_pages` pages, when OCR
  found little or no text. Secret detection reads text, not pixels, so what
  OCR could not read goes as it is. Keep such files out with `never_send`;
- your most recent category corrections (at most `provider.max_examples`):
  for each, whether it was a file or a folder, its extension, and the
  category before and after. Never a description, a name or anything else
  that came from the file or from the AI reading it (a file must not be able
  to write the instructions every later file is classified under), and never
  from files matching `never_send` or flagged sensitive.

**Where it goes, by provider:**

| Provider | Receives the above | Images (vision on) | Scanned PDF pages (vision on) |
| --- | --- | --- | --- |
| `anthropic` | Anthropic's API | yes | yes |
| `claude-code` | Anthropic, through the `claude` CLI (the text through its input and a file only you can read, never its command line, which other accounts on the Mac can see) | never | never |
| `openai-compat` | the server at `provider.base_url` | only with `provider.vision: true` | never |
| `ollama` | the model on this Mac (nothing leaves it), unless `base_url` points elsewhere or the model is an Ollama cloud model (`gpt-oss:120b-cloud`, `…:cloud`): Ollama sends those to ollama.com | only with `provider.vision: true` | never |

**With every request**, besides the above, the software making it names
itself in its headers. To `openai-compat`, `ollama` and the embeddings
server, flib sends `User-Agent: file-librarian/<version>`. For `anthropic`,
the Anthropic Python SDK sends `User-Agent: Anthropic/Python <SDK version>`
and its own `X-Stainless-*` headers: the language (`python`), the SDK
version, the operating system (`MacOS`), the processor architecture (such as
`arm64`), the Python implementation and version (such as `CPython`,
`3.12.8`), and how many times the request was retried. For `claude-code`,
the `claude` CLI makes the request and sends what it sends; flib sets nothing
there. None of these headers holds your name, a path or file content.

Text recognition (OCR) is not in this table because it never leaves your
Mac: macOS reads the text locally, and only that text goes on, as above.

**Optional features:**

- [Semantic search](daily-use.md#search-by-meaning-optional) (off by default) sends the
  index's names, categories, tags and descriptions (never content, never a
  sensitive or `never_send` file) and your semantic queries to
  `search.semantic.base_url`: Ollama on this Mac by default, so nothing
  leaves it unless you point it elsewhere (or pick a cloud embedding model).
- The [MCP server](mcp.md) only answers an assistant's questions, unless you
  let it change files (`mcp.read_only: false`). It gives names, categories,
  descriptions, tags and the fields the AI read, never file content, never a
  sensitive file, and of the download address only the site. What the
  assistant does with it is up to the assistant: a cloud assistant such as
  Claude sends it to its provider like anything else in the conversation.

`flib check-config` and `flib doctor` say `fully local: yes`, or list what
leaves the Mac and where to (the classification request with `anthropic`,
`claude-code`, a remote server or an Ollama cloud model; the index text with
remote or cloud embeddings).

## Sensitive files and `never_send`

Two kinds of files are treated differently, with every provider:

- **Matching `never_send`:** only the metadata above is sent, never the
  content, and of the download address only the site. A folder moved as one
  item that matches sends its name and size, not the names inside. A folder,
  an archive or an e-mail with a name inside it that matches (a file, a folder
  on its way, an attachment: `laudos/exame-….pdf` in a `.zip` for
  `never_send: ["*exame*"]`) is treated the same way, as a whole. Add
  `"*.eml"` to keep e-mail messages to their metadata.
- **Credential names (`id_rsa`, `*.pem`…) or secrets found in the content:**
  nothing at all is sent, the file stays where it is, and the index records
  only that it is sensitive, and why. Names that say they hold passwords or
  recovery material count too, matched as whole words in any case:
  `password(s)`, `passwd`, `2fa`, `senha(s)`, `contraseña(s)`,
  `mot(s) de passe`, `Passwort`/`Passwörter`, `recovery code(s)`,
  `backup code(s)`, `seed phrase`, `private key`, `recovery key`,
  `bitwarden export`, `logins.csv`, `client secret(s)`, `api key(s)`,
  `access token`, `refresh token`, `secret key`. A folder counts by its own
  name and by the names inside it, up to 100,000 of them (not only the 100
  that would be sent); an archive by the names in its list, up to 100,000,
  and for a compressed tarball (`.tar.gz`, `.tar.bz2`…) those found in its
  first 64 MB once inflated; an e-mail by its attachments' names. A `.zip`
  holding `id_rsa`, `.env` or `client_secret_….json` stays where it is like
  the folder would. An archive inside an archive is not opened. In the
  content, a password written as `password: …`, `Gmail password: …`,
  `senha do banco: …`, `contraseña: …`, `Passwort = …`, `mot de passe : …`,
  `pwd = …`, `pass: …` or `PIN: 1234` counts when what follows looks like a
  password (one word with a digit or a symbol, not a path, a link, code or a
  row of `*`) or is four to eight digits (`senha do cartão: 4821`). The words
  for a password count anywhere on a line, after a list marker or another
  field (`User: maria  Password: …`), with up to three words before the `:`;
  `pass` and `PIN` only at the start of a line, since a boarding pass is not a
  password, and never `PWD=`, the shell's current folder. A line about a
  password rather than one, with a date or a number after the `:`
  (`Password expires: 2026-12-01`, `Password length: 12345678`), does not
  count, nor does a whole date such as `Senha: 2026-12-01`; any other value
  does (`Senha alterada para: Hunter2!x9`, `Senha: 19850312`).
  OAuth client files as the
  cloud consoles name them (`client_secret_<id>.json`), `token.json`,
  `secrets.json`/`.yaml`, `kubeconfig`, `*.tfstate` and `*.tfvars` count as
  credential names, and a secret under a quoted key (`"client_secret":
  "…"`) is found anywhere, also in a file that is one long line of JSON.
  `1Password-8.10.dmg` or a hexadecimal
  name with `2fa` inside is not caught, and installers (`.dmg`, `.pkg`,
  `.app`…) never are by name alone. A harmless "password reset guide.pdf" is
  still left in place: rename it, or list it in `sensitive.allow_names`, and
  the next run looks at it like any file (a file whose content holds a
  secret stays sensitive whatever its name). `flib status --sensitive` lists
  every file left in place and why, in your terminal only (never in `flib
  doctor`, a notification or the MCP server), and any copy of one waiting
  unfiled in an input folder: flib leaves such a copy where it is too, and
  never sets a file with a credential-like name aside as a duplicate.
- **Files filed before a rule existed:** these rules grow between versions,
  and nothing re-reads the library on its own after an upgrade. `flib
  reprocess` reads every library file it looks at again: one that today's
  rules call sensitive is not sent, stays where it is in the library, and is
  marked sensitive from then on, so the MCP server and search stop listing it
  and `flib status --sensitive` names it (`--simulate` changes nothing).
  `flib status` says when files were filed under older rules, until a
  `flib reprocess` of the whole library reads every file again (one only in
  iCloud, locked, changed or gone keeps the note, with how many). To
  the MCP server a sensitive file is not in the index at all: every tool,
  reading or writing, answers about it as about a path flib never saw.

### What the secret scan covers { #what-the-secret-scan-covers }

The scan sees what flib reads of a file, and no more: the first 256,000
characters of its text, a PDF's first 20 pages (those read within 5
seconds), a file with no reader for its format when it is 1 MB or smaller,
the names in an archive's list (a compressed tarball when it is 512 MB or
smaller, and the names its first 64 MB inflated reach). A secret further in,
or in a file larger than those limits, is not seen: that file is filed like
any other (its content is still not sent beyond the provider's excerpt). A
PDF or an Office document protected by a password is filed from its name and
metadata, as before, noted "protected by a password: filed from its name;
flib could not look inside": nothing inside it can be read, so nothing inside
it is sent. A read that takes longer than 15 seconds (often a busy Mac) fails
and is tried again on the next runs; if it is still too slow on its last
attempt, the file goes to the review folder. So does a file whose reader
failed on it (a damaged document) and that is not plain text either: it was
never checked, so it waits in review with the reason "flib could not read
this file, so it could not check it for secrets", and nothing of its content
is sent. A file whose reader failed but that is plain text is scanned as raw
text.

A screenshot of a password or an API key counts too: the text
[OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) recognises in an
image goes through the same secret scan before anything is sent. The
interface never lists or acts on a sensitive file, and search counts them
without naming them.

## What flib reads

| Format | What is read |
| --- | --- |
| PDF | the text layer (first 20 pages); for a scanned PDF, the text [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) recognises in its first 3 pages, on your Mac |
| Word, Excel, PowerPoint (`.docx`, `.xlsx`, `.pptx` and their macro versions) | the text; for a workbook, the sheet names and cell text |
| Plain text, Markdown, CSV, JSON, YAML, HTML, subtitles and source code | the text |
| E-mail (`.eml`) | subject, date, sender and recipients (names and domains only), attachment names, and the body (plain text, else the HTML's text) |
| Archives (`.zip`, `.tar.gz` and other tarballs) | the list of names inside; nothing is unpacked |
| Folders and `.app` bundles | the names of up to 100 files inside; an app's name and version |
| Images | the text [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) recognises in them, on your Mac; a photo with little or no text, nothing unless [vision](configuration.md#images-and-scanned-pdfs-vision) is on |
| Anything else (`.doc`, videos, installers...) | nothing: classified from its name and metadata |

At most `provider.max_chars_per_file` characters (4,000 by default) of the
text are sent. A damaged or password-protected file is classified from its
name and metadata too (a damaged one waits in review: see [what the secret
scan covers](#what-the-secret-scan-covers); an old `.doc` renamed `.docx`
counts as damaged). To add a format, see
[adding an extractor](adding-an-extractor.md).

## What the index stores

For each file: its original and current name and path, size, content hash,
category, status, and what the AI wrote about it (a description of 1 to 3
sentences, a few tags, its confidence and why it kept or replaced the name),
plus the journal of moves and corrections behind `flib undo`. Never the
file's content (with [search inside files](#search-inside-files) on, marks of
its words, described below). That description is what `flib search`, `flib inspect` and
the MCP tools show, and what semantic search embeds, so it is kept free of
personal identifiers in two ways:

- The AI is asked to say what a file *is* without copying identifiers from
  it: no phone numbers, e-mail addresses, document, ID or tax numbers, bank
  account or card numbers, payment keys, street addresses, licence plates or
  full names of private individuals (names of organisations, products and
  public figures are fine). The proposed file name follows the same rule.
- Before anything is stored, flib replaces what still looks like one with a
  marker: `(00) 90000-0000` becomes `[phone]`, `user@example.com` becomes
  `[email]`, and CPF, CNPJ, card, IBAN and other long numbers become
  `[id number]`, `[card number]` or `[account number]` (secrets become
  `[secret]`). Dates, amounts, version numbers and years are left alone. In a
  proposed name the identifier is dropped. Names of people and street
  addresses cannot be told apart from other words by a pattern: for those,
  only the instruction to the AI applies.

`privacy.descriptions: verbatim` turns the second step off and stores what
the AI wrote (the instruction stays). Descriptions stored by an earlier
version can be cleaned without asking the AI again, at no cost:
`flib reprocess --scrub-descriptions` (`--simulate` to see which files first).
It also cleans the classification cache, removes the embeddings of the files
it changed (the next run makes them again) and is undone by `flib undo` in
the terminal (the MCP server refuses to undo it); until you undo it, its undo
journal in the index keeps the old text, shown nowhere.
`flib doctor` never includes descriptions or tags.

`flib status`, the menu bar item and the periodic notification name no file,
because the menu bar is visible to anyone looking at your screen and
notifications show on the lock screen.

### Search inside files

Off unless you turn on `search.text.enabled`
([how](daily-use.md#search-inside-files)). With it on, the index keeps no
readable text: it keeps *marks* of the words, which only your Mac can produce.

**What is read.** The text a run already reads to look for secrets (a PDF's
first 20 pages, see [what flib reads](#what-flib-reads)); `flib reindex` reads
the files filed before, up to `search.text.max_pages` pages. All of it on this
Mac, through the same secret scan. Nothing new is sent anywhere: the request
to the AI provider is byte for byte the same with the option on or off (a test
pins it).

**What is kept.** For each page, slide or part of a file, a list of marks, in
no order. A mark is the word, in lower case and without accents, run through
HMAC-SHA256 with a secret key and cut to 8 bytes. The key is 32 random bytes
in your login Keychain (service `file-librarian`, account `text-index-key`):
never in `library.db`, the configuration, a log, a `flib doctor` report or
anything else flib writes. A plural word also gets the mark of its singular,
found by its ending alone (`contratos` -> `contrato`, `ações` -> `ação`), so
either form finds the other. No mark is kept for part of a word, so there is
no prefix search inside files (`contrat` finds nothing there; names and
descriptions still match by prefix). No position, no count, no text. Words
under 3 letters and about 230 of the commonest English and Portuguese words
(the, para, que...) are not kept at all. Text written without spaces between
words (Chinese, Japanese, Thai) is kept as long runs of characters, so it
cannot really be searched. Never indexed: files left in place as sensitive,
names that look like credentials, `never_send`, the patterns in
`search.text.exclude`, the categories in `search.text.exclude_categories`, a
file in which the scan finds a secret, folders, and text read only for the
secret scan.

Besides the marks, the database keeps for each filed file whose text was
looked at: whether it was indexed in full, in part or not at all (with no
reason for a file kept out, so it does not say which file held something like
a secret), how many characters were read, whether they came from text
recognition (OCR), how many pages or slides the file has, which of them have
words (their numbers), and when it was read.

**What a copy of `library.db` alone shows** (a backup, a Time Machine copy, a
copy sent to someone):

- which files and pages had text indexed, when, how many characters, and how
  many marks each page has (about how many different words it holds);
- which pages and files share a mark: the same word, though not which word.
  Two files that mention the same name or number can be linked;
- the commonest words, to someone with a sample of similar documents who
  ranks marks by how many files hold them. Measured on synthetic documents
  (10,000 files, the attacker's sample drawn from the same mix): 9 of the 10
  most frequent marks, and half of the top 100, were within 5 places of their
  word (3 of the 10 and 12 of the 100 exactly);
- that two marks are a plural and its singular: wherever the plural is, its
  singular's mark is too;
- **any word someone managed to plant.** Marks are the same for the same word
  in every file. Someone who can get a file of their choosing into your
  Downloads (a download a page starts by itself, an attachment you save) and
  later gets a copy of `library.db` knows which words that file held: each of
  its pages gives them the marks of those words, and then every other file
  and page holding one of them. A planted page of names, account numbers or
  addresses they guess you have is a way to find which of your files hold
  them, without the key. To keep a kind of file out of the index entirely,
  name it in `search.text.exclude` (or its category in
  `search.text.exclude_categories`).

It does not show the text, the order of words or a word's length; a word that
is neither among the commonest nor planted stays a mark only.

**What `library.db` and the key together show.** Anyone with both can test
whether a given whole word is on a page, so a dictionary of words, names and
numbers finds those of them each page holds, without their order. A word not
in their list (an unusual name, a long number) has to be guessed whole: there
are no partial marks to build it up from, though short or well-known formats
of number can be tried one by one. Having both usually means using your
unlocked Mac account, which can open the files themselves; a Time Machine
backup holds both, the Keychain locked with your login password.

**Removing it.** A file's marks are deleted when it leaves the library (undo,
missing, sensitive, a duplicate) or its content changes, whether or not the
option is still on: when that change is saved, flib zeroes the space they used
and rewrites the marks table without them, then empties the write-ahead log. A
`never_send` or `search.text.exclude` pattern added later takes a file's marks
out at the next run or `flib reindex` with the option on; with it off they
stay until then, or until `--forget-text`. If another
flib is reading the database at that moment (the interface, an MCP client),
the removed marks stay in the database file and its log until a later
checkpoint cleans both. Only `flib reindex
--forget-text` makes sure: it deletes all of it and the key, overwrites what
was freed, rebuilds the database file and empties its write-ahead log, and
says so when another program kept the log from being emptied or the Keychain
could not be changed (then close `flib ui` and MCP clients, unlock the
Keychain, and run it again). Turn `search.text.enabled` off too, or the next
run indexes again. Time Machine copies of `library.db` keep the marks until
those backups expire. Uninstalling removes `library.db`.

`flib inspect` says how much of a file is indexed (pages, characters, when),
never which words; `flib status` and `flib doctor` give counts only. The MCP
server and the interface do not use the text index yet.

## Nothing leaves this Mac

```sh
flib init --local
```

sets flib up so that no file, name or search ever leaves your Mac (it uses
the two models below, never an Ollama cloud model; if you pick one later,
`flib check-config` says it leaves):

| What | Where it runs |
| --- | --- |
| Classifying files | `gemma4:e4b` in [Ollama](https://ollama.com), on this Mac |
| Text in images and scanned PDFs | macOS's own text recognition (on by default) |
| Semantic search | `embeddinggemma` in Ollama, on this Mac |
| The index, logs, undo history | flib's folder, as always |

`flib init --local` checks that Ollama is installed and running. If it is
not, and Homebrew is on this Mac, it offers to install it and then to start
it, each with its own question whose default is no, saying first exactly what
would run:

- `brew install --formula ollama`: Ollama, a separate program not made by
  this project, from Homebrew (remove it with `brew uninstall ollama`);
- `brew services start ollama`: a Homebrew service, so Ollama keeps running
  in the background and starts at every login until `brew services stop
  ollama`. flib does not start it just for the session: the daily run needs
  it later, after the terminal is closed.

It runs only Homebrew's own `brew` (`/opt/homebrew/bin/brew` or
`/usr/local/bin/brew`), lets it write to the terminal itself (so Homebrew
shows its downloads and progress as when you type the command), then waits
up to a minute for Ollama to answer before going on. If you say no, if a
step fails, or if you stop `init` then or at any later question, it says
what is installed or running and how to undo it, and writes no
configuration for the local setup unless it already had. With an existing
configuration, it asks whether to replace it before anything else, so
nothing is installed for a configuration you keep. With `--yes`, or without a terminal to ask
in, it never installs or starts Ollama: it says what to run (`brew install
ollama` and `brew services start ollama`, or the app from
[ollama.com](https://ollama.com/download)) and stops. `--yes` takes the
other defaults, except three it never takes for you: it sends no file to a
remote provider (the trial runs only with a provider on this Mac), schedules
no run and adds no menu bar item, unless you also pass `--schedule` or
`--menu`. Without Homebrew it only
says that. Ollama and the models it downloads are checked by Homebrew and
Ollama, not by flib: the [quarantine and locked hashes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#supply-chain)
cover flib's own Python packages only.

It then offers to download the two models (about 10 GB; it shows the sizes
and asks first, default no), writes the configuration, runs the usual trial on copies of
your recent files, and says what quality to expect. Plain `flib init` offers
the same setup as the provider `local`, and its line in the list says where
Ollama stands: ready, installed but not running, or not installed.

**What quality to expect.** Measured on flib's synthetic test corpus
([quality](quality.md#local-models-92)), `gemma4:e4b` files 92%
of items in a right category in English and 97% in Portuguese, against 99%
and 100% for the hosted default (Claude Haiku), and sends 7 of the 9 items
that need a person to review, against 9 of 9. It keeps descriptive names as
often (and more generic ones too), reads amounts, currencies and due dates as well, and gets
issuers and document dates wrong more often. It does about 20 files a minute
on an M3 Pro, and costs nothing. Expect to correct more at first: `flib
simulate` before the first run, and a look at the review folder.

**Hardware.** An Apple silicon Mac with 16 GB of memory or more, and about
10 GB of disk for the models. The model needs about 9.5 GB once loaded, and
Ollama's figure grows to about 17 GB over a long run before it is unloaded
(10 minutes after the last file); on 16 GB macOS will swap during a large
first run. Of the four models measured, the smaller `qwen3.5:4b` (4 GB) is
less accurate in English (85%) and rarely sends anything to review; the
larger ones are not more accurate enough to pay for being 2.5 to 3 times
slower.

Vision stays off in this setup: on the corpus's images with text it gained
one item in twelve at half the speed. Text recognition reads them instead.

Being local relaxes nothing else: files matching `never_send` still send only
their metadata, and files with credential names or secrets in them are still
never sent at all, even though the model is on your Mac
([Ollama](providers.md#a-local-model-with-ollama-ollama)).

## How your files are kept safe

In plain words, what happens when flib moves a file:

1. **It writes down what it is about to do first.** Every move is recorded in
   the index's journal as *planned* before it happens, and marked *done*
   after. If the Mac crashes or loses power mid-run, the next run finds the
   unfinished entries and either completes them or leaves the file where it
   was; nothing is lost in between.
2. **It never replaces anything.** A destination name that is taken gets the
   next free number (`report (2).pdf`); the rename itself is atomic and
   refuses to replace an existing file. Folders it creates refuse symbolic
   links on the way, so a file can never be led outside your organized folder.
3. **It checks before it undoes.** `flib undo` walks a run's moves backwards,
   checks each file's hash, and skips (and lists) any file you edited since,
   or whose old place is taken now.
4. **Across volumes it copies, verifies, then removes.** On another disk the
   copy is flushed, its SHA-256 compared with the original's, and only then
   is the original removed; if anything differs, the original stays.
5. **What it cannot read, it leaves.** iCloud-only files, files the Mac
   protects while locked, unreadable folders: skipped and listed, never forced.

The details, including every crash case, are in the architecture's
[safety guarantees](architecture.md#safety-guarantees).

## The interface (`flib ui`)

`flib ui` is a web server on your Mac that only you should be able to use, for
as long as you use it. It is built to hold against a web page open in any
browser on the Mac, another machine on the network, other accounts on the same
Mac, other programs listening on loopback, and anything that reads logs, shell
history or the address bar. It cannot hold against a program running as you,
which can already do anything you can. What it does, in plain words:

- **Only this Mac can reach it.** It listens on the loopback address only;
  nothing else on the network can connect. It ends after 10 minutes without
  use (`ui.idle_minutes`), with **End session**, or with Ctrl-C.
- **Each session has an address of its own,**
  `http://flib-<random>.localhost:<port>/`, so other programs listening on
  the Mac never get its cookie, even if a page makes your browser visit them
  (macOS, Safari, Chrome and Firefox resolve `.localhost` names to the Mac
  itself; on a Mac that does not, `flib ui` says so and serves at
  `127.0.0.1`, where they could). Treat that address like the session itself
  while it runs: it is in the address bar and the history, never in a command
  line, and in the terminal only in the `--no-browser` link.
- **The key to the session goes through a file only you can read,** never
  through the command line, where other accounts on the Mac could see it. The
  terminal says "session started" when it is used. If the key is used a second
  time, by anything without your session, `flib ui` ends and warns you.
- **Your searches stay out of your history.** Search and its CSV export go in
  the form, never in the address; Open and Show in Finder send the file's
  number in the index, never a path.
- **Open is for documents only** (PDFs, images, text, modern office
  documents, media): anything that could run a program or go somewhere, such
  as an app, a script, an installer, a web location, a legacy
  `.doc`/`.xls`/`.ppt` or a file set to open with an app of its own, gets only
  Show in Finder.
- **Nothing is loaded from the internet.** It uses only Python's standard
  library and files shipped with flib, and the pages work without JavaScript.
  Every change goes through the same code, lock and journal as the command
  line, so `flib undo` reverts it too.

`--no-browser` prints the key itself, in a link: it stays in the terminal's
scrollback and, once opened, in the browser's history, and anyone who can see
your screen or that scrollback could use it before you do. It works only
once, and a second use ends the server, but prefer the default unless the
browser cannot be opened for you. [Architecture](architecture.md#the-interface-flib-ui)
has the details, with the threat model as a table of each threat, its defence
and the test that proves it: origin and CSRF checks, the content security
policy, request limits, what each page reads.

## Bug reports without your data

`flib doctor` writes a report for an issue with the API key left out entirely
and file names, folders, e-mail addresses, URLs and anything that looks like a
secret replaced. Read it before you attach it: redaction is careful, not
infallible. [Troubleshooting](troubleshooting.md#the-doctor-report) lists
exactly what is redacted.
