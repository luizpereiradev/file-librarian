# Privacy and safety

flib reads your personal files every day, unattended. This page says what it
reads, what leaves your Mac and to whom, what never does, and how it keeps
your files safe. The [architecture](architecture.md) has the full design.

## How your files are kept safe

**The AI only decides; deterministic code moves files.** The model returns
data (a category, a name, a description), never a path it can act on. A
category outside your list, a malformed answer or a low confidence never
becomes an action: the file goes to review.

- **Nothing is deleted and nothing is overwritten.** A taken name gets the
  next free number, and the rename itself refuses to replace a file. Folders
  flib creates refuse symbolic links on the way, so a file is never led
  outside your organized folder. The one removal: on another volume the item
  is copied, the copy's SHA-256 checked against the original's, and only then
  is the original removed (extended attributes such as the download origin
  and Finder tags, permissions and dates go with it); if anything differs, the
  original stays. exFAT and FAT drives cannot rename without replacing, so
  flib moves nothing onto them.
- **It writes down what it will do first.** Every move is journaled as
  *planned* before it happens and *done* after; after a crash or power loss,
  the next run completes it or leaves the file where it was.
- **Every run can be undone.** `flib undo` walks a run's moves backwards,
  checks each file's hash, and skips (and lists) files you edited or moved
  since, or whose old place is taken.
