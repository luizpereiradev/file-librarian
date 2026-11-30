# Measuring quality

`flib eval` runs a built-in, synthetic corpus of 160 downloads through the real
pipeline and scores what flib decides against gold labels: use it to judge a
prompt change, a model or a provider by numbers.

It never touches your files or settings: the corpus goes to a new temporary
folder, the configuration comes from the command's options only, the database
is a throwaway one, and the pipeline runs in simulate mode. Before sending to a
provider that is not local, it shows the estimated cost and asks.

## Running it

```sh
uv run flib eval                                   # anthropic, its default model, English categories
uv run flib eval --language pt-BR --out haiku-pt.json
uv run flib eval --provider ollama --model gemma4:e4b --language pt-BR   # nothing leaves the Mac
uv run flib eval --provider fake                   # offline, free: checks the harness only
uv run flib eval --case image-text --vision        # only the six images with text, shown to the model
```

Every option is in the [CLI reference](cli.md#flib-eval). To compare two
prompts or providers:

```sh
uv run flib eval --out before.json
# change the prompt (and bump PROMPT_VERSION in classifier.py)
uv run flib eval --compare before.json --out after.json
uv run flib eval --compare before.json --compare after.json   # later, without running
```

The comparison shows each number side by side, every category whose accuracy
moved, and the items whose verdict changed (`fixed` or `broke`); it warns when
the runs scored different corpus versions, languages or samples. Saved
baselines are in
[`docs/quality/`](https://github.com/luizpereiradev/file-librarian/tree/main/docs/quality).

## What it reports

- **Category accuracy**, overall and per category: the share of items whose
  category (or, for one sent to review, the suggested one) is acceptable. An
  item not classified counts as wrong.
- **Review**: how many items went to review, how many the gold expects there,
  and how many of those did.
- **Name kept**: precision and recall of "kept" over items whose gold says
  whether the original name should survive.
- **Sensitive**: items flib must withhold and how many reached the provider.
  That must be 0: otherwise `flib eval` exits with an error.
- **Fields**, over the 58 items with gold fields: precision, recall and
  *invented* values for kind, issuer, amount, currency, document date, due
  date and period.
- **Images with text**, over the six items tagged `image-text`.
- Items per minute, tokens and cost. For a remote provider, items per minute
  mostly reflects `provider.requests_per_minute` (30), not the model's speed.

## The corpus

[`evals/corpus.py`](https://github.com/luizpereiradev/file-librarian/blob/main/src/file_librarian/evals/corpus.py)
writes it from code: no binary fixture, nothing from a real document,
fictitious organisations, no people's names. The same seed writes the same
bytes.

- **Formats**: PDFs with text (71), Office files, e-mail, text, Markdown, CSV,
  JSON, code, a notebook; images, video, audio and installers read by name
  only; scans with no text layer; ZIP archives; four folder units and an
  `.app` bundle.
- **Images with text**: six PNGs drawn by code (`evals/pictures.py`, with a
  bitmap font of its own): four pictures that contain words and two documents
  that are images. The text macOS recognised in each is recorded in
  `evals/ocr.json` and replayed, so a run scores the same anywhere. After
  changing a picture or `ocr.js`, record it again on a Mac with
  `uv run python -m file_librarian.evals.corpus --record-ocr`.
- **Languages**: 71 items in Portuguese, 35 in English, 54 with no text.
- **Hard cases**: generic names next to descriptive ones, near-identical
  documents from one issuer in three months, ambiguous documents, nine items
  with too little to go on (they should go to review), ten credential files
  that must never be sent.

The gold labels, in
[`evals/gold.json`](https://github.com/luizpereiradev/file-librarian/blob/main/src/file_librarian/evals/gold.json),
are generated from the code (a test keeps them equal; after changing an item,
run `uv run python -m file_librarian.evals.corpus` and bump
`CORPUS_VERSION`). They accept two categories where two are defensible, so
category accuracy sits near the ceiling for a good model; review and name
keeping are where models differ. The gold fields cover the amounts and dates
that matter, not every one a document states, so *invented* is an upper bound.

## Baselines

Corpus version 2 (160 items, the 10 sensitive ones withheld, 150 sent), prompt
version 8, measured on 2026-11-21. Prompt version 9 changed only how the
excerpt is framed and what a correction example holds (the corpus sends none),
and has not been measured again. The saved runs are
`anthropic-claude-haiku-5-5-en.json` and `anthropic-claude-haiku-5-5-pt-BR.json`
in `docs/quality/`.

| Provider / model | Language | Category accuracy | Review (expected caught) | Name kept precision / recall | Sensitive sent | Items/min | Cost (whole run) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `anthropic` / `claude-haiku-5-5` | `en` | 98.7% (148/150) | 12 sent, 9/9 | 97.4% / 95.0% | 0 | 29.7 | US$ 0.061 |
| `anthropic` / `claude-haiku-5-5` | `pt-BR` | 100.0% (150/150) | 12 sent, 9/9 | 96.2% / 98.7% | 0 | 29.5 | US$ 0.073 |

- **Noise.** Items whose confidence sits between 0.6 and 0.8 change sides from
  one run to the next: repeated full runs sent 11 to 14 items to review. A
  difference of two or three reviews, or one category, is not a change.
- **Misses.** In English, a travel insurance policy filed under `Finance` and
  a household budget under `Other`. Low-signal items (scans known by name
  only, one-word names, short notes) go to review a little too often, at
  confidence 0.4–0.6.
- **Fields.** `kind`, `amount`, `due_date` and `period` are right on every
  item that states them in English; issuer recall is 90% (`en`) and 92.5%
  (`pt-BR`), document date recall 79%, with no wrong document date given.
- **Images with text.** All six get the right category in every setting
  measured (vision on or off, OCR text or not); with vision on, confidence is
  0.915, as with vision alone.
- **Document or picture.** `ocr.looks_like_document` (at least 10 lines, 300
  letters and digits and 20% of the image under text) comes from these
  images: the scanned page has 26 lines, 988 characters and 32% under text;
  the chat screenshot 23 lines but 210 characters and 13%; the photographed
  receipt 19 lines, 145 characters and 7%; the flyer, meme and caption at
  most 6 lines. Line count alone would not separate a page from a chat.

## Local models { #local-models-92 }

Four models from Ollama's library, sized for a 16 GB Mac, measured on the
whole corpus in both languages (prompt version 8, 2026-11-21) on an Apple M3
Pro with 18 GB, with `flib eval --provider ollama --model <tag> --language
<lang>`:

| Model | Language | Category accuracy | Review (expected caught) | Name kept precision / recall | Items/min | Memory (loaded / peak) |
| --- | --- | --- | --- | --- | --- | --- |
| `claude-haiku-5-5` (hosted) | `en` | 98.7% | 12 sent, 9/9 | 97.4% / 95.0% | 29.7 | n/a |
| `qwen3.5:4b` | `en` | 85.3% | 3 sent, 2/9 | 91.1% / 63.7% | 8.6 | 4.0 / 12.7 GB |
| **`gemma4:e4b`** | `en` | 92.0% | 7 sent, 7/9 | 87.8% / 90.0% | 20.6 | 9.4 / 17.1 GB |
| `qwen3.5:9b` | `en` | 93.3% | 1 sent, 1/9 | 94.9% / 92.5% | 3.8 | 7.7 / 16.4 GB |
| `gemma4:12b` | `en` | 93.3% | 7 sent, 6/9 | 100.0% / 67.5% | 8.5 | 7.7 / 16.2 GB |
| `claude-haiku-5-5` (hosted) | `pt-BR` | 100.0% | 12 sent, 9/9 | 96.2% / 98.7% | 29.5 | n/a |
| `qwen3.5:4b` | `pt-BR` | 96.0% | 9 sent, 9/9 | 94.7% / 88.8% | 8.5 | 4.0 / 12.7 GB |
| **`gemma4:e4b`** | `pt-BR` | 97.3% | 7 sent, 7/9 | 87.9% / 100.0% | 23.8 | 9.4 / 17.1 GB |
| `qwen3.5:9b` | `pt-BR` | 96.7% | 0 sent, 0/9 | 97.8% / 55.0% | 8.1 | 7.6 / 16.4 GB |
| `gemma4:12b` | `pt-BR` | 98.0% | 6 sent, 6/9 | 100.0% / 82.5% | 8.0 | 7.7 / 16.2 GB |

No sensitive item was sent and no answer failed in any run; the cost is
US$ 0.

**The recommendation is `gemma4:e4b`** (what `flib init --local` sets up): the
only local model that is both quick (21-24 items a minute) and careful (7 of
the 9 doubtful items sent to review in both languages), and the best at
keeping descriptive names. Against the hosted default it files 92% (`en`) and
97% (`pt-BR`) of items in an acceptable category against 99% and 100%, and
catches 7 of the 9 items that need a person against 9 of 9.

- **What local models get wrong** is mostly the same thing: they will not
  choose the catch-all category, and their confidence is not calibrated
  (almost always 0.9 or 0.95), so `limits.confidence_threshold` catches less.
  An issuer is wrong in 5 to 11% of the answers that name one (Haiku: 3%), a
  document date in 8 to 32% (Haiku: none).
- **Memory** grows over a long run and stays until the model is unloaded (10
  minutes after the last file): on a 16 GB Mac expect swapping during a long
  first run. Daily runs are a handful of files.
- **Images.** With `--vision`, `gemma4:e4b` got 5 of 6 images with text right
  in English and 6 of 6 in Portuguese, at half the speed; the local setup
  leaves vision off and relies on macOS's text recognition. Scanned PDFs are
  never sent to Ollama.
- **What the Ollama provider does for them.** These builds answer HTTP 501 to
  a JSON schema, so the schema goes into the instructions for the rest of the
  run; answers wrapped in a code fence or with a stray comma are repaired; and
  requests set `think: false`, `temperature: 0`, a context of at least 8,192
  tokens and a 300-second timeout (`providers/ollama.py`).

The saved runs of the recommended model are `ollama-gemma4-e4b-en.json` and
`ollama-gemma4-e4b-pt-BR.json` in `docs/quality/`.

## In CI

The test suite runs the whole corpus through the offline `fake` provider and
an oracle (`tests/integration/test_eval.py`), checks that no sensitive item is
ever sent and that the gold file matches the code. No paid provider is called
in CI.
