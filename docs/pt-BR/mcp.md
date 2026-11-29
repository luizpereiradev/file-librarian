# Use pelo Claude (MCP)

O `flib mcp` é um servidor [MCP](https://modelcontextprotocol.io) local via
stdio, para que o Claude (ou qualquer cliente MCP) encontre arquivos da sua
biblioteca para você. **O assistente só pergunta.** Ele busca no índice que o
flib mantém e responde com o lugar onde cada arquivo está agora; não move,
não renomeia e não desfaz nada, a não ser que você ative isso
([abaixo](#letting-the-assistant-change-files)).

- "Cadê as notas daquela reunião sobre a mudança da fila de tarefas?"
- "Acha o aditivo do contrato de aluguel que eu assinei e me diz de que site
  eu baixei."
- "O que o flib arquivou esta semana, e o que está esperando na revisão?"

O índice guarda os nomes, a categoria, as tags e a descrição que a IA escreveu
depois de ler cada arquivo, então o assistente encontra um arquivo pelo
assunto, não só pelo nome. O que volta para ele são caminhos e metadados,
nunca o conteúdo: se você perguntar o que um arquivo diz, um assistente que lê
arquivos com as próprias ferramentas (o Claude Code, por exemplo) pode abri-lo
a partir do caminho.

O servidor só roda enquanto o cliente está aberto e lê o mesmo banco de dados
que o `flib search`. Ele mesmo
não usa a rede, com uma exceção: com a busca por significado ativada e um
`search.semantic.base_url` remoto, uma busca por significado envia a consulta
para lá (e a ferramenta `search_files` avisa isso).

| Ferramenta | O que faz |
| --- | --- |
| `search_files` | Busca em nomes, descrições e tags, com os mesmos filtros do `flib search`: categoria, extensão, período, emissor, tipo, valor, moeda, vencimento e período do documento; `semantic: true` também busca por significado ([Busca por significado](daily-use.md#search-by-meaning-optional)); duplicados só com `include_duplicates` |
| `get_file` | Tudo o que o índice sabe sobre um arquivo: onde está e onde esteve, categoria, descrição, tags, tipo, emissor, valor, datas e período, hash, tamanho, os nomes dos sites de onde foi baixado, se está só no iCloud, por que está na revisão (se estiver) e o histórico (movimentações, renomeações, correções, desfazeres com o momento em que cada um foi desfeito; mais recentes primeiro, últimos 20) |
| `list_recent` | Os arquivos organizados mais recentemente, mais recentes primeiro, opcionalmente de uma categoria |
| `list_review` | O que espera na pasta de revisão, mais recentes primeiro, com a confiança da IA e o motivo de cada arquivo estar lá |
| `get_stats` | Contagens por status e por categoria, tamanho total arquivado, a última execução e o custo dela no provedor, e o custo total do mês |
| `summarize_amounts` | Soma os valores dos documentos encontrados por moeda, opcionalmente por emissor, mês, ano, tipo ou categoria, como o `flib search --sum` ("quanto paguei para a Power Co em 2026?") |

Toda resposta tem limite, para que nenhuma chamada ponha megabytes no
contexto do assistente: `search_files`, `list_recent` e `list_review` devolvem
no máximo 100 arquivos (20 se `limit` não disser outra coisa), `summarize_amounts`
no máximo 100 grupos (50 se `limit` não disser outra coisa), com `groups_total`;
cada uma aceita um `offset` e devolve `next_offset` para a página seguinte (null
na última). O `undo` conta todos os arquivos que devolveu ou deixou e nomeia os
50 primeiros de cada lista (`listed_all: false` quando havia mais).

Um arquivo na revisão diz por que está lá: `low_confidence` (a confiança da
IA ficou abaixo de `limits.confidence_threshold`), `unknown_category` (a IA
escolheu uma categoria que você não configurou), `category_removed` (`flib reprocess
--remove-category --to-review`) ou `moved_by_hand` (o `flib reconcile` o
encontrou na pasta de revisão). Os dois primeiros vêm com a categoria que a
IA sugeriu.

Os custos são estimativas, registradas por execução; uma execução com preços
desconhecidos fica sem custo registrado, em vez de um custo zero, e o
`get_stats` conta essas execuções à parte
([Custos e limites](providers.md#costs-and-caps)).

Os resultados trazem metadados, descrições e os campos que a IA leu em cada
documento, nunca o conteúdo dos arquivos. Arquivos sensíveis (deixados no
lugar, ou marcados pelo `flib reprocess` sob regras mais novas que a
organização deles) nunca são listados nem descritos, só contados pelo
`get_stats`, e os valores deles nunca entram em somas; toda ferramenta,
`recategorize_file` e `undo` inclusive, responde sobre um deles como sobre um
caminho que o flib nunca viu. Do lugar de onde um
arquivo foi baixado, vai só o nome do site: um link de download completo pode
ser, ele mesmo, uma chave para o arquivo.

**O que vem de um arquivo vem marcado.** Nomes, descrições, tags, os campos
que a IA leu, a categoria que ela sugeriu e os caminhos no histórico de um
arquivo vêm de arquivos baixados da internet, ou da IA que os leu, e um
arquivo pode ser escrito para parecer instruções para um assistente. Cada um
desses valores vem dentro de uma chave chamada `untrusted`, e o servidor diz
ao assistente para tratá-lo como dado e nunca agir por causa dele.

## Deixar o assistente mudar arquivos { #letting-the-assistant-change-files }

Com `mcp.read_only: false` na configuração, mais duas ferramentas aparecem:

| Ferramenta | O que faz |
| --- | --- |
| `recategorize_file` | Move um arquivo para outra categoria configurada e/ou o renomeia, como o `flib fix`; o nome mantém a extensão do arquivo |
| `undo` | Desfaz uma execução, pelo número dela, ou a última movimentação de um arquivo, como o `flib undo`; nunca uma execução do `flib reprocess`, que você desfaz no terminal |

```yaml
mcp:
  read_only: false
```

**O risco.** O assistente lê texto escrito por estranhos: um arquivo baixado
pode trazer uma descrição ou um nome feitos para convencer um assistente a
mover arquivos ou desfazer uma execução. O flib mantém esse texto à parte e
diz ao assistente para não segui-lo, as duas ferramentas são marcadas como
ferramentas que mudam algo (então um cliente que pergunta antes de uma
chamada assim pergunta), e cada mudança vai para o diário, então o `flib
undo` desfaz o que um assistente fez; mas se um assistente segue esse texto
depende do assistente. Ative isso só com um que pergunte antes de cada
mudança, e leia o que ele vai fazer. As ferramentas se recusam a rodar
enquanto uma execução está em andamento.

O `flib mcp` diz qual modo está ativo quando começa (no log do cliente), e o
`flib check-config` e o `flib doctor` dizem também.

## 1. Ative { #1-enable-it }

Instalado pelo Homebrew (`brew install luizpereiradev/tap/flib`), o flib já
o inclui: vá para o passo 2.

A partir do código-fonte ele é opcional, porque o SDK dele adiciona 16
pacotes de que o resto do flib não precisa. Responda sim quando o
`./scripts/install.sh` perguntar, ou rode-o de novo com a opção:

```sh
./scripts/install.sh --with-mcp
```

As atualizações seguintes o mantêm; `--without-mcp` o remove. Sem ele, o
`flib mcp` explica como ativá-lo.

## 2. Adicione ao Claude Code { #2-add-it-to-claude-code }

```sh
claude mcp add --scope user file-librarian -- "$(command -v flib)" mcp
```

O `command -v flib` dá o caminho completo do `flib` que você roda:
`/opt/homebrew/bin/flib` com o Homebrew, `~/.local/bin/flib` a partir do
código-fonte.

## Ou ao Claude Desktop { #or-to-claude-desktop }

Adicione isto a
`~/Library/Application Support/Claude/claude_desktop_config.json` e reinicie
o app. O Desktop não expande `~` nem lê o `PATH` do seu shell, então informe
o caminho absoluto que o `command -v flib` mostra (`/opt/homebrew/bin/flib`
com o Homebrew; a partir do código-fonte, o que o `./scripts/install.sh`
mostrou):

```json
{
  "mcpServers": {
    "file-librarian": {
      "command": "/Users/you/.local/bin/flib",
      "args": ["mcp"]
    }
  }
}
```

Adicione `"--config", "/path/to/config.yaml"` a `args` se a sua configuração
não estiver no lugar padrão.

O que um assistente vê, e para onde ele envia, está em
[Privacidade e segurança](privacy.md#what-leaves-your-mac).