- **No other account can steer flib into your folders.** An input reached
  through a folder another account owns or can change is not read, and an
  undo puts an item back only into the very folder it came from, through a
  descriptor of it, also across volumes. On a drive that keeps no owners (FAT,
  exFAT, NTFS, or a volume set to ignore ownership) every folder looks like
  yours, so this check does not apply there and a swapped folder on such a
  drive is not detected: any account on this Mac can change what is on it
  ([details](configuration.md#more-than-one-inbox)).
- **What it cannot read, it leaves.** Nothing is downloaded from iCloud:
  cloud-only files, and folders with any inside, are skipped and listed until
  you download them; `flib reconcile` and `flib inspect` do not read them, and
  `flib undo` and `flib fix` leave a filed one where it is, asking you to
  download it in Finder. Files the Mac protects while locked and unreadable
  folders are skipped and listed too.
- **Secrets stay put.** Files with credential names or secrets in their
  content are never sent to the AI and never moved; `never_send` patterns
  send only metadata. The scan reads [what flib reads of a
  file](#what-the-secret-scan-covers); a file it could not read at all goes
  to review instead of being filed.

## What leaves your Mac

The index, the logs and the `flib doctor` report stay on your Mac. What
leaves it depends on the provider and on two optional features. With
[`by-type`](providers.md#no-ai-by-type) there is no AI: files are sorted by their
extension, on this Mac, and nothing is sent to sort them. Only semantic search
sends anything then, if you turn it on with a server elsewhere.

**For each file classified**, an AI provider receives:

- its name, extension, size, download date and the address it came from,
  without the part after `?` or `#` or a user name, and with anything in the
  path that looks like a token or an identifier replaced (`[token]`,
  `[email]`, `[id number]`...), even a whole path segment or one
  percent-encoded twice: a presigned link is a key to the file itself. For a
  file-sharing site (Dropbox, Box, Google Drive, OneDrive, WeTransfer,
  iCloud…), and for a file matching `never_send`, only the site
  (`https://bank.example`);
- at most `provider.max_chars_per_file` characters of its text (4,000 by
  default), or for a folder, the names of up to 100 files inside it. An
  e-mail's text starts with its subject, date, the names of senders and
  recipients and the domains of their addresses (never the part before the
  `@`) and its attachments' names, then the body as it is;
- for an image or a PDF with no text layer, the text
  [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) recognised in
  it on your Mac, scanned for secrets first;
- for an image whose text was recognised, its size in pixels, how many lines
  of text it has and how much of it they cover;
- only with `vision.enabled` (off by default): for an image, the image
  itself, shrunk to `vision.max_image_px` and stripped of its metadata,
  unless OCR found it to be a page of text (then the text alone goes); for a
  PDF with no text layer, its first `vision.max_pdf_pages` pages, when OCR
  found little or no text. Secret detection reads text, not pixels, so what
  OCR could not read goes as it is. Keep such files out with `never_send`;
- your most recent category corrections (at most `provider.max_examples`):
  for each, file or folder, its extension, and the category before and after.
  Never a description, a name or anything else from the file or the AI (a
  file must not be able to write the instructions later files are classified
  under), and never from `never_send` or sensitive files.

Files of an input with a fixed `category` are not sent at all, unless that
input names them by what they show
([`name: content`](guide.md#naming-files-by-what-they-show)): then each one with
recognised text, or an image the provider reads with vision on, is sent as
above to be named, its category staying the input's.

**Where it goes, by provider:**

| Provider | Receives the above | Images (vision on) | Scanned PDF pages (vision on) |
| --- | --- | --- | --- |
| `anthropic` | Anthropic's API | yes | yes |
| `claude-code` | Anthropic, through the `claude` CLI (the text through its input and a file only you can read, never its command line, which other accounts on the Mac can see) | never | never |
| `openai-compat` | the server at `provider.base_url` | only with `provider.vision: true` | never |
| `ollama` | the model on this Mac (nothing leaves it), unless `base_url` points elsewhere or the model is an Ollama cloud model (`gpt-oss:120b-cloud`, `…:cloud`): Ollama sends those to ollama.com | only with `provider.vision: true` | never |
| `by-type` | nobody: no AI, no connection to sort files | never | never |

**With every request**, the software making it names itself in its headers:
`User-Agent: file-librarian/<version>` to `openai-compat`, `ollama` and the
embeddings server; for `anthropic`, the Anthropic SDK's `User-Agent` and
`X-Stainless-*` headers (language, SDK version, operating system, processor
architecture, Python implementation and version, retry count); for
`claude-code`, whatever the `claude` CLI sends. None holds your name, a path
or file content.

Text recognition (OCR) never leaves your Mac: macOS reads the text locally,
and only that text goes on, as above.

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
- **Credential names or secrets in the content:** nothing at all is sent,
  the file stays where it is, and the index records only that it is
  sensitive, and why.
    - **Names.** Credential files (`id_rsa`, `*.pem`, `.env`,
      `client_secret_<id>.json`, `token.json`, `secrets.json`/`.yaml`,
      `kubeconfig`, `*.tfstate`, `*.tfvars`...), and names that say they hold
      passwords or recovery material, as whole words in any case:
      `password(s)`, `passwd`, `2fa`, `senha(s)`, `contraseña(s)`,
      `mot(s) de passe`, `Passwort`/`Passwörter`, `recovery code(s)`,
      `backup code(s)`, `seed phrase`, `private key`, `recovery key`,
      `bitwarden export`, `logins.csv`, `client secret(s)`, `api key(s)`,
      `access token`, `refresh token`, `secret key`. Not caught:
      `1Password-8.10.dmg`, a hexadecimal name with `2fa` inside, and
      installers (`.dmg`, `.pkg`, `.app`…) by name alone.
    - **Inside folders, archives and e-mails.** A folder counts by its own
      name and up to 100,000 names inside (not only the 100 that would be
      sent); an archive by up to 100,000 names in its list, and a compressed
      tarball by those its first 64 MB inflated reach; an e-mail by its
      attachments' names. A `.zip` holding `id_rsa` stays put like the folder
      would. An archive inside an archive is not opened.
    - **Passwords in the text.** `password: …`, `Gmail password: …`,
      `senha do banco: …`, `contraseña: …`, `Passwort = …`,
      `mot de passe : …`, `pwd = …`, `pass: …` or `PIN: 1234` count when what
      follows looks like a password (one word with a digit or a symbol, not a
      path, a link, code or a row of `*`) or is four to eight digits. The
      words count anywhere on a line (`User: maria  Password: …`), with up to
      three words before the `:`; `pass` and `PIN` only at the start of a line
      (a boarding pass is not a password), and never `PWD=`. A line about a
      password, with a date or a number after the `:` (`Password expires:
      2026-12-01`, `Password length: 12345678`), does not count, nor does a
      whole date or ISO timestamp (`Senha: 2026-12-01`, `Password changed:
      2026-12-01T14:02:00Z`); any other value does (`Senha: 19850312`). A
      value of letters only (`senha: abcdefgh`) is not caught, so prose is
      not; only `password`/`passwd` as a key at the start of a line take any
      value of eight characters or more. A secret under a quoted key (`"client_secret":
      "…"`) is found anywhere, even in one long line of JSON.
    - **A false alarm** ("password reset guide.pdf") stays in place too:
      rename it, or list it in `sensitive.allow_names`, and the next run looks
      at it like any file (a secret in the content keeps it sensitive
      whatever its name).
    - `flib status --sensitive` lists every file left in place and why, in
      your terminal only (never in `flib doctor`, a notification or the MCP
      server), and any copy of one waiting unfiled in an input: flib leaves
      such a copy where it is, and never sets a file with a credential-like
      name aside as a duplicate.
- **Files filed before a rule existed.** These rules grow between versions,
  and nothing re-reads the library by itself after an upgrade. `flib
  reprocess` reads every library file it looks at again: one that today's
  rules call sensitive is not sent, stays where it is, and is marked sensitive
  from then on, so search and the MCP server stop listing it (`--simulate`
  changes nothing). `flib status` says when files were filed under older
  rules, until a reprocess of the whole library reads every file (an
  iCloud-only, locked, changed or missing file keeps the note). To the MCP
  server a sensitive file is not in the index at all.

### What the secret scan covers { #what-the-secret-scan-covers }

The scan sees what flib reads of a file, and no more: the first 256,000
characters of its text, a PDF's first 20 pages (those read within 5
seconds), a file with no reader for its format when it is 1 MB or smaller,
the names in an archive's list (a compressed tarball when it is 512 MB or
smaller, and the names its first 64 MB inflated reach). A secret further in,
or in a file larger than those limits, is not seen: that file is filed like
any other (its content is still not sent beyond the provider's excerpt). A
PDF or an Office document protected by a password is filed from its name and
metadata, noted "protected by a password: filed from its name;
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

`privacy.descriptions: verbatim` turns the second step off (the instruction
stays). `flib reprocess --scrub-descriptions` cleans stored descriptions
without the AI ([how](guide.md#cleaning-stored-descriptions)), the
classification cache and embeddings included; until you undo it (in the
terminal only), its undo journal keeps the old text, shown nowhere.
`flib doctor` never includes descriptions or tags.

The description is also written on the filed file itself, as its
[Spotlight comment](configuration.md#spotlight-comments), so it goes with the
file when you copy, AirDrop or archive it; `spotlight.comment: false` turns
that off. `flib reprocess --scrub-descriptions` scrubs those comments too,
and the copy of each one recorded with the move that wrote it.

`flib status`, the menu bar item and the periodic notification name no file,
because the menu bar is visible to anyone looking at your screen and
notifications show on the lock screen.

### Search inside files

Off unless you turn on `search.text.enabled`
([how](daily-use.md#search-inside-files)). With it on, the index keeps no
readable text: it keeps *marks* of the words, which only your Mac can produce.

**What is read.** The text a run already reads for the secret scan (a PDF's
first 20 pages, see [what flib reads](#what-flib-reads)); `flib reindex` reads
files filed before, up to `search.text.max_pages` pages. All on this Mac,
through the same secret scan. Nothing new is sent anywhere: the request to
the AI provider is byte for byte the same with the option on or off (a test
pins it).

**What is kept.** For each page, slide or part of a file, a list of marks, in
no order. A mark is the word, in lower case and without accents, run through
HMAC-SHA256 with a secret key and cut to 8 bytes. The key is 32 random bytes
in your login Keychain (service `file-librarian`, account `text-index-key`):
never in `library.db`, the configuration, a log, a `flib doctor` report or
anything else flib writes. A plural also gets the mark of its singular, found
by its ending alone (`contratos` -> `contrato`, `ações` -> `ação`). No mark
for part of a word, no position, no count, no text. Words under 3 letters and
about 230 of the commonest English and Portuguese words are not kept; text
without spaces between words (Chinese, Japanese, Thai) is kept as long runs of
characters ([how search matches](daily-use.md#search-inside-files)). Never
indexed: files left in place as sensitive,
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
numbers finds those each page holds, without their order. A word not in their
list (an unusual name, a long number) has to be guessed whole, though short or
well-known number formats can be tried one by one. Having both usually means
using your unlocked Mac account, which can open the files themselves; a Time
Machine backup holds both, the Keychain locked with your login password.

**Removing it.**

- A file's marks are deleted when it leaves the library (undo, missing,
  sensitive, a duplicate) or its content changes, whether or not the option is
  still on: flib zeroes the space they used, rewrites the marks table without
  them, and empties the write-ahead log. If another flib is reading the
  database then (the interface, an MCP client), the removed marks stay in the
  database file and its log until a later checkpoint cleans both.
- A `never_send` or `search.text.exclude` pattern added later takes a file's
  marks out at the next run or `flib reindex` with the option on; with it off
  they stay until then, or until `--forget-text`.
- Only `flib reindex --forget-text` makes sure: it deletes all of it and the
  key, overwrites what was freed, rebuilds the database file and empties its
  write-ahead log, and says so when another program kept the log from being
  emptied or the Keychain could not be changed (then close `flib ui` and MCP
  clients, unlock the Keychain, and run it again). Turn `search.text.enabled`
  off too, or the next run indexes again. A `flib ui` running meanwhile drops
  its copy of the key in memory at its next search, or when it ends.
- Time Machine copies of `library.db` keep the marks until those backups
  expire. Uninstalling flib leaves `library.db` in
  `~/Library/Application Support/file-librarian`; deleting that folder
  removes it.

`flib inspect` says how much of a file is indexed (pages, characters, when),
never which words; `flib status` and `flib doctor` give counts only. The
interface's Search page matches with it as `flib search` does and shows only
where a file matched (a page number, never its text); it reads the key while
the Keychain is unlocked, never makes one, and keeps it in memory until the
session ends (or a search finds the option off or the index forgotten). The
MCP server does not use the text index.

## Nothing leaves this Mac

```sh
flib init --local
```

sets flib up so that no file, name or search ever leaves your Mac:

| What | Where it runs |
| --- | --- |
| Classifying files | `gemma4:e4b` in [Ollama](https://ollama.com), on this Mac |
| Text in images and scanned PDFs | macOS's own text recognition (on by default) |
| Semantic search | `embeddinggemma` in Ollama, on this Mac |
| The index, logs, undo history | flib's folder, as always |

It never uses an Ollama cloud model (if you pick one later, `flib
check-config` says it leaves). If Ollama is not installed or running and
Homebrew is on this Mac, it offers, each with its own question whose default
is no and saying first what would run:

- `brew install --formula ollama`: Ollama, a separate program not made by
  this project (remove it with `brew uninstall ollama`);
- `brew services start ollama`: a Homebrew service, so Ollama keeps running in
  the background and starts at every login until `brew services stop ollama`
  (the daily run needs it after the terminal is closed).

With an existing configuration it first asks whether to replace it, so
nothing is installed for a configuration you keep. It runs only Homebrew's own
`brew` (`/opt/homebrew/bin/brew` or `/usr/local/bin/brew`, never one found on
`PATH`), then waits up to a minute for Ollama to answer. If you say no, a step fails or you stop `init`, it says what is
installed or running and how to undo it, and writes no new configuration for the
local setup. With `--yes`, or without a terminal, it never installs or starts
Ollama: it says what to run and stops. It then offers to download the two
models (about 10 GB; default no), writes the configuration and runs the usual
trial. Ollama and its models are checked by Homebrew and Ollama, not by flib:
the [quarantine and locked hashes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#supply-chain)
cover flib's own Python packages only.

**What to expect.** On flib's synthetic test corpus
([quality](quality.md#local-models-92)), `gemma4:e4b` files 92% of items in a
right category in English and 97% in Portuguese, against 99% and 100% for the
hosted default, and sends 7 of the 9 items that need a person to review,
against 9 of 9; it gets issuers and document dates wrong more often. About 20
files a minute on an M3 Pro, at no cost. Expect to correct more at first:
`flib simulate` before the first run, and a look at the review folder.

**Hardware.** Apple silicon with 16 GB of memory or more, and about 10 GB of
disk. The model needs about 9.5 GB once loaded, growing to about 17 GB over a
long run; on 16 GB macOS will swap during a large first run. Vision stays off
in this setup; text recognition reads images instead.

Being local relaxes nothing else: files matching `never_send` still send only
their metadata, and files with credential names or secrets are still never
sent at all ([Ollama](providers.md#a-local-model-with-ollama-ollama)).

## The interface (`flib ui`)

`flib ui` is a web server on your Mac that only you should be able to use, for
as long as you use it. It is built to hold against a web page open in any
browser on the Mac, another machine on the network, other accounts on the Mac,
other programs listening on loopback, and anything that reads logs, shell
history or the address bar; not against a program running as you, which can
already do anything you can.

- **Only this Mac can reach it**, on the loopback address. It ends after 10
  minutes without use, with **End session**, or with Ctrl-C.
- **Each session has an address of its own**,
  `http://flib-<random>.localhost:<port>/`, so other programs listening on the
  Mac never get its cookie, even if a page makes your browser visit them. On a
  Mac that does not resolve `.localhost` names to itself, `flib ui` says so
  and serves at `127.0.0.1`, where they could. Treat that address like the
  session while it runs: it is in the address bar and the history, never on a
  command line, and in the terminal only in the `--no-browser` link.
- **The key to the session goes through a file only you can read**, never the
  command line, which other accounts can see. The terminal says "session
  started" when it is used; a second use, by anything without your session,
  ends `flib ui` with a warning.
- **Your searches stay out of your history**: they go in the form, never the
  address; Open and Show in Finder send the file's number in the index, never
  a path.
- **Open is for documents only.** An app, a script, an installer, a web
  location, a legacy `.doc`/`.xls`/`.ppt` or a file set to open with an app of
  its own gets only Show in Finder.
- **Nothing is loaded from the internet**: Python's standard library and files
  shipped with flib only.
- **Organize now asks first.** With a provider that is not on this Mac, it
  says where each new file goes and what goes with it, and sends nothing until
  you press **Send and organize**. The page cannot choose other folders,
  another provider or other limits: the run uses your saved settings.

`--no-browser` prints the key itself, in a link: it stays in the terminal's
scrollback and the browser's history, and anyone who sees your screen or that
scrollback could use it first. It works once, and a second use ends the
server, but prefer the default. The threat model, defence by defence, is in
the [architecture](architecture.md#the-interface-flib-ui).

## Bug reports without your data

`flib doctor` leaves the API key out entirely and replaces file names,
folders, e-mail addresses, URLs and anything that looks like a secret. Read it
before you attach it: redaction is careful, not infallible.
[Troubleshooting](troubleshooting.md#the-doctor-report) lists what is
redacted.
