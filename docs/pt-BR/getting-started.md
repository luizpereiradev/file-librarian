# Primeiros passos

Do zero a uma execução diária em poucos minutos. Nada se move até você
mandar: a configuração testa o flib primeiro em *cópias* dos seus arquivos.

## Requisitos { #requirements }

- Um Mac com Apple silicon, no macOS 15 Sequoia ou no macOS 26 Tahoe: a CI
  testa no macOS 15, e os bottles do Homebrew são gerados e testados nos dois
- O [Homebrew](https://brew.sh); ou, para instalar a partir do código-fonte, o
  git (as Command Line Tools, que o macOS oferece instalar na primeira vez que
  você roda `git`) e
  o [uv](https://docs.astral.sh/uv/) 0.13 ou mais recente (`brew install uv`),
  que instala o Python 3.11+ para você
- Um provedor de IA ([Provedores](providers.md) compara as opções):
    - uma chave de API da Anthropic, para o provedor padrão `anthropic`;
    - ou o [Claude Code](https://code.claude.com) logado na sua assinatura do
      Claude, para `claude-code` (sem chave);
    - ou o [Ollama](https://ollama.com) com um modelo baixado, para `ollama`
      (com um modelo neste Mac, nada sai dele; os modelos `-cloud` do Ollama
      rodam em ollama.com);
    - ou qualquer API compatível com a da OpenAI, para `openai-compat`.

**Ainda sem conta?** Escolha `demo` quando o `flib init` perguntar qual IA
classifica os seus arquivos ("só experimentar: sem IA e sem conta"). Ele grava
`provider: {name: fake, model: offline}` em `~/.config/file-librarian/config.yaml`.
Nenhuma IA olha os seus arquivos e nada é enviado para lugar nenhum: todo
arquivo vai para a categoria geral (`Outros`, `Other`), com a data e o próprio
nome (`2026-11-01_notas.txt`), para
você ver como `flib simulate`, `flib run`, a revisão e `flib undo` funcionam, e
não o quanto o flib acerta. O `flib run` move os arquivos para lá de verdade.
No modo de demonstração a execução diária e o modo de observação ficam
pausados (um agendamento que já existia registra uma linha e não faz nada; o
`flib schedule --remove` o remove), e nem o `flib init`, nem o `flib schedule`,
nem o `flib menu` configuram eles ou o item da barra de menus. Enquanto ele estiver
ligado, o `flib status` começa com "modo de demonstração", o item da barra de
menus diz "Modo de demonstração: execuções automáticas pausadas" e toda página do `flib ui` mostra
"Modo de demonstração".

Para sair dele, nesta ordem: `flib undo` devolve os arquivos (as próximas
execuções então os deixam em paz); configure uma IA de verdade com `flib init`
de novo ou na página Configurações do `flib ui`; depois `flib retry`, para que a
próxima execução classifique esses arquivos de verdade. Arquivos que você
deixar em `Outros` só são classificados de novo com `flib reprocess`.

## Experimente numa biblioteca de demonstração { #try-it-on-a-demo-library }

Antes de apontar o flib para a sua pasta Downloads, você pode explorar uma
fictícia. Isso precisa de um clone do repositório e do uv: o script da
biblioteca de demonstração não faz parte do pacote instalado (só com o
Homebrew, o `demo` do `flib init` é o jeito de experimentar sem conta). Num
clone:

```sh
uv sync
uv run python -m scripts.demo /tmp/flib-demo          # --pt-BR para português do Brasil
```

Ele monta, só naquela pasta, a pasta Downloads de um desenvolvedor depois de
alguns dias de flib: uns 40 arquivos inventados (capturas de tela,
instaladores, PDFs de estudo, contratos, notas de reunião, slides e planilhas,
contas, faturas e recibos em USD e BRL, fotos esperando na revisão, um
duplicado, um arquivo de credencial deixado no lugar), várias execuções
diárias, uma correção e um desfazer. Funciona
offline, usa o provedor `fake` e nunca mexe na sua configuração, no seu
índice, no Keychain nem nas suas pastas. Ele mostra os comandos para
explorá-la, cada um restrito ao `HOME` da própria demonstração:

```sh
HOME="$DEMO_HOME" "$FLIB" status -c "$CFG"
HOME="$DEMO_HOME" "$FLIB" ui -c "$CFG"
```

Um `HOME` diferente não isola o launchd: os agentes dele pertencem ao seu
usuário, seja qual for o `HOME`. Então nunca rode `flib schedule`, `flib menu`
ou o `--remove` deles com o `HOME` da demonstração: eles instalariam,
trocariam ou removeriam a sua execução diária e o item da barra de menus de
verdade.

`uv run python -m scripts.demo /tmp/flib-demo --clean` remove tudo.

## Instalação { #install }

```sh
brew install luizpereiradev/tap/flib
flib init                 # algumas perguntas, um teste em cópias dos seus arquivos, a execução diária
flib simulate             # mostra o que faria, sem mover nada
```

O `flib simulate` é o primeiro passo seguro: ele mostra para onde cada
arquivo iria, e nada se move. Mas ele classifica de verdade: o nome, os
metadados e o trecho de texto de cada arquivo novo vão para o provedor que
você configurou, e custa o que custa a classificação de uma execução (nada
com o Ollama ou o provedor offline; uma execução depois reaproveita essas
respostas). O `flib init` pergunta antes de agendar qualquer coisa, e o
`flib init --yes` não agenda nada a não ser que você acrescente `--schedule`.

Por padrão o flib também dá a cada arquivo um nome mais claro, como
`2026-11-16_notas-da-reuniao-de-equipe.docx` para `Document1.docx`. Para organizar sem
renomear, ponha `naming.keep_original: true` na configuração (ou marque
**Manter os nomes originais dos arquivos** na página Configurações do
`flib ui`):
[Manter os nomes originais](configuration.md#keeping-the-original-names).

A instalação pelo Homebrew é o comando `flib` num ambiente só dele, no Python
do Homebrew, com:

- a versão para a qual a [fórmula do tap](https://github.com/luizpereiradev/homebrew-tap)
  aponta: o `brew info flib` diz qual, e os avisos dele dizem quando é uma
  pré-versão;
- exatamente as versões das dependências no `uv.lock` dessa versão, cada
  arquivo de pacote conferido com o sha256 dele no lock (então elas também
  passaram pela [quarentena de 7 dias](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#supply-chain)).
  As ferramentas que montam o flib e o PyYAML (hatchling, setuptools, Cython)
  estão fixadas e com hash no `build-constraints.txt` a partir da v0.1.0-rc2
  (a v0.1.0-rc1 só as prende à quarentena). As versões só mudam quando a
  fórmula passa para uma nova versão, não quando o lock do repositório muda.
  O Homebrew instala o ambiente que o CI do tap montou (um bottle) ou, onde
  não houver, monta no seu Mac a partir do PyPI;
- o [servidor MCP](mcp.md) (`flib mcp`), incluído.

A execução diária, o modo de observação e o item da barra de menus rodam o
`flib-python`, que uma instalação pelo Homebrew guarda em
`$(brew --prefix)/var/flib`, fora das pastas versionadas que o `brew upgrade`
troca (veja [abaixo](#run-it-every-day)). Essa pasta precisa ser sua: quando
outra conta de administrador é dona da instalação do Homebrew, você não pode
gravar em `var`, e a execução diária, o modo de observação e o item da barra
de menus não podem ser configurados a partir da instalação pelo Homebrew
(use a instalação a partir do código-fonte). E o `flib-python` carrega o
Python e os pacotes do flib das pastas do Homebrew, que o Homebrew deixa
qualquer conta de administrador alterar: num Mac com outros administradores,
eles podem usar o Acesso Total ao Disco que você der a ele. O `flib schedule`,
o `flib status` e o `flib doctor` avisam quando é assim; então prefira a
instalação a partir do código-fonte, que guarda tudo na sua pasta pessoal
([detalhes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#homebrew-and-other-accounts)).

Para atualizar:

```sh
brew upgrade flib
flib schedule --refresh   # reinstala a sua execução diária ou o modo de observação e
                          # remonta o item da barra de menus; sem eles, não faz nada
```

Para desinstalar, veja [Desinstalação](#uninstalling).

### A partir do código-fonte { #from-source }

```sh
git clone https://github.com/luizpereiradev/file-librarian.git && cd file-librarian
./scripts/install.sh      # instala o `flib` com as versões travadas das dependências;
                          # pergunta se deve adicionar o servidor MCP opcional
flib init
```

Isso instala o que o repositório tem agora: exatamente as versões do
`uv.lock` atual dele, cada arquivo conferido com o hash dele (primeiro num
ambiente descartável, então uma divergência para tudo antes de mexer no flib
instalado), e o flib e o PyYAML montados com as ferramentas de build com
hash do `build-constraints.txt`. Se ele terminar dizendo que o `flib` não
está no seu `PATH`, rode o comando que ele mostra e abra um terminal novo.
Para atualizar, rode `git pull` e `./scripts/install.sh` de novo: ele roda o
`flib schedule --refresh` para você. Não use `uv tool upgrade`: ele
reinstalaria o flib sem as dependências (o flib então avisa que a instalação
está incompleta; rodar o script de novo resolve). Se o script for
interrompido enquanto troca o flib instalado, ele põe o anterior de volta.

Use uma das duas instalações, não as duas: a que vier primeiro no seu `PATH`
é o `flib` que você roda, e a execução diária, o modo de observação e o item
da barra de menus pertencem à instalação que rodou o `flib schedule` (ou o
`flib menu`) por último. O `flib status` avisa quando eles iniciam o flib de
outra instalação.

## Primeira execução: `flib init` { #first-run-flib-init }

O `flib init` pergunta o idioma, a pasta a organizar e para onde vão os
arquivos organizados, o provedor e, com `anthropic`, se deve ativar a
[visão](configuration.md#images-and-scanned-pdfs-vision) (padrão: não). Toda
pergunta tem um padrão, então apertar Enter até o fim já dá uma configuração
que funciona. O `flib init --yes` aceita os padrões sem perguntar, menos o
teste com um provedor que não está neste Mac (ele não envia nada sem
perguntar), a execução diária e o item na barra de menus: acrescente
`--schedule` e `--menu` para esses dois (eles não fazem nada no modo de
demonstração nem antes de o provedor estar pronto). O mesmo vale sem um teclado
para responder (respostas vindas de um pipe): esses dois precisam das opções.
Passo a passo:

- **Idioma:** o sugerido, e o que o `flib init` fala até você responder, é o
  idioma da configuração que ele substituiria, quando há uma que ele consegue
  ler: substituí-la nunca troca o idioma das pastas e categorias da sua
  biblioteca só porque o idioma deste shell é outro. Sem configuração, é o
  idioma do shell (`LANG`): português dá `pt-BR`, qualquer outro dá `en`.
- **Provedor:** `demo` aparece sempre por último: sem IA, sem conta, nada
  enviado ([acima](#requirements)). Fora isso, `claude-code` quando o Claude Code está instalado e logado
  (nada mais a configurar); depois `ollama` quando o Ollama está rodando neste
  Mac com um modelo baixado (só é oferecido nesse caso, e o teste confere se o
  modelo está lá); senão `anthropic`, e aí ele oferece guardar a sua chave de
  API no Keychain (digitada sem aparecer, nunca exibida). `openai-compat` é
  sempre oferecido: ele pede a URL do servidor e o modelo, e oferece guardar
  uma chave. O mesmo vale para `local`, a configuração totalmente local para a
  qual o `flib init --local` vai direto
  ([Nada sai deste Mac](privacy.md#nothing-leaves-this-mac)); a linha dele
  diz se o Ollama está pronto, instalado mas parado, ou não instalado, e
  escolhê-lo oferece instalar e iniciar o Ollama com o Homebrew, só se você
  disser que sim. Ele nunca é o padrão.
- **Configuração:** gravada em `~/.config/file-librarian/config.yaml` (ou
  `--config PATH`), legível só por você. Se já existir uma, ela é mantida a
  menos que você confirme a substituição (`--force` substitui sem perguntar).
- **Teste:** os seus itens mais recentes (30 por padrão, `--sample N`; `0`
  pula o teste) são *copiados* para uma pasta temporária e classificados lá,
  com um índice descartável. Antes de enviar qualquer coisa ele diz o que o
  `flib simulate` diz: quantos itens, o que vai para o provedor e para quem, o
  custo estimado ("cerca de X, no máximo Y"), e pergunta "Enviar N arquivos
  para …? [s/N]", em que Enter quer dizer não. Com um provedor que fica neste
  Mac (Ollama, demo) ele roda sem perguntar e termina dizendo que nada saiu do
  Mac. Sem teclado para responder (a entrada não é um terminal), e com
  `--yes`, nada é enviado e o teste é pulado. Você vê o que iria para onde, o
  que iria para a revisão e quanto custou. Nada nas suas pastas se move, e o
  seu índice de verdade não é tocado; as cópias são apagadas no final. Itens
  ocultos, sensíveis, `never_send`, que estão só no iCloud ou grandes (mais de
  20 MB) ficam de fora.
- **Execução diária:** quando o provedor pode rodar, ele oferece agendá-la,
  como faz o `flib schedule`, e pergunta se deve rodar diariamente (o padrão),
  quando chegarem arquivos
  ([modo watch](daily-use.md#or-as-files-arrive-watch-mode)) ou os dois. Sem
  um provedor utilizável ainda (nenhuma chave guardada, Ollama não pronto) ou
  no modo de demonstração, nem a execução diária nem o item da barra de menus
  são oferecidos, e ele diz isso: `flib schedule` e `flib menu` os adicionam
  depois.

Para configurar à mão:

```sh
mkdir -p ~/.config/file-librarian
cp config.example.yaml ~/.config/file-librarian/config.yaml   # de um clone; ou baixe-o
flib key set              # guarda a sua chave de API no Keychain do macOS (anthropic, openai-compat)
flib check-config         # valida a configuração e encontra a chave
```

Sem um clone, o exemplo é o
[config.example.yaml](https://github.com/luizpereiradev/file-librarian/blob/main/config.example.yaml); o `flib check-config` sem configuração mostra
a cópia da versão que você roda.

Depois, a primeira execução, à mão:

```sh
flib simulate             # o plano para a sua pasta de verdade; nada se move, os arquivos vão para a IA para planejar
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
uma chave de API que esteja só no seu shell e depois confere se um processo
*agendado* consegue ler as suas pastas. O macOS pode bloquear o acesso de
processos em segundo plano à pasta Downloads; nesse caso, ele diz exatamente
qual programa adicionar em Ajustes do Sistema > Privacidade e Segurança >
Acesso Total ao Disco. Esse programa é o `flib-python`, a cópia do interpretador
Python que é do flib (com o Homebrew, uma cópia do interpretador do Python do
Homebrew feita em `$(brew --prefix)/var/flib` e assinada ad hoc; ela roda com
o próprio nome, não como o Python compartilhado do Homebrew). Por ser uma
cópia separada, o acesso que você dá não vale para o Python que os seus
outros projetos usam. Mas o `flib-python` continua sendo um interpretador
Python completo que qualquer programa rodando como você pode iniciar, com
qualquer código, então o acesso dado a ele fica disponível para eles também.
O Acesso Total ao Disco abre todas as pastas protegidas: dê só se a execução
agendada precisar, e tire quando deixar de usar o agendamento. Depois de atualizar o Python ou o flib, o `flib schedule --refresh`
o renova (o `./scripts/install.sh` o roda para você; depois de
`brew upgrade flib`, rode você mesmo); o macOS pode pedir o acesso de novo, e
a próxima execução avisa se não conseguir ler uma pasta (o `flib schedule`
confere de novo e diz qual programa liberar). O `flib status` e o
`flib doctor` avisam quando uma execução instalada inicia um programa que
não existe mais ou é de outra instalação.

Se o Mac estiver dormindo no horário agendado, a execução acontece quando ele
acordar. Se rodar com o Mac bloqueado e pular arquivos que o macOS protege até
o desbloqueio, ele espera o desbloqueio e roda mais uma vez
([detalhes](troubleshooting.md#a-file-is-skipped-as-locked)). Cada execução
grava um log em `~/Library/Application Support/file-librarian/logs`,
terminando com o custo estimado do provedor.

Prefere rodar quando os arquivos chegam? Veja o [modo watch](daily-use.md#or-as-files-arrive-watch-mode).

## O item da barra de menus { #the-menu-bar-item }

```sh
flib menu            # põe o flib na barra de menus; ele abre no login
flib menu --remove   # tira de lá
```

![As quatro poses numa barra de menus clara e numa escura: ocupado,
problema, atenção, dormindo](images/menu-bar.png)

O gato do ícone do flib fica na barra de menus, na pose que diz o que precisa
de você: carregando uma folha enquanto uma execução está em andamento,
arrepiado quando o flib não consegue rodar (sem chave, sem acesso a uma pasta,
um índice que ele não consegue ler), sentado olhando para você quando há
arquivos esperando na revisão ou com falha, enrolado dormindo quando não há
nada pendente. Um numerozinho ao lado conta o motivo da pose. Ele acompanha o
visual claro ou escuro da barra de menus.

![O item da barra de menus com o menu aberto: a linha de estado, a linha do
agendamento, Abrir o flib, Revisão, Organizar agora, Configurações… e
Sair](assets/screenshots/pt-BR/menu.webp){ width="420" }

O menu é curto: uma linha dizendo como estão as coisas ("2 arquivos para
revisar, 1 com falha", "Organizando…", "Nada pendente"), quando é a próxima
execução, **Abrir o flib** (a página Status da interface), **Revisão (n)**
quando há algo lá, **Organizar agora** (exatamente o que a
execução diária faz; com uma execução em andamento, ele avisa e não faz nada),
**Configurações…** e **Sair**. Se uma execução for interrompida à força (um
travamento, uma queda de energia), o menu diz "A última execução não terminou"
depois de três horas, ou antes, assim que você abrir o `flib status`, a
interface ou **Organizar agora**. Cada item que abre algo é um
`flib ui --open PAGE`; quando a interface já está aberta, ele vai para aquela
página nela.

O menu mostra só contagens, nunca um nome de arquivo: a barra de menus fica
visível para qualquer um olhando a sua tela, e no compartilhamento de tela. O
item só lê um pequeno arquivo de estado que o flib grava (quando uma execução
começa e termina, depois de uma revisão, correção ou desfazer, e quando o
agendamento muda) e não roda nada além do próprio
flib, com argumentos fixos. É um app minúsculo que o `flib menu` monta no seu
Mac com ferramentas que vêm com o macOS (`osacompile`), dentro do ambiente do
próprio flib, como o notificador; nada é baixado e nada precisa do Xcode.
Depois de **Sair** (ou de um travamento), ele fica desligado até o próximo
login, ou até `flib menu`. O `flib status`, o `flib doctor` e a página
Configurações da interface dizem se ele está lá; depois de uma atualização,
o `flib schedule --refresh` (ou o `flib menu --refresh`) o remonta, e o
`./scripts/install.sh` roda isso para você. Num Mac onde ele não pode ser montado, o
`flib menu` diz por quê, e todo o resto funciona como antes.

As ações que você faz numa interface aberta pelo menu, e o **Organizar agora**
sem uma execução diária, rodam em nome do app da barra de menus: o macOS pode
perguntar uma vez se "file-librarian" pode acessar a sua pasta Downloads. O
**Organizar agora** com uma execução diária instalada dispara essa execução,
que usa o acesso que você deu ao `flib-python`.

![Todas as poses em 1x e 2x, em barras de menus claras e escuras](images/menu-poses.png)

## Desinstalação { #uninstalling }

Rode primeiro `flib menu --remove`, e `flib schedule --remove`: o app da barra
de menus fica dentro do ambiente do flib, e o LaunchAgent dele fica em
`~/Library/LaunchAgents` até ser removido. Se ficar para trás, ele só falha
uma vez a cada login (nunca tenta de novo), mas é sujeira. Depois remova o
próprio flib: `brew uninstall flib` e `rm -rf "$(brew --prefix)/var/flib"`
(o interpretador do flib, que o Homebrew deixa) ou, se instalou a partir do
código-fonte, `uv tool uninstall file-librarian`. Se você deu Acesso Total
ao Disco ao `flib-python`, tire-o dessa lista nos Ajustes do Sistema também. Os seus arquivos organizados ficam onde
estão; o índice e os logs ficam em
`~/Library/Application Support/file-librarian`, a configuração em
`~/.config/file-librarian`, e as miniaturas da página Revisão em
`$(getconf DARWIN_USER_CACHE_DIR)file-librarian/thumbnails` (uma pasta por
configuração, na pasta de cache privada da sua conta; o macOS também a limpa, e
ela só guarda imagens de arquivos em revisão). Apague
`$(getconf DARWIN_USER_CACHE_DIR)file-librarian` para remover todas.

Próximo: [Uso diário](daily-use.md).
