# Primeiros passos

Do zero a uma execução diária em poucos minutos. Nada se move até você
mandar: a configuração testa o flib primeiro em *cópias* dos seus arquivos.

## Requisitos { #requirements }

- Um Mac com Apple silicon, na versão principal atual do macOS: a única que
  recebe correções. (A CI roda no macOS 15, e os bottles do Homebrew são
  gerados e testados no macOS 15 e no 26, então sabe-se que o flib roda neles.)
- O [Homebrew](https://brew.sh); ou, a partir do código-fonte, o git e o
  [uv](https://docs.astral.sh/uv/) 0.13 ou mais recente (`brew install uv`),
  que instala o Python 3.11+ para você.
- Um provedor de IA, ou nenhum ([Provedores](providers.md) compara as opções): uma chave
  de API da Anthropic (`anthropic`, o padrão); o
  [Claude Code](https://code.claude.com) logado na sua assinatura
  (`claude-code`, sem chave); o [Ollama](https://ollama.com) com um modelo
  baixado (`ollama`; com um modelo neste Mac nada sai dele, já os modelos
  `-cloud` rodam em ollama.com); ou qualquer API compatível com a da OpenAI
  (`openai-compat`).

**Sem chave nem conta?** Escolha `by-type` quando o `flib init` perguntar qual
IA classifica os seus arquivos (ou rode `flib init --by-type`). Os arquivos são
separados por tipo (imagens, documentos, planilhas, instaladores...) e mantêm os
nomes; nenhuma IA os lê, nada sai do seu Mac e é de graça. As execuções
automáticas, o item da barra de menus, a busca e o desfazer funcionam
normalmente, e
[dá para ligar uma IA depois](providers.md#moving-up-to-an-ai), para nomes
melhores e categorias mais finas.

**Só quer olhar?** Escolha `demo`. Nenhuma IA olha para os seus arquivos e
nada é enviado: todo arquivo vai para a categoria geral (`Outros`, `Other`),
com a data e o próprio nome (`2026-11-01_notas.txt`), para você ver como `flib
simulate`, `flib run`, a revisão e `flib undo` funcionam, não o quanto o flib
acerta. O `flib run` move os arquivos de verdade. No modo de demonstração as
execuções automáticas e o item da barra de menus ficam desligados, e o `flib
status`, a barra de menus e o `flib ui` dizem "modo de demonstração". Para
sair: `flib undo` devolve os arquivos, configure uma IA de verdade (`flib
init` de novo, ou a página Configurações) e depois `flib retry`, para a
próxima execução classificar esses arquivos de verdade.

## Experimente numa biblioteca de demonstração { #try-it-on-a-demo-library }

Num clone do repositório (o script não vem no pacote instalado):

```sh
uv sync
uv run python -m scripts.demo /tmp/flib-demo          # --pt-BR para português do Brasil
uv run python -m scripts.demo /tmp/flib-demo --clean  # apaga tudo
```

Ele monta, só naquela pasta, uma pasta Downloads depois de alguns dias de
flib: uns 40 arquivos inventados de todo tipo, fotos esperando na revisão, um
duplicado, um arquivo de credencial deixado no lugar, várias execuções, uma
correção e um desfazer. Funciona offline e nunca mexe na sua configuração, no
índice, no Keychain nem nas suas pastas. Ele mostra os comandos para
explorá-la, cada um restrito ao `HOME` da demonstração:

```sh
HOME="$DEMO_HOME" "$FLIB" status -c "$CFG"
HOME="$DEMO_HOME" "$FLIB" ui -c "$CFG"
```

Um `HOME` diferente não isola o launchd: nunca rode `flib schedule`,
`flib menu` ou o `--remove` deles com o `HOME` da demonstração, senão eles
trocariam ou removeriam a sua execução diária e o item da barra de menus de
verdade.

## Instalação { #install }

```sh
brew install luizpereiradev/tap/flib
flib init                 # algumas perguntas, um teste em cópias dos seus arquivos, a execução diária
flib simulate             # mostra o que faria, sem mover nada
```

O `flib simulate` mostra para onde cada arquivo iria, e nada se move. Mas ele
classifica de verdade: o nome, os metadados e o trecho de texto de cada
arquivo novo vão para o seu provedor, ao custo de uma execução (nada com o
Ollama, o `by-type` ou o demo; a execução seguinte reaproveita as respostas).
Por padrão o flib também renomeia os arquivos (`Document1.docx` vira
`2026-11-16_notas-da-reuniao-de-equipe.docx`); para organizar sem renomear,
veja [Manter os nomes originais](configuration.md#keeping-the-original-names).

A instalação pelo Homebrew é o comando `flib`, com o [servidor MCP](mcp.md)
incluído, num ambiente só dele no Python do Homebrew, com exatamente as
versões das dependências do `uv.lock` da versão, cada arquivo de pacote
conferido com o hash (então passaram pela
[quarentena de 7 dias](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#supply-chain)),
e as ferramentas de build fixadas no `build-constraints.txt`. O
`brew info flib` diz qual versão o [tap](https://github.com/luizpereiradev/homebrew-tap)
instala. O Homebrew instala o ambiente que o CI do tap montou ou, onde não
houver, monta a partir do PyPI.

A execução diária, o modo de observação e o item da barra de menus rodam o
`flib-python`, que uma instalação pelo Homebrew guarda em
`$(brew --prefix)/var/flib`. Dois cuidados:

- Essa pasta precisa ser sua. Quando outra conta de administrador é dona da
  instalação do Homebrew, a execução diária, o modo de observação e o item da
  barra de menus não podem ser configurados a partir dela: use a instalação a
  partir do código-fonte.
- O `flib-python` carrega o Python e o flib das pastas do Homebrew, que
  qualquer conta de administrador pode alterar; num Mac com outros
  administradores, eles podem usar o Acesso Total ao Disco que você der a ele.
  O `flib schedule`, o `flib status` e o `flib doctor` avisam quando é assim.
  A instalação a partir do código-fonte guarda na sua pasta pessoal o que o
  `flib-python` carrega, mas outros administradores ainda podem alterar os
  programas que você roda: dê a ele Acesso Total ao Disco só se confiar neles
  ([detalhes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#homebrew-and-other-accounts)).

Para atualizar:

```sh
brew upgrade flib
flib schedule --refresh   # reinstala a execução diária ou o modo de observação e remonta o item da barra de menus
```

### A partir do código-fonte { #from-source }

```sh
git clone https://github.com/luizpereiradev/file-librarian.git && cd file-librarian
./scripts/install.sh      # as versões travadas das dependências; pergunta se deve adicionar o servidor MCP
flib init
```

Ele instala exatamente as versões do `uv.lock` atual do repositório, cada
arquivo conferido com o hash (primeiro num ambiente descartável, então uma
divergência para tudo antes de mexer no flib instalado). Se ele terminar
dizendo que o `flib` não está no seu `PATH`, rode o comando que ele mostra.
Para atualizar, `git pull` e `./scripts/install.sh` de novo (ele roda o
`flib schedule --refresh`); não use `uv tool upgrade`, que deixaria de fora as
dependências do flib.

Use uma das duas instalações, não as duas: a execução diária, o modo de
observação e o item da barra de menus pertencem à instalação que rodou o
`flib schedule` (ou o `flib menu`) por último, e o `flib status` avisa quando
eles iniciam o flib de outra instalação.

## Primeira execução: `flib init` { #first-run-flib-init }

O `flib init` pergunta o idioma, a pasta a organizar, para onde vão os
arquivos organizados, o provedor e, com `anthropic`, se deve ativar a
[visão](configuration.md#images-and-scanned-pdfs-vision). Enter até o fim já
dá uma configuração que funciona.

- **Idioma:** o da configuração que ele substituiria, senão o do seu shell
  (português dá `pt-BR`, qualquer outro `en`).
- **Categorias:** se a pasta dos arquivos organizados já tem pastas, ele as
  oferece como as categorias ([Pastas que você já tem](configuration.md#folders-you-already-have)).
- **Provedor:** `claude-code` quando o Claude Code está instalado e logado,
  depois `ollama` quando o Ollama roda neste Mac com um modelo, senão
  `anthropic`, oferecendo guardar a sua chave de API no Keychain (digitada sem
  aparecer). `openai-compat` pede a URL e o modelo. `local`
  (`flib init --local`) é a configuração totalmente local
  ([Nada sai deste Mac](privacy.md#nothing-leaves-this-mac)) e oferece instalar
  e iniciar o Ollama com o Homebrew, só se você disser que sim. `by-type`
  (`flib init --by-type`) não usa IA e escreve uma categoria por tipo de arquivo
  ([Sem IA](providers.md#no-ai-by-type)). `demo` vem sempre por último.
- **Configuração:** gravada em `~/.config/file-librarian/config.yaml` (ou
  `--config PATH`), legível só por você. Uma que já exista é mantida, a menos
  que você confirme (`--force` a substitui).
- **Teste:** os seus itens mais recentes (30, `--sample N`; `0` pula o teste)
  são *copiados* para uma pasta temporária e classificados lá, com um índice
  descartável. Antes de enviar, ele diz o que vai para onde e o custo ("cerca
  de X, no máximo Y"), e pergunta, com Enter querendo dizer não. Um provedor
  neste Mac roda sem perguntar; um modelo de nuvem do Ollama ou um `base_url`
  em outro lugar não está neste Mac, então ele pergunta. Itens ocultos, sensíveis, `never_send`, só no
  iCloud ou grandes (mais de 20 MB) ficam de fora. As suas pastas e o seu
  índice não são tocados.
- **Execução diária:** quando o provedor pode rodar, ele oferece agendá-la:
  todo dia, [quando chegarem arquivos](daily-use.md#or-as-files-arrive-watch-mode)
  ou os dois.

O `flib init --yes` aceita os padrões sem perguntar, mas pula um teste que
enviaria arquivos para fora deste Mac e não agenda nada: acrescente
`--schedule` e `--menu` para a execução diária e o item da barra de menus. Sem
um terminal, vale o mesmo.

Para configurar à mão, copie o
[config.example.yaml](https://github.com/luizpereiradev/file-librarian/blob/main/config.example.yaml)
para `~/.config/file-librarian/config.yaml` e depois:

```sh
flib key set              # guarda a sua chave de API no Keychain do macOS (anthropic, openai-compat)
flib check-config         # valida a configuração e encontra a chave
flib simulate             # o plano para a sua pasta de verdade; nada se move
flib run                  # organiza agora
flib undo                 # mudou de ideia? desfaz a execução inteira
```

## Rodar todo dia { #run-it-every-day }

```sh
flib schedule                 # diariamente às schedule.time (12:30 por padrão); --at 21:00 para mudar
flib schedule --status        # quando roda e se está ativo
flib schedule --remove        # para de rodar
```

O `flib schedule` instala um agente do launchd, oferece mover para o Keychain
uma chave de API que esteja só no seu shell e confere se um processo
*agendado* consegue ler as suas pastas. Se o macOS bloquear, ele diz qual
programa adicionar em Ajustes do Sistema > Privacidade e Segurança > Acesso
Total ao Disco: o `flib-python`, a cópia do interpretador Python que é do
flib. O acesso que você dá não vale para o Python dos seus outros projetos,
mas o `flib-python` continua sendo um interpretador completo que qualquer
programa rodando como você pode iniciar, então eles também podem usar esse
acesso, assim como qualquer programa que mude os arquivos do flib, a
configuração dele ou os programas que uma execução agendada inicia (como o
`claude`). O Acesso Total ao Disco abre todas as pastas protegidas: dê só se
a execução agendada precisar, e tire quando deixar de usar o agendamento.
Depois de atualizar, `flib schedule --refresh`; o macOS pode pedir o acesso
de novo.

Se o Mac estiver dormindo no horário agendado, a execução acontece quando ele
acordar. Uma execução que encontra arquivos que o macOS protege com o Mac
bloqueado espera o desbloqueio
([detalhes](troubleshooting.md#a-file-is-skipped-as-locked)). Cada execução
grava um log em `~/Library/Application Support/file-librarian/logs`,
terminando com o custo estimado.

## O item da barra de menus { #the-menu-bar-item }

```sh
flib menu            # põe o flib na barra de menus; ele abre no login
flib menu --remove   # tira de lá
```

![As quatro poses numa barra de menus clara e numa escura: ocupado,
problema, atenção, dormindo](images/menu-bar.png)

O gato do ícone do flib mostra o que precisa de você: carregando uma folha
durante uma execução, arrepiado quando o flib não consegue rodar (sem chave,
sem acesso a uma pasta), sentado olhando para você quando há arquivos na
revisão ou com falha, dormindo quando não há nada pendente, com uma contagem
ao lado.

![O item da barra de menus com o menu aberto: a linha de estado, a linha do
agendamento, Abrir o flib, Revisão, Organizar agora, Configurações… e
Sair](assets/screenshots/pt-BR/menu.webp){ width="420" }

O menu: uma linha de estado ("2 arquivos para revisar, 1 com falha"), a
próxima execução, **Abrir o flib**, **Revisão (n)**, **Organizar agora** (o
que a execução diária faz; com uma execução em andamento, ele avisa; no modo de
demonstração, uma execução à mão como o `flib run`),
**Configurações…** e **Sair**. Uma execução interrompida à força aparece como
"A última execução não terminou". O menu mostra só contagens, nunca um nome de
arquivo, já que qualquer um vê a sua barra de menus. O item é um app
minúsculo que o `flib menu` monta no seu Mac com ferramentas do próprio
macOS; ele lê um arquivo de estado que o flib grava e não roda nada além do
flib, com argumentos fixos. Depois de **Sair**, ele fica desligado até o
próximo login ou até `flib menu`.

As ações feitas numa interface aberta pelo menu, e o **Organizar agora** sem
uma execução diária, rodam em nome do app da barra de menus, então o macOS
pode perguntar uma vez se "file-librarian" pode acessar a sua pasta Downloads.

![Todas as poses em 1x e 2x, em barras de menus claras e escuras](images/menu-poses.png)

## Desinstalação { #uninstalling }

1. `flib menu --remove` e `flib schedule --remove` (senão os LaunchAgents
   deles ficam em `~/Library/LaunchAgents`).
2. `brew uninstall flib` e `rm -rf "$(brew --prefix)/var/flib"` ou, a partir
   do código-fonte, `uv tool uninstall file-librarian`.
3. Se você deu Acesso Total ao Disco ao `flib-python`, tire-o nos Ajustes do
   Sistema.

Os seus arquivos organizados ficam onde estão. O índice e os logs ficam em
`~/Library/Application Support/file-librarian`, a configuração em
`~/.config/file-librarian`, e as miniaturas da página Revisão em
`$(getconf DARWIN_USER_CACHE_DIR)file-librarian`.

Próximo: [Uso diário](daily-use.md).
