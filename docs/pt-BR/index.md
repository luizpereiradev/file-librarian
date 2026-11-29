---
title: flib, uma pasta Downloads organizada no seu Mac
hide:
  - navigation
---

<!-- video: to be added when published -->

# flib

**O flib organiza o que cai na pasta Downloads do seu Mac, seja qual for o
tipo de arquivo: uma IA lê cada arquivo novo e escolhe a categoria e o nome,
código determinístico move o arquivo, e um índice SQLite local encontra tudo de
novo.**

`untitled.docx` vira `Contratos/2026-11-28_escopo-de-trabalho-northbeam.docx`;
capturas de tela vão para `Imagens`, imagens de disco para `Instaladores`,
recibos para `Financeiro`. Meses depois, `flib search "migração de api"`
encontra aquele escopo de trabalho pelo que a IA leu nele.

- **Roda em** Macs com Apple silicon, testado no macOS 15 Sequoia e no macOS 26
  Tahoe.
- **Roda inteiro no seu Mac** com o Ollama e um modelo neste Mac (não um
  [modelo de nuvem do Ollama](providers.md#a-local-model-with-ollama-ollama)).
  Fora isso, o nome, os metadados e até 4.000 caracteres do texto de cada
  arquivo novo vão para o provedor que você escolher
  ([o que sai do seu Mac](privacy.md#what-leaves-your-mac)).
- **Custa,** no modelo hospedado padrão, cerca de US$ 0,07 para 150 downloads de
  exemplo, só texto ([a medição](https://luizpereiradev.github.io/file-librarian/quality/#baselines),
  em inglês); cada execução tem um limite padrão de US$ 1
  ([custos e limites](providers.md#costs-and-caps)).
- **Status:** versão de pré-lançamento, feita por uma pessoa só, ainda sem
  usuários de fora. Sugestões e relatos são bem-vindos nas
  [issues](https://github.com/luizpereiradev/file-librarian/issues).

<div class="flib-strip" markdown>

<figure>
<img src="assets/screenshots/pt-BR/menu.webp" alt="O gato do flib na barra de menus do macOS, com o menu aberto: 5 arquivos para revisar, 1 com falha; Sem agendamento; Abrir o flib, Revisão (5), Organizar agora, Configurações…, Sair" width="520">
<figcaption>O gato na barra de menus diz o que precisa de você.</figcaption>
</figure>

<figure>
<img src="assets/screenshots/pt-BR/review.webp" alt="A página Revisão do flib ui: quatro fotos sobre as quais a IA ficou em dúvida, agrupadas sob uma sugestão com o botão Aceitar Trabalho para os 4, e uma receita numa categoria que não está configurada" width="720">
<figcaption>Revisão: aceite a sugestão da IA ou corrija.</figcaption>
</figure>

<figure>
<img src="assets/screenshots/pt-BR/search.webp" alt="A página Busca do flib ui: a busca por banco de dados encontra a imagem de disco de um cliente de banco de dados em Instaladores e dois PDFs em Estudos, cada um com a descrição que a IA escreveu" width="720">
<figcaption>Busca: pelo assunto do arquivo, com filtros para refinar.</figcaption>
</figure>

</div>

## O que ele faz { #what-it-does }

- **Organiza qualquer tipo de arquivo:** fotos e capturas de tela, contratos,
  apostilas, instaladores, planilhas, recibos. Cada um vai para uma categoria
  da sua lista e, quando o conteúdo diz o que ele é, ganha um nome que
  descreve. O que deixa a IA em dúvida espera na revisão por você.
- **Roda sozinho,** [todo dia ou conforme os arquivos chegam](daily-use.md#or-as-files-arrive-watch-mode),
  com o gato na barra de menus avisando quando algo precisa de você e o
  [`flib ui`](daily-use.md#the-interface) para revisar, buscar e desfazer no
  navegador.
- **Encontra os arquivos de novo** pelas palavras do nome e da descrição que a
  IA escreveu depois de lê-los, ou [por significado](daily-use.md#search-by-meaning-optional),
  se você ativar.
- **Funciona com o Claude:** o `flib mcp` é um servidor MCP, para que o Claude
  (ou qualquer cliente MCP) encontre arquivos para você e diga onde um arquivo
  está e de onde veio. O assistente só pergunta: mover um arquivo ou desfazer
  é algo que você ativa (`mcp.read_only: false`), com os riscos explicados.
  Ele recebe caminhos, metadados e as descrições da IA, nunca o conteúdo dos
  arquivos. [Use pelo Claude](mcp.md) explica como
  configurar.
- **Extras para boletos e outros documentos:** quando um documento informa um
  valor ou uma data, o flib guarda isso, para você encontrá-lo por esses dados
  e somar quanto pagou a cada emissor
  ([Contas e valores](daily-use.md#bills-and-amounts)).

## Instalação { #install }

Com o [Homebrew](https://brew.sh):

```sh
brew install luizpereiradev/tap/flib
flib init
flib simulate
```

O `flib init` faz algumas perguntas, testa o flib em *cópias* dos seus
downloads recentes e oferece a execução diária. Depois, o `flib simulate`
mostra o que ele faria com a sua pasta de verdade, sem mover nada (ele
classifica de verdade: trechos dos arquivos vão para o seu provedor, ao custo
de uma execução).
[Primeiros passos](getting-started.md) explica cada etapa, e também a
instalação [a partir do código-fonte](getting-started.md#from-source)
(`git clone` e `./scripts/install.sh`).

## O que sai do seu Mac { #what-leaves-your-mac }

- **Para o provedor de IA que você escolher:** o nome, os metadados e no
  máximo 4.000 caracteres do texto de cada arquivo novo. Com o
  [Ollama](providers.md#a-local-model-with-ollama-ollama) e um modelo neste
  Mac, absolutamente nada (um modelo de nuvem do Ollama, ou um `base_url` em
  outra máquina, repassa tudo isso).
- **Nunca:** arquivos com nome de credencial ou com segredos dentro (eles
  ficam onde estão, sem que nenhuma IA os leia; a busca cobre [o que o flib
  lê de um arquivo](privacy.md#what-the-secret-scan-covers), e um arquivo que
  ele não consegue ler vai para a revisão), o seu índice, os seus logs, o seu
  histórico de desfazer.
- **Só se você ativar:** a busca por significado e o servidor MCP, cada um
  dizendo o que envia e para onde. [Privacidade e segurança](privacy.md) tem
  todos os detalhes.

## O que ele promete { #what-it-promises }

- **A IA só decide; quem move os arquivos é o código.** Nada é apagado, nada
  é sobrescrito.
- **Toda execução pode ser desfeita**, um arquivo ou uma execução inteira.
- **Segredos ficam onde estão**, e nada é baixado do iCloud.

!!! tip "Experimente sem mexer nos seus arquivos"
    Num clone do repositório, `uv sync && uv run python -m scripts.demo /tmp/flib-demo`
    monta uma pasta Downloads fictícia depois de alguns dias de flib, totalmente
    offline, e mostra os comandos para explorá-la. Veja
    [Primeiros passos](getting-started.md#try-it-on-a-demo-library).

!!! note "Status: pré-lançamento da v0.1.0, ainda não divulgado"
    O Homebrew instala o release candidate mais recente (o `flib --version`
    mostra qual, por exemplo `0.1.0rc2`); a v0.1.0 recebe a tag depois de duas
    semanas de uso diário
    ([#24](https://github.com/luizpereiradev/file-librarian/issues/24)). A CI
    roda lint, checagem de tipos e a suíte de testes offline no macOS 15, do
    Python 3.11 ao 3.15. Feito e mantido por uma pessoa só,
    [luizpereiradev](https://github.com/luizpereiradev): relate um problema
    numa [issue](https://github.com/luizpereiradev/file-librarian/issues) e uma
    falha de segurança em particular, como o
    [SECURITY.md](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md)
    (em inglês) descreve.
