---
title: flib, uma pasta Downloads organizada no seu Mac
hide:
  - navigation
---

# flib

**O flib organiza o que cai na pasta Downloads do seu Mac, seja qual for o
tipo de arquivo: uma IA lê cada arquivo novo e escolhe a categoria e o nome,
código determinístico move o arquivo, e um índice SQLite local encontra tudo de
novo.**

![O flib run arquiva seis downloads em Contratos, Imagens, Instaladores, Estudos e Outros; a pasta organizada em árvore; depois a página Revisão do flib ui, onde um clique aceita um grupo de quatro fotos](assets/demo/flib-pt-BR.gif)

| Em Downloads | Depois do `flib run` |
| --- | --- |
| `untitled.docx` | `Contratos/2026-11-29_escopo-de-trabalho-northbeam.docx` |
| `IMG_3318.jpg` | `Imagens/IMG_3318.jpg` |
| `setup-latest.dmg` | `Instaladores/setup-latest.dmg` |
| `container-networking-notes.pdf` | `Estudos/2026-11-29_container-networking-notes.pdf` |

Meses depois, `flib search "migração de api"` encontra aquele escopo de
trabalho pelo que a IA leu nele.

```sh
brew install luizpereiradev/tap/flib
flib init        # algumas perguntas, um teste em cópias dos seus arquivos, a execução diária
flib simulate    # o que ele faria, sem mover nada (trechos vão para o seu provedor)
```

[Primeiros passos](getting-started.md) explica cada etapa, e também a
instalação [a partir do código-fonte](getting-started.md#from-source). Ainda
sem chave de API? Escolha `demo` no `flib init`: nada é enviado.

- **Roda em** Macs com Apple silicon, na versão principal atual do macOS
  ([requisitos](getting-started.md#requirements)).
- **Roda inteiro no seu Mac** com o Ollama e um modelo neste Mac (não um
  [modelo de nuvem do Ollama](providers.md#a-local-model-with-ollama-ollama)).
  Fora isso, o nome, os metadados e até 4.000 caracteres do texto de cada
  arquivo novo vão para o provedor que você escolher
  ([o que sai do seu Mac](privacy.md#what-leaves-your-mac)).
- **Custa,** no modelo hospedado padrão, cerca de US$ 0,07 para 150 downloads de
  exemplo, só texto ([a medição](https://luizpereiradev.github.io/file-librarian/quality/#baselines),
  em inglês); cada execução tem um limite padrão de US$ 1
  ([custos e limites](providers.md#costs-and-caps)).
- **Status:** versão de pré-lançamento, feita por uma pessoa só até aqui: o
  Homebrew instala o release candidate mais recente da v0.1.0. Sugestões e
  relatos são bem-vindos nas
  [issues](https://github.com/luizpereiradev/file-librarian/issues); relate uma
  falha de segurança em particular, como o
  [SECURITY.md](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md)
  (em inglês) descreve.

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
  apostilas, instaladores, planilhas, recibos, cada um numa categoria da sua
  lista, com um nome que descreve quando o conteúdo diz o que ele é. O que
  deixa a IA em dúvida espera na revisão por você.
- **Roda sozinho,** [todo dia ou conforme os arquivos chegam](daily-use.md#or-as-files-arrive-watch-mode),
  com o gato na barra de menus avisando quando algo precisa de você e o
  [`flib ui`](daily-use.md#the-interface) para revisar, buscar e desfazer.
- **Encontra os arquivos de novo** pelo nome e pela descrição que a IA
  escreveu, ou [por significado](daily-use.md#search-by-meaning-optional).
  Ele também anota a data de um documento e de quem ele vem, para você
  [refinar uma busca por eles](daily-use.md#amounts-and-dates).
- **Funciona com o Claude:** o [`flib mcp`](mcp.md) deixa o Claude (ou
  qualquer cliente MCP) encontrar arquivos para você, só para leitura por
  padrão. Ele recebe caminhos, metadados e as descrições da IA, nunca o
  conteúdo dos arquivos.

## O que ele promete { #what-it-promises }

- **A IA só decide; quem move os arquivos é o código.** Nada é apagado, nada
  é sobrescrito, e toda execução pode ser desfeita, um arquivo ou uma execução
  inteira.
- **O que sai do seu Mac:** o nome, os metadados e no máximo 4.000 caracteres
  do texto de cada arquivo novo, para o provedor que você escolher; com o
  [Ollama](providers.md#a-local-model-with-ollama-ollama) e um modelo neste
  Mac, nada (um modelo de nuvem do Ollama ou um `base_url` em outro lugar
  repassa tudo isso). Arquivos com nome de credencial ou com segredos ficam onde
  estão, nunca enviados (a busca cobre [o que o flib lê de um
  arquivo](privacy.md#what-the-secret-scan-covers), e um arquivo que ele não
  consegue ler vai para a revisão); o índice, os logs e o histórico de desfazer
  nunca saem. A
  busca por significado e o servidor MCP ficam desligados até você ativá-los.
  [Privacidade e segurança](privacy.md) tem todos os detalhes.
- **Nada é baixado do iCloud.**
