# Providers

`provider.name` picks who classifies: an AI, or none
([`by-type`](#no-ai-by-type) sorts files by their extension). Every AI gets the
same prompt and the same validation: a category outside your list fails the
file.
[Privacy and safety](privacy.md#what-leaves-your-mac) says what each one
receives.

| Provider | Runs | Key | Cost | Reads images | Reads scanned PDFs |
| --- | --- | --- | --- | --- | --- |
| `anthropic` (default) | Anthropic's API | API key | per token, capped | with vision | with vision |
| `claude-code` | your Claude subscription, through `claude` | none | your plan's usage | no | no |
| `ollama` | a model on this Mac | none | nothing | with `provider.vision` | no |
| `openai-compat` | any OpenAI-compatible server | optional | per token, at the prices you give | with `provider.vision` | no |
| `by-type` | no AI: a table of extensions | none | nothing | no | no |

## Anthropic (`anthropic`, the default)

```yaml
provider:
  name: anthropic
  model: claude-haiku-5-5    # fast and cheap; claude-sonnet-5-5 or claude-opus-5-5 for harder files
```

`provider.api_key_source: auto` (the default) takes the key from the first
place it finds one:

1. `ANTHROPIC_API_KEY` in the environment;
2. the macOS Keychain (`flib key set`; `flib key status` shows which is used);
3. the `.env` file named by `provider.env_file`, if you set one.

Scheduled runs don't see your shell's environment, so the Keychain is the
easiest choice for them. `api_key_source: environment`, `keychain` or
`env_file` uses only one place. The key never goes in the configuration file.
Each provider keeps its own key: `flib key set --provider openai-compat`
stores a separate Keychain entry, so it never replaces the Anthropic one.

## Your Claude subscription (`claude-code`)

If you already use Claude Code, flib can classify through it instead of the
API, with no API key:

```yaml
provider:
  name: claude-code
  model: haiku               # any name `claude --model` takes: haiku, sonnet, claude-sonnet-5-5...
```

`flib check-config` shows which `claude` it found and whether it is logged in
(if not, run `claude` once and sign in with `/login`). Each file is one
`claude -p` call with every tool, MCP server, hook, skill and CLAUDE.md turned
off, in an empty temporary folder, with a structured-output schema; only the
same prompt the `anthropic` provider sends leaves your Mac. `ANTHROPIC_API_KEY`
and other secrets in your environment are not passed to it.

- It uses your subscription's usage limits; reaching one stops the run, and
  the rest waits for the next one.
- Each file starts a `claude` process: a few seconds per file.
- `limits.max_cost_usd_per_run` applies to the cost Claude Code reports, an
  estimate at API list prices: nothing is charged per call, but it caps how
  much of your plan a run uses.
- Text only: `vision.enabled` has no effect. Scans and screenshots are
  classified from the text [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr)
  recognises on your Mac, photos from their metadata.
- Scheduled runs have a minimal `PATH`; flib also looks in the usual install
  folders, and `flib schedule` tells you to set `provider.command` when
  `claude` is elsewhere.

## A local model with Ollama (`ollama`)

With [Ollama](https://ollama.com) running on your Mac, files are classified by
a model on your own machine: nothing leaves it, no key, no bill. The exception
is Ollama's cloud models (`:cloud` or `-cloud`, or a copy of one under another
name): Ollama sends their requests to ollama.com, so flib treats them as
remote: `flib check-config`, `flib doctor`, `flib simulate` and the Settings
page say `fully local: no`, and `flib simulate` asks before sending, as for
any remote provider. So does a `base_url` on another machine.

```yaml
provider:
  name: ollama
  model: gemma4:e4b          # any model you have pulled: `ollama pull gemma4:e4b`
  # base_url: http://127.0.0.1:11434/v1   # the default
  # timeout_seconds: 300     # the default for ollama: the first file also loads the model
```

`flib init --local` sets this up for you, with the model measured best on a
16 GB Mac ([Nothing leaves this Mac](privacy.md#nothing-leaves-this-mac)). `flib
check-config` asks Ollama for its model list (no file content is sent) and
tells you if it is not running (`ollama serve`) or the model is not pulled.
Local models make more mistakes than Claude, and send too little to review:
try `flib simulate` first.

flib uses Ollama's own API (`/api/chat`), which takes what small models need:
a context sized to the request, temperature 0, thinking off, and the JSON
schema where the model supports it (else in the instructions). Near-valid JSON
is repaired, and a category outside the list is asked for once more.

Being local only means requests are not spaced by
`provider.requests_per_minute` and skip any HTTP proxy; nothing else is
relaxed ([Nothing leaves this Mac](privacy.md#nothing-leaves-this-mac)). A
`base_url` on another machine is treated as remote, and `flib check-config`
warns that file content leaves your Mac.

## Any OpenAI-compatible API (`openai-compat`)

Any server that speaks the OpenAI Chat Completions API works: OpenAI,
OpenRouter, Groq, vLLM, LM Studio, llama.cpp's server and others.

```yaml
provider:
  name: openai-compat
  base_url: https://api.openai.com/v1   # required: the part before /chat/completions
  model: gpt-5-mini
  price_input_per_mtok: 0.25            # US$ per million tokens, from your provider's price list
  price_output_per_mtok: 2.00
  # api_key_env: OPENAI_API_KEY         # default: FLIB_OPENAI_COMPAT_API_KEY
  # vision: true                        # the model reads images (also needs vision.enabled)
```

- **Key:** optional (a local server usually needs none). It comes from the
  environment variable `FLIB_OPENAI_COMPAT_API_KEY`, or the one
  `provider.api_key_env` names, then the Keychain (`flib key set --provider
  openai-compat`), then `provider.env_file`. `OPENAI_API_KEY` is not read
  unless you name it in `api_key_env`, so a key you set for other tools never
  goes to a server you did not pair it with.
- **Cost:** flib cannot know your server's prices. With
  `price_input_per_mtok` and `price_output_per_mtok` left at 0, every file
  counts as free and **`limits.max_cost_usd_per_run` cannot stop a run**;
  `flib check-config` warns about it for a remote server, and the run's cost
  is shown and recorded as unknown (a server on this Mac counts as free).
  `limits.max_files_per_run` still caps how many files a run sends.
- **Answers:** structured output with a JSON schema; a server that rejects it
  gets plain JSON mode for the rest of the run.
- **Images:** sent only with `provider.vision: true` and `vision.enabled`.
  Scanned PDFs are never sent to this provider; they are classified from the
  text [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) recognises on your Mac.
- **Where data goes:** only to `base_url`. Redirects are refused, user names
  or passwords in the URL are rejected (use the Keychain), and `flib
  check-config` warns about `http://` to another machine. The API key is
  never sent over plain `http://` to another machine: such a request is
  refused before anything leaves, unless you set
  `provider.allow_key_over_http: true` (`search.semantic.allow_key_over_http`
  for the embeddings key). Only `localhost` itself and loopback addresses count
  as this Mac; another `.localhost` name is treated as a remote server.

## No AI (`by-type`)

A tidy folder with no AI, no key and no account: each file goes to the folder
of its type, decided from its extension alone, and keeps its name. Nothing
leaves your Mac and nothing is billed.

```sh
flib init --by-type        # or answer `by-type` when `flib init` asks
```

```yaml
provider:
  name: by-type              # no model
```

| Category (English, Portuguese) | Extensions, among others |
| --- | --- |
| Documents, Documentos | `pdf` `docx` `odt` `pages` `rtf` `txt` `md` `epub` `eml` |
| Spreadsheets, Planilhas | `xlsx` `xls` `ods` `numbers` `csv` `tsv` |
| Presentations, Apresentações | `pptx` `ppt` `odp` `key` |
| Images, Imagens | `jpg` `png` `heic` `gif` `webp` `svg` `psd` `dng` |
| Video, Vídeos | `mp4` `mov` `mkv` `webm` `avi` `srt` |
| Audio, Áudio | `mp3` `m4a` `wav` `flac` `aac` `ogg` |
| Archives, Arquivos compactados | `zip` `rar` `7z` `tar` `gz` `tgz` |
| Installers, Instaladores | `dmg` `pkg` `app` `iso` `exe` |
| Code and data, Código e dados | `py` `js` `sh` `html` `json` `xml` `yaml` `sqlite` |
| Other, Outros | anything else |

- Only the last extension counts, in any case: `backup.tar.gz` is an archive.
  A file with no extension, a dotfile and a plain folder go to `Other`; an
  application or a document that macOS shows as one item goes by its extension.
  A `.key` file that is not a Keynote document (a private key, say), or one
  that matches `never_send` and so is not opened, goes to `Other`.
- The categories are found by their names, in either language, accents and case
  aside. A type with no category of its own goes to `Other` (video and audio to
  `Video and audio`, if there is one). With no `Other` or `Outros` either, the
  file waits in review, never in some other category, and Review offers to add
  the one it needs. `flib check-config` and the Settings page say what is missing.
- Names are always kept: `rename: true` and `name: content` on an input do
  nothing here, and `flib check-config` says so.
- Everything else works as with an AI: automatic runs, layouts, inputs with a
  fixed category, duplicates, `flib fix`, `flib undo` and search by name. There
  is no description, so search finds a file by its name and category, and by its
  text with [search inside files](privacy.md#search-inside-files) on.
  A file with no description gets no
  [Spotlight comment](configuration.md#spotlight-comments) either; one an AI
  described earlier has both.
- Files that look like secrets stay where they are, a screenshot of a password
  included: the text in images and scanned PDFs is recognised on your Mac for
  this check (and for search inside files, when on). A file flib could not read,
  so could not check, goes to review.

### Moving up to an AI

For names that say what a file is and categories finer than its type:

1. Choose an AI on the Settings page of `flib ui`, or change `provider.name`
   and `provider.model` in the configuration file.
2. Add the categories you want (`Contracts`, `Manuals`...) beside the types'.
   Keep those: a removed one has to be
   [migrated](guide.md#renaming-or-removing-a-category) first.
3. `flib reprocess --simulate --rename` shows the cost, asks before it sends
   anything, then shows the new names and folders. `flib reprocess --rename`
   applies them; without `--rename`, files only get their category and
   description.

New files go to the AI from the next run on. `flib reprocess` is a run by hand:
`limits.max_cost_usd_per_run` caps it, and what is left over is done by running
it again; the daily cap is for automatic runs. What you corrected by hand stays
as you left it, and `flib undo` reverts the whole step.

Files of an input with a fixed `category` are left out, as always. So those an
input with [`name: content`](guide.md#naming-files-by-what-they-show) took in
while on `by-type` keep their names, also with `--rename`: only the files it takes
in from then on are named by the AI.

## Costs and caps

Costs are estimates, recorded per run (`flib run`, `flib reprocess`; a `flib
fix` costs nothing). Each run's log ends with its estimated provider cost, and
`flib status` shows the last run's and this month's.

| Cap | Default | What it does |
| --- | --- | --- |
| `limits.max_cost_usd_per_run` | `1.00` | Estimated cost cap per run; the rest waits for the next run (`null` = no cap) |
| `limits.max_cost_usd_per_day` | 3 × the per-run cap | Cost cap for the day's automatic runs (daily and watch); runs by hand are not limited by it (`null` = no cap) |
| `limits.max_files_per_run` | `200` | Files sent per run |
| `limits.max_files_per_day` | 5 × `max_files_per_run` | For a remote provider without prices only: items the day's automatic runs may see (`null` = no limit) |

A run whose provider prices flib does not know (an `openai-compat` server
without `price_input_per_mtok`/`price_output_per_mtok`) has no recorded cost
rather than a cost of zero; `flib status` and the MCP tool `get_stats` count
those runs apart. Duplicates and files of an input with a fixed category are
never sent, so they cost nothing, unless that input names its files by what
they show (`name: content`: one call per file with text, or an image with
vision on).

On the default model a photo or screenshot costs about US$0.0005 with vision
on and a three-page scan about US$0.001, so roughly 2,000 photos fit in the
default US$1 cap; [the guide](guide.md#what-vision-costs) shows the estimate.

## Measuring quality

`flib eval` runs a synthetic corpus of 160 downloads through the real pipeline
with any provider, without touching your configuration or library, and
reports category accuracy, the review rate, how often descriptive names are
kept, speed and cost. [Measuring quality](quality.md) has the baselines.

To add a provider, see [adding a provider](adding-a-provider.md).
