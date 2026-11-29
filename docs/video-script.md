# Video script (for maintainers)

The presentation video: nine scenes in about 90 seconds, for developers on
macOS, in English and in Brazilian Portuguese. Its point is that flib organizes
any kind of file, by itself. It opens with the problem, not with how flib is
built. Everything on screen comes from the
[demo library](getting-started.md#try-it-on-a-demo-library): every file, name
and amount is invented.

The [demo walkthrough](demo-walkthrough.md) is the longer, purely technical
sequence. This script keeps fewer steps so that a viewer can read every caption.

## The scenes

There is no voice. The narration columns are the captions burned into the
picture, over a quiet instrumental track. The times are those of the English
cut (89.1 s); the Portuguese one is 88.7 s.

| Time | On screen | Narration (English) | Narration (Portuguese) |
| --- | --- | --- | --- |
| 0–6 s | The animated opening: sheets of paper pour onto a shelf beside the cat. Title **"Where did that file go?"** (pt-BR: **"Cadê aquele arquivo?"**) | Your Downloads folder. Everything you ever saved is in there, somewhere. | Sua pasta Downloads. Tudo o que você já baixou está aí, em algum lugar. |
| 6–16.5 s | Terminal: `flib run`. Six of today's downloads, of six kinds, go to six folders: a spreadsheet export to Other, a scan to Finance, study notes to Study, a photo to Images, an installer to Installers. Highlighted: `untitled.docx` → `Contracts/…_northbeam-statement-of-work.docx` | flib reads each new file, picks a folder and a real name, and files it. Photos, contracts, notes, installers, receipts: anything. | O flib lê cada arquivo novo, escolhe a pasta e um nome de verdade, e arquiva. Fotos, contratos, anotações, instaladores, recibos: qualquer coisa. |
| 16.5–24 s | The organized folder as a tree, `~/Downloads/Organized`: each category folder, how many files it holds, and its newest file | Your categories, not ours. No rules to write. | Suas categorias, não as nossas. Sem regras para escrever. |
| 24–31.5 s | `flib search api`: a code project in Work and the statement of work in Contracts. Their descriptions, which say what is inside, are highlighted | And it remembers what it read. Search for what is inside a file, not for its name. | E ele lembra do que leu. Procure pelo que está dentro do arquivo, não pelo nome. |
| 31.5–42.5 s | A pane labelled "Claude, with flib connected over MCP" (pt-BR: "Claude, com o flib conectado por MCP"), with "read-only by default" (pt-BR: "somente leitura por padrão") dimmed under the label. The question is typed: "Where is the scope of work I got from Northbeam?" (pt-BR: "Cadê o escopo de trabalho que recebi da Northbeam?"). The tool calls appear dimmed, exactly as Claude made them (`flib · search_files(…)`), then the first part of Claude's answer, with the file's path highlighted | Connect it to Claude and just ask. Claude sees what flib knows about a file, never the file itself. | Conecte ao Claude e é só perguntar. O Claude vê o que o flib sabe do arquivo, nunca o arquivo em si. |
| 42.5–50.5 s | The interface, Settings, "When to organize" (recorded): the pointer chooses **As files arrive** (pt-BR: **Quando chegarem arquivos**) and the Save bar slides in. Save is not pressed. Then the menu bar item with its menu open: "5 files to review" | It runs by itself: every day, or the moment a file arrives. The cat in your menu bar raises a paw when something needs you. | Ele roda sozinho: todo dia, ou assim que um arquivo chega. O gato na barra de menus levanta a pata quando algo precisa de você. |
| 50.5–73 s | The interface, Review (recorded). The pointer clicks **Accept Work for all 4 files…**; the confirmation opens over the dimmed page; it clicks **Move 4 files to Work**. In the result banner it clicks **Undo: put these 4 files back…**, then **Put these 4 files back in review**. The page is back on Review with "IMG_2041.jpg and 3 more are back in review." Then it scrolls down to `sourdough.pdf` (*Category not set up: suggested Recipes*) and clicks **Add Recipes and move…**. Its confirmation is shown, not confirmed | When it isn't sure, it asks. One click accepts the whole group. One click undoes it. Nothing is deleted, nothing is overwritten. A category you don't have yet? It offers to add it. | Quando não tem certeza, ele pergunta. Um clique aceita o grupo inteiro. Um clique desfaz. Nada é apagado, nada é sobrescrito. Uma categoria que você ainda não tem? Ele oferece criá-la. |
| 73–82 s | `flib status`, with the line **Left in place as sensitive: 1 file** (pt-BR: **Sensíveis, deixados onde estavam: 1 arquivo**) highlighted | Credentials never leave your Mac. flib spots them and leaves them alone. Want nothing to leave at all? Run it fully local with Ollama. | Credenciais nunca saem do seu Mac. O flib as reconhece e não toca nelas. Quer que nada saia? Rode tudo local, com Ollama. |
| 82–89 s | The closing card over the ordered shelf: `brew install luizpereiradev/tap/flib`, `flib init`, `flib simulate` followed, dimmer, by "shows what it would do, without moving anything" (pt-BR: "mostra o que faria, sem mover nada"), then the repository's address | Open source, for macOS. One line to install. | Código aberto, para macOS. Uma linha para instalar. |

The narration comes to about 165 words in English.

The Portuguese labels of the Review take are **Aceitar Trabalho para os 4
arquivos…**, **Mover 4 arquivos para Trabalho**, **Desfazer: devolver estes 4
arquivos…** and **Devolver estes 4 arquivos para a revisão**. The banner reads
"IMG_2041.jpg e mais 3 voltaram para a revisão." and the last button is
**Adicionar Receitas e mover…**.

## Two ways to open

The first scene can be filmed or animated. Both carry the same title; try each
and keep the one that holds a viewer.

- **Animated** (the cut above): a five-second clip in the icon's style. Sheets
  of paper keep pouring onto a shelf beside the cat, which blinks and sways its
  tail, with the title over it. It has no ending of its own, so it also loops
  as a background.
- **Filmed**: the cluttered `before/Downloads` folder in Finder. A viewer
  recognises their own folder, which is the point of the scene.
- **Both**: two seconds of the real folder, then the animation.

The animation, the still of the finished shelf for the closing card, and the
thumbnails in English and Portuguese are kept with the project's other artwork,
outside the repository. They are large binaries, and none of them is needed to
build or document flib. The thumbnail's title ("Where did that file go?", in
Portuguese "Cadê aquele arquivo?") is laid over a text-free image, in the same
lettering as the video's title.

