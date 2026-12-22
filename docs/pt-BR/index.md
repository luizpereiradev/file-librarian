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

![O flib run arquiva seis downloads: um CSV em Outros, um recibo escaneado em Financeiro, anotações em Estudos, um contrato em Contratos, uma foto em Imagens e uma imagem de disco em Instaladores; depois a pasta organizada em árvore](assets/demo/pt-BR/run.gif){ .flib-hero }

| Em Downloads | | Depois do `flib run` |
| --- | :-: | --- |
| `untitled.docx` | → | `Contratos/2026-11-29_escopo-de-trabalho-northbeam.docx` |
| `IMG_3318.jpg` | → | `Imagens/IMG_3318.jpg` |
| `setup-latest.dmg` | → | `Instaladores/setup-latest.dmg` |
| `container-networking-notes.pdf` | → | `Estudos/2026-11-29_container-networking-notes.pdf` |

## Instalação { #install }

```sh
brew install luizpereiradev/tap/flib
flib init        # algumas perguntas, um teste em cópias dos seus arquivos, a execução diária
flib simulate    # o que ele faria, sem mover nada (trechos vão para o seu provedor)
```

[Primeiros passos](getting-started.md) explica cada etapa, e também a
instalação [a partir do código-fonte](getting-started.md#from-source).
**Não precisa de chave de API para começar:** escolha
[`by-type`](providers.md#no-ai-by-type) no `flib init`, e os arquivos são
separados por tipo, sem IA e sem enviar nada.

| | |
| --- | --- |
| 🖥️ **Roda em** | Macs com Apple silicon, na versão principal atual do macOS ([requisitos](getting-started.md#requirements)) |
| 🔒 **Tudo local** | com o Ollama e um modelo neste Mac (não um [modelo de nuvem do Ollama](providers.md#a-local-model-with-ollama-ollama)); fora isso, um trecho de cada arquivo novo vai para o provedor que você escolher ([o que sai do seu Mac](privacy.md#what-leaves-your-mac)) |
| 💸 **Custa** | cerca de US$ 0,07 para 150 downloads de exemplo no modelo hospedado padrão, só texto ([a medição](https://luizpereiradev.github.io/file-librarian/quality/#baselines), em inglês); cada execução tem um limite padrão de US$ 1 ([custos e limites](providers.md#costs-and-caps)) |
| 🚧 **Status** | versão de pré-lançamento, feita por uma pessoa só até aqui: o Homebrew instala o release candidate mais recente da v0.1.0. Sugestões e relatos são bem-vindos nas [issues](https://github.com/luizpereiradev/file-librarian/issues); relate uma falha de segurança em particular, como o [SECURITY.md](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md) (em inglês) descreve |

## O que ele faz { #what-it-does }

<div class="flib-features" markdown>
<div class="flib-feature" markdown>
<img src="assets/demo/pt-BR/auto.gif" alt="A página Configurações do flib ui, escolhendo rodar quando chegarem arquivos; depois o gato na barra de menus do macOS com o menu aberto">
<div markdown>
**🐈 Roda sozinho**

[Todo dia, ou assim que um arquivo chega](daily-use.md#or-as-files-arrive-watch-mode). Um gato na barra de menus levanta a pata quando algo precisa de você. Sem regras para escrever: as categorias são suas, e o `flib init` pode pegá-las das [pastas que você já tem](configuration.md#folders-you-already-have).
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/pt-BR/review.gif" alt="A página Revisão do flib ui: quatro fotos sobre as quais a IA não teve certeza, agrupadas sob uma sugestão; um clique move as quatro para Trabalho">
<div markdown>
**🤔 Quando não tem certeza, pergunta**

Um arquivo que deixa a IA em dúvida espera na revisão em vez de ser arquivado errado. O [`flib ui`](daily-use.md#the-interface) abre uma página local onde um clique aceita o grupo inteiro, ou você escolhe outra categoria.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/pt-BR/undo.gif" alt="Uma confirmação no flib ui: desfazer a movimentação de quatro arquivos para Trabalho; eles voltam para a revisão e nada é sobrescrito">
<div markdown>
**↩️ Desfaz qualquer coisa**

Um arquivo ou uma execução inteira, pelo terminal ou pela página. Cada movimentação é registrada antes de acontecer; nada é apagado nem sobrescrito.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/pt-BR/search.gif" alt="Um terminal: flib search api encontra uma pasta de projeto e um contrato baixado como untitled.docx, cada um com a descrição que a IA escreveu">
<div markdown>
**🔎 Encontra pelo que o arquivo é**

O `flib search` procura na descrição que a IA escreveu, não só no nome: o `untitled.docx` aparece quando você busca pelo assunto dele. Opcional: [por significado](daily-use.md#search-by-meaning-optional) e dentro do texto dos arquivos.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/pt-BR/claude.gif" alt="O Claude, com o flib conectado por MCP, recebe a pergunta de onde está um escopo de trabalho; ele chama a busca do flib e responde com o caminho e a descrição do arquivo">
<div markdown>
**💬 Pergunte ao Claude onde está um arquivo**

O [`flib mcp`](mcp.md) deixa o Claude (ou qualquer cliente MCP) buscar na sua biblioteca. Ele recebe caminhos e descrições, nunca o conteúdo dos arquivos, e é só leitura por padrão. Para o Claude Desktop há um [arquivo de extensão](mcp.md#2-add-it-to-claude-desktop), o `flib.mcpb`.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/pt-BR/category.gif" alt="A página Revisão oferece adicionar Receitas como categoria e mover o arquivo para lá">
<div markdown>
**🗂️ Cresce com você**

Quando um arquivo não cabe em nenhuma categoria sua, o flib sugere uma nova e oferece criá-la. Prefere os seus nomes de arquivo? O [`naming.keep_original`](configuration.md#keeping-the-original-names) organiza sem renomear.
</div>
</div>
<div class="flib-feature" markdown>
<img src="assets/demo/pt-BR/private.png" alt="Um terminal: o flib status mostra 5 arquivos em revisão, 1 arquivo sensível deixado onde estava, duplicados separados e o custo do mês">
<div markdown>
**🔐 Cuidado com o que envia**

Arquivos com nome de credencial ou com segredos ficam onde estão e nunca são enviados. Antes de qualquer coisa ir para um provedor fora deste Mac, o flib diz o que vai para onde e pergunta. Com o Ollama, nada sai.
</div>
</div>
</div>

## Como funciona { #how-it-works }

A IA só decide; quem move os arquivos é o código.

<div class="flib-flow" markdown>
1. **Um arquivo novo chega** em Downloads. Tem nome de credencial ou um segredo dentro? Fica onde está, nunca enviado.
2. **A IA devolve só dados:** uma categoria, um nome, uma descrição e o grau de certeza.
3. **O código confere a resposta.** Está na sua lista e com certeza suficiente: ele move o arquivo, sem sobrescrever nada. Senão, o arquivo espera você na revisão.
4. **Um índice local e um registro para desfazer** guardam tudo, para o `flib search`, o `flib undo`, o `flib ui` e o Claude por MCP.
</div>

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
