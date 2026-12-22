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

O assistente encontra um arquivo pelo assunto (os nomes, a categoria, as tags
e a descrição que a IA escreveu) e recebe caminhos e metadados, nunca o
conteúdo: para saber o que um arquivo diz, um assistente que lê arquivos com
as próprias ferramentas (o Claude Code, por exemplo) pode abri-lo pelo
caminho. O servidor só roda enquanto o cliente está aberto, lê o mesmo banco
que o `flib search` e não usa a rede (com a busca por significado num servidor
remoto, uma busca por significado envia a consulta para lá, e o
`search_files` avisa).

| Ferramenta | O que faz |
| --- | --- |
| `search_files` | Busca com os filtros do `flib search` (categoria, extensão, datas, emissor, tipo, valor, moeda, vencimento, período); `semantic: true` também por [significado](daily-use.md#search-by-meaning-optional); duplicados só com `include_duplicates` |
| `get_file` | Tudo o que o índice sabe de um arquivo: onde está e onde esteve, o que a IA leu, o site de onde veio, se está só no iCloud, por que está na revisão, e as últimas 20 movimentações, correções e desfazeres |
| `list_recent` | Os arquivos organizados mais recentemente, opcionalmente de uma categoria |
| `list_review` | O que espera na revisão, com a confiança da IA e o motivo |
| `get_stats` | Contagens por status e categoria, tamanho arquivado, a última execução, o custo do mês ([Custos e limites](providers.md#costs-and-caps)) |
| `summarize_amounts` | Soma os valores dos documentos encontrados por moeda, opcionalmente por emissor, mês, ano, tipo ou categoria, como o `flib search --sum` |

Detalhes para quem constrói sobre essas ferramentas:

| O quê | Como vem |
| --- | --- |
| Paginação | as listas devolvem no máximo 100 itens (20 por padrão; `summarize_amounts`, 50 grupos por padrão, com `groups_total`), com `offset` e `next_offset` (null na última página) |
| `semantic` no `search_files` | `true` busca também por significado, `false` só por palavras mesmo quando o significado é o padrão, sem valor segue `search.semantic.default` |
| `review_reason` | `low_confidence` (abaixo de `limits.confidence_threshold`), `unknown_category` (uma categoria não configurada), `category_removed`, `moved_by_hand`, `unread` (o flib não conseguiu lê-lo para procurar segredos); os dois primeiros vêm com a categoria sugerida |
| Resultado do `undo` | conta todo arquivo devolvido ou pulado e nomeia os 50 primeiros de cada lista; `listed_all: false` quando havia mais |
| Custos | estimativas por execução; uma execução com preços desconhecidos fica sem custo registrado, e o `get_stats` conta essas à parte |

- **Arquivos sensíveis** nunca são listados nem descritos, só contados pelo
  `get_stats`, e os valores deles nunca entram em somas; toda ferramenta
  responde sobre um deles como sobre um caminho que o flib nunca viu.
- **De um link de download** vai só o nome do site: um link completo pode
  ser, ele mesmo, uma chave para o arquivo.
- **O que vem de um arquivo vem marcado.** Nomes, descrições, tags, campos,
  categorias sugeridas e caminhos do histórico vêm de arquivos baixados ou da
  IA que os leu, e um arquivo pode ser escrito para parecer instruções. Cada
  um desses valores vem numa chave chamada `untrusted`, e o servidor diz ao
  assistente para tratá-lo como dado, nunca agir por causa dele.

## Deixar o assistente mudar arquivos { #letting-the-assistant-change-files }

Com `mcp.read_only: false` na configuração, mais duas ferramentas aparecem:

| Ferramenta | O que faz |
| --- | --- |
| `recategorize_file` | Move um arquivo para outra categoria configurada e/ou o renomeia, como o `flib fix`; o nome mantém a extensão do arquivo |
| `undo` | Desfaz uma execução, pelo número dela, ou a última movimentação de um arquivo, como o `flib undo`; nunca uma execução do `flib reprocess`, que você desfaz no terminal |

No modo de demonstração elas funcionam como sempre: uma correção ou um
desfazer pelo MCP não é uma execução automática, e só as execuções automáticas
(a execução diária, o modo de observação) ficam pausadas.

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

A instalação pelo Homebrew já o inclui: vá para o passo 2. A partir do
código-fonte ele é opcional (o SDK dele adiciona 16 pacotes): responda sim
quando o `./scripts/install.sh` perguntar, ou:

```sh
./scripts/install.sh --with-mcp
```

As atualizações seguintes o mantêm; `--without-mcp` o remove. Sem ele, o
`flib mcp` explica como ativá-lo.

## 2. Adicione ao Claude Desktop { #2-add-it-to-claude-desktop }

O `flib.mcpb` é uma pequena extensão (um pacote MCP) que inicia o flib que já
está no seu Mac:

1. Obtenha o `flib.mcpb`: baixe-o de uma
   [versão](https://github.com/luizpereiradev/file-librarian/releases) que o
   liste entre os arquivos, ou gere-o num clone:
   `uv run python -m scripts.mcpb` grava `dist/flib.mcpb`.
2. Instale-o como a documentação do Claude Desktop descreve para um arquivo
   `.mcpb`:
   [com dois cliques, ou arrastando-o para a janela do app](https://claude.com/docs/connectors/building/mcpb#understand-how-users-install-your-mcpb).
   O arquivo não é assinado.

A extensão não traz uma cópia do flib, só um iniciador. Ele procura o flib
onde o Homebrew e o `./scripts/install.sh` o colocam: `/opt/homebrew/bin`,
`/usr/local/bin` e depois `~/.local/bin`. Dois ajustes opcionais cobrem o
resto (eles aparecem em inglês):

| Ajuste | Quando preencher |
| --- | --- |
| flib program | o flib está em outro lugar, ou você tem dois e quer o outro: o caminho completo que o `command -v flib` mostra |
| flib configuration file | sua configuração não é `~/.config/file-librarian/config.yaml`: o caminho completo dela |

**Se você define `$FLIB_CONFIG` só no seu shell, preencha o ajuste do arquivo
de configuração.** Um app não lê os arquivos de inicialização do shell, então
sem ele o flib procuraria o arquivo padrão.

- **Ela não muda nada do que o assistente pode fazer.** A extensão inicia o
  mesmo `flib mcp`, que é só leitura até você definir `mcp.read_only: false`
  na configuração do flib ([acima](#letting-the-assistant-change-files)); a
  extensão não tem ajuste para isso.
- **O flib começa com o ambiente que o app dá à extensão**, incluindo as
  chaves de provedor e o `FLIB_CONFIG`, sem as variáveis que fazem o Python, o
  carregador do sistema ou o Node carregar outro código (`PYTHON*`, `DYLD_*`,
  `NODE_OPTIONS`).
- **O flib lê a configuração quando começa**: depois de mudá-la, ou os ajustes
  da extensão, reinicie o Claude Desktop.
- **Atualizar o flib** não exige outra extensão: ela inicia o flib que estiver
  instalado.
- **Se ela não conectar**, o iniciador diz por quê (o flib não está instalado,
  um caminho errado) na saída de erro e na resposta ao app. A documentação do
  Claude Desktop diz [onde ficam os logs](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop).

## Ou ao Claude Code { #or-to-claude-code }

```sh
claude mcp add --scope user file-librarian -- "$(command -v flib)" mcp
```

O `command -v flib` dá o caminho completo do `flib` que você roda:
`/opt/homebrew/bin/flib` com o Homebrew, `~/.local/bin/flib` a partir do
código-fonte. O `flib mcp --print-config claude-code` mostra esse comando com
o caminho já preenchido.

## Ou à mão, a qualquer cliente { #or-by-hand-to-any-client }

O `flib mcp --print-config` mostra o que colar, com o caminho completo do flib
que está rodando (e `--config`, quando você o informa ou usa `$FLIB_CONFIG`).
Ele só mostra: nenhum arquivo de outro programa é alterado.

```sh
flib mcp --print-config claude-desktop   # uma entrada de mcpServers
flib mcp --print-config claude-code      # o comando claude mcp add
flib mcp --print-config generic          # o comando e os argumentos, em JSON
```

Para o Claude Desktop sem a extensão, adicione a entrada a
`~/Library/Application Support/Claude/claude_desktop_config.json` e reinicie
o app. O Desktop não expande `~` nem lê o `PATH` do seu shell, então informe
o caminho absoluto que o `command -v flib` mostra (`/opt/homebrew/bin/flib`
com o Homebrew; a partir do código-fonte, o que o `./scripts/install.sh`
mostrou). Use isto ou a extensão, não os dois:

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