Left out on purpose: the architecture, the providers and the configuration.
Someone interested follows the link.

## Recording

Every scene is made from a freshly built demo library, headless. No window
opens, the real home folder and flib's real configuration are never used, and
nothing is installed or scheduled:

```sh
uv sync
uv run python -m scripts.demo /tmp/flib-demo
```

The demo's configuration names its provider (`fake`, offline). Keep it that
way: a configuration that names no provider, or turns on search by meaning,
could reach a real Ollama on the Mac.

- **One take per scene**, not one long recording. The demo is rebuilt
  identical each time, so any scene can be redone.
- **Terminal scenes** (`flib run`, `flib search api`, `flib status`) are typed
  out from each command's real output, with the demo's home shown as `~`.
  The output is captured in-process inside `scripts.demo.sandboxed` (HOME is
  the demo's, every system tool points nowhere). The video's run has two more
  of today's downloads than the demo has (a photo and an installer), so it
  shows six kinds of file. They are added in the capture script only, and
  answered by the demo's own scripted provider. Photos and installers keep
  their names: flib renames only what it could read.
- **The organized folder** is a listing of the demo's `Organized` folder
  drawn like `tree`: each category, its count and its newest file. No command
  is shown, because none prints exactly that.
- **The interface scenes** (Settings and Review) are recorded headless, not
  filmed. A script drives Chrome over DevTools on the demo with real mouse
  events and records it with `Page.startScreencast`; the pointer is drawn in
  afterwards from the recorded path. Review uses a 960×483 CSS viewport at
  device scale 2.0. Settings uses 873×410 at 2.2, so the page fills the area
  above a two-line caption. The light theme is used and nothing is injected
  into the page. The script waits for real conditions (the page loaded, the
  dialog present, every thumbnail in). After each click the old page is held
  until the new one is complete with its pictures, and the Add-category
  dialog is cross-faded in over 0.3 s (its page opens at the top while the
  page before was scrolled). **Never press Save in Settings**: the take stops
  once the Save bar is shown.
- **The menu bar scene** is the menu rendered from the demo's own state
  after the run, with `scripts/screenshots.py`'s `menu_html`.
- **The MCP scene** is a real exchange, one run per language. Run `claude -p`
  from an empty folder with an `--mcp-config` file whose only server is
  `flib mcp` on the demo: `HOME` is the demo's home, and a copy of its
  configuration names the provider and sets `mcp.read_only: true` and
  `search.semantic.enabled: false`. Pass `--strict-mcp-config`, `--tools ""`,
  `--setting-sources ""`, and `--allowedTools` limited to `search_files`,
  `get_file` and `list_recent`. Use `--output-format stream-json --verbose`
  to see the tool calls. Show the calls as they happened. Cut the answer only
  by whole sentences or bullets at its end, never reword it, and show the
  demo's home as `~`.
- **The Portuguese version**: build the demo with `--pt-BR` into another
  folder. The search is the same (`flib search api`).
- **Captions** are large (40 px on 1080p) and every terminal is at 31–35 px:
  a video nobody can read on a phone is the usual mistake.
- **The music** is 80 s long. The 89 s cut plays its 36–48 s phrase twice,
  with a 0.5 s cross-fade on the bar line at 48 s, and fades out over the last
  3.2 s.

!!! warning "Never install the menu bar item or a schedule from the demo"
    `flib menu` and `flib schedule` install LaunchAgents whose labels are the
    same as your real ones. In the Settings take, never press Save.

When done:

```sh
uv run python -m scripts.demo /tmp/flib-demo --clean
```

## Two weak spots

- **The first scene carries the video.** If its title does not make the viewer
  think "that is my folder", the rest does not matter.
- **The privacy scene is the least visual**: one highlighted line in a
  terminal, saying a file stayed where it was. The caption does the work there.
