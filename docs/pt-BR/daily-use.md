# Uso diário

```sh
flib simulate             # o plano para a sua pasta de verdade; nada se move, os arquivos vão para a IA para planejar
flib run                  # organiza agora
flib undo                 # desfaz a última execução (--run ID para outra, --file PATH para um arquivo)
flib search "aluguel"     # encontra um arquivo de novo pelo assunto
flib status               # o que espera por você
flib ui                   # o mesmo, no navegador
```

Os arquivos sobre os quais a IA não tem certeza vão para a pasta de revisão
(`_Review` dentro de `~/Downloads/Organized` por padrão; `_Revisar` numa
configuração em português) para você decidir.

## O que espera por você { #what-waits-for-you }

O `flib status` resume o que espera por você, sem citar nenhum arquivo:

```text
--8<-- "pt-BR/status.txt"
```

Ele só lê (sem trava, então funciona durante uma execução e antes da
primeira); `--json` dá o mesmo para scripts, em inglês.

Depois de uma execução *agendada*, quando um arquivo espera na revisão ou com
falha há dois dias ou mais, o flib escreve um resumo de uma linha no log e
mostra uma notificação do macOS, no máximo uma vez por semana e nunca depois
de uma execução que você mesmo iniciou. Ela traz só contagens, porque as
notificações aparecem na tela de bloqueio. Em `summary:`, `notify: false`
mantém só a linha do log, e `every_days` e `min_age_days` definem a frequência
e a paciência. A notificação vem de um pequeno app "file-librarian" que o
`flib schedule` monta com ferramentas do próprio macOS, e que envia uma
primeira notificação para o macOS perguntar se você a permite; se ela nunca
aparecer, veja [Solução de problemas](troubleshooting.md#no-notification-appears).

## A interface { #the-interface }

```sh
flib ui                  # abre o navegador padrão
flib ui --open review    # começa em outra página: status, review, search, activity, settings
flib ui --no-browser     # mostra um link de uso único em vez disso
flib ui --port 8765      # uma porta fixa (padrão: uma livre)
```

O `flib ui` abre uma pequena interface no navegador, que só existe enquanto
você a usa: ela termina depois de 10 minutos sem uso (`ui.idle_minutes`), com
**Encerrar sessão**, ou com Ctrl-C. Roda uma de cada vez; um segundo
`flib ui --open PAGE` abre aquela página na que está rodando. Como ela mantém a
sessão só para você está em
[Privacidade e segurança](privacy.md#the-interface-flib-ui).

![A página Status: 5 arquivos na revisão, 1 com falha, 1 arquivo sensível
deixado no lugar, 1 duplicado separado, a última execução e o custo do
mês](assets/screenshots/pt-BR/status.webp)

- **Status**: as contagens do `flib status`, e [Organizar agora](#organize-now).
- **Revisão**: os arquivos na revisão, agrupados pelo motivo e pela sugestão da
  IA ([abaixo](#review)).
- **Desfazer**: depois de cada ação, e para cada execução e movimentação na
  Atividade. Mostra o que volta para onde, e o que será pulado e por quê,
  antes de fazer qualquer coisa; recusa o que o `flib undo` recusa. Desfazer
  uma correção também faz o flib esquecer o que aprendeu com ela.
- **Busca**: o `flib search` com os filtros, Abrir e Mostrar no Finder, totais
  por moeda e Exportar CSV. Arquivos sensíveis são contados, nunca listados.
- **Atividade**: as execuções dos últimos 7, 30 ou 90 dias: o que cada uma
  moveu para onde, duplicados separados, arquivos sensíveis deixados no lugar
  (contados), uma espera pelo desbloqueio do Mac, e o custo.
- **Configurações**: o essencial sem abrir o arquivo: quando organizar, quem
  classifica (entre os provedores que o arquivo permite; uma chave de API
  aparece só como definida ou não), visão, reconhecimento de texto, busca por
  significado, Downloads e Mesa como entradas, duplicados, categorias
  (adicionar, renomear, remover, dica, subpastas, manter os nomes originais),
  limites de custo, o resumo e o idioma. Cada mudança é conferida como o
  `flib check-config` confere, antes de qualquer gravação; só as chaves que
  você mudou são tocadas, comentários incluídos; o arquivo antigo fica como
  cópia de segurança (`config.yaml.backup-<time>Z`, as 10 últimas) e
  **Restaurar as configurações anteriores** o devolve. Uma categoria que tem
  arquivos é renomeada ou removida com o `flib reprocess`, e o resto (outra
  pasta ou servidor, regras de pasta, o lugar da biblioteca) fica no arquivo,
  que a página abre num editor de texto. Se o arquivo mudou desde que a página
  foi mostrada (editado à mão, outra aba), nada é gravado e a página mostra o
  que mudou.

As páginas funcionam sem JavaScript, e Voltar e Avançar nunca repetem uma
ação. Toda mudança passa pelo mesmo código, trava e registro que a linha de
comando, então o `flib undo` a desfaz também. Durante uma execução, uma ação
avisa e não faz nada; um arquivo que mudou desde que a página foi mostrada é
recusado; nada é sobrescrito.

### Organizar agora { #organize-now }

**Organizar agora…**, na página Status, roda o `flib run` sem terminal. Antes,
ele mostra o que vai acontecer: os itens novos nas suas pastas de entrada, os
duplicados, o que fica para uma próxima execução, o que fica onde está e por
quê (como arquivos que o macOS protege com o Mac bloqueado) e quem os
classifica. Quando o provedor não está neste Mac, ele diz para onde cada
arquivo vai e o que vai junto, como o `flib simulate` faz, e o limite de
custo; nada é enviado até você apertar **Enviar e organizar**. A execução usa
só as suas configurações salvas, com a mesma trava, registro, limite de custo
e regras de arquivos sensíveis, e continua mesmo se a interface fechar. O
Status a mostra em andamento e depois o que ela fez, com Atividade e
Desfazer. Uma execução já em andamento, pastas ou configurações que mudaram
desde a confirmação, ou nenhum provedor pronto (com um link para as
Configurações) são avisados, e nada é iniciado. Itens que chegarem antes de a
execução começar também são organizados, como em qualquer execução; uma
execução que falhou pode ser tentada de novo pelo Organizar agora.

## Revisão { #review }

![A página Revisão: quatro fotos agrupadas sob uma sugestão, Trabalho, com
Aceitar todos; uma receita cuja categoria sugerida não está
configurada](assets/screenshots/pt-BR/review.webp)

Cada arquivo na revisão diz por que está lá: a confiança da IA ficou abaixo de
`limits.confidence_threshold` (com a categoria que ela sugeriu), a categoria
escolhida para ele (pela IA, ou [pelo tipo](providers.md#no-ai-by-type), sem IA)
não está configurada, a categoria dele foi removida
(`flib reprocess --remove-category --to-review`), você mesmo o pôs lá, ou o
flib não conseguiu lê-lo para procurar segredos. Para cada um: **Aceitar** a
sugestão, escolher **outra categoria** ou um **nome novo** (como o `flib fix`,
então o flib aprende com isso), **Devolver para onde estava** (o `flib undo`
daquele arquivo), ou Abrir e Mostrar no Finder para olhar antes. **Aceitar
todos** lista os arquivos de um grupo antes de movê-los (no máximo 500 de cada
vez), numa execução que um Desfazer reverte. Pelo terminal, use o
[`flib fix`](#teaching-it).

Quando a categoria escolhida para um arquivo não está configurada (“Categoria não
configurada: sugestão Receitas”), o cartão oferece **Adicionar Receitas como
categoria e mover para lá…**. Uma página de confirmação diz o que acontece: a
categoria entra no arquivo de configuração como pela página Configurações (sem
dica, com o padrão de nomes, sem subpastas; o arquivo antigo guardado como
cópia de segurança), e quais arquivos vão para lá. Desfazer devolve os
arquivos para a revisão; a categoria fica. O nome é sempre o sugerido,
pela IA ou para o tipo do arquivo, oferecido só quando é feito de letras de a a z (com ou sem acento), dígitos,
espaços simples e `- & ' + ( ) ,` e não é parecido demais com uma das suas
categorias ou com as pastas do próprio flib; senão, o cartão diz por quê.

Pelo terminal: acrescente a categoria em `categories:` na configuração, depois
`flib fix FILE --category Receitas`. Uma configuração do `flib init` não tem
essa lista (usa os padrões do seu idioma), e uma lista que você escreve
substitui os padrões por completo: copie-os antes do `config.example.yaml`. O
`flib check-config` mostra a lista resultante.

Cada cartão mostra uma pequena imagem de uma imagem ou da primeira página de um
PDF, desenhada no seu Mac pelo Quick Look; qualquer outro arquivo mostra a
extensão. As imagens ficam na pasta de cache privada da sua conta e são
apagadas quando os arquivos saem da revisão, e depois de 30 dias de qualquer
forma.

## Busca { #search }

![A página Busca: "banco de dados" encontra a imagem de disco de um cliente de
banco de dados em Instaladores e dois PDFs em Estudos, cada um com a descrição
que a IA escreveu](assets/screenshots/pt-BR/search.webp)

O índice guarda o nome original e o atual de cada arquivo, as tags e a
descrição que a IA escreveu depois de lê-lo. Cada palavra da busca precisa
casar com um deles; acentos não importam e as palavras casam pelo começo. Os
filtros se combinam entre si e com uma busca, ou funcionam sem ela (mais
recentes primeiro):

- `--category NAME`: sem diferenciar maiúsculas; repita ou use vírgulas para
  qualquer uma de várias (`--category estudos,trabalho`).
- `--ext EXT`: com ou sem o ponto; repita ou use vírgulas.
- `--since DATE` / `--until DATE`: `YYYY-MM-DD`, os dois dias incluídos, no
  horário local: quando o flib processou o arquivo pela última vez, não a data
  do próprio documento (`--period`, [abaixo](#amounts-dates-and-issuers)).
- `--limit N`: no máximo esse número de resultados (20 por padrão, até 500).
- Os campos que a IA leu (tipo, emissor, valor, vencimento, período):
  [Valores e datas](#amounts-and-dates).

```sh
flib search "aluguel" --category contratos --since 2026-01-01
flib search --ext pdf --until 2025-12-31 --json
```

Uma categoria, extensão ou data inválida para com uma mensagem dizendo o que
está errado.

```text
--8<-- "pt-BR/search.txt"
```

### Busca por significado (opcional) { #search-by-meaning-optional }

A busca por palavras só acha "contrato de locação" se essas palavras estiverem
no índice. `flib search "contrato de locação" --semantic` acha também um
arquivo descrito como "aditivo do aluguel do apartamento": cada arquivo recebe
um *embedding* (números que põem significados parecidos perto uns dos outros),
e os resultados das duas buscas se juntam, com as palavras exatas ainda na
frente. Vem desligada. Com o [Ollama](https://ollama.com) neste Mac:

1. `ollama pull embeddinggemma` (cerca de 600 MB; multilíngue).
2. Na configuração:

    ```yaml
    search:
      semantic:
        enabled: true
    ```

3. `flib search --reindex` gera os embeddings dos arquivos já indexados; cada
   `flib run` depois gera os do que ele acrescenta ou muda.

Busque com `--semantic`, ou defina `search.semantic.default: true` (então
`--no-semantic` busca por palavras numa busca). Com `--json`, e pelo MCP, cada
arquivo diz como foi encontrado (`source`: `text`, `semantic` ou `both`) e a
`similarity`.

- **Um piso.** Arquivos encontrados só pelo significado precisam ter pelo menos
  `search.semantic.min_similarity` de semelhança (cosseno, 0.25 por padrão),
  já que uma busca por significado sempre tem um arquivo mais próximo; um
  arquivo que casa pelas palavras sempre fica. 0.25 foi medido para o
  `embeddinggemma` num corpus sintético: manteve 43 de 45 pares relacionados e
  descartou 98% dos não relacionados. Para outro modelo, olhe a `similarity`
  dos arquivos que você queria e dos que não queria com `--json` e ponha o
  piso entre elas; `0` o desliga.
- **Prefixos.** O `embeddinggemma` recebe `task: search result | query: `
  antes de uma busca e `title: none | text: ` antes do texto de um arquivo,
  como pede o cartão do modelo; outros modelos não recebem nenhum, a menos que
  `search.semantic.query_prefix` e `document_prefix` digam. Mudar o prefixo de
  documento ou o modelo gera os embeddings da biblioteca de novo.
- **O que entra no embedding** é o que o índice já guarda (nomes, categoria,
  tags, descrição), nunca o conteúdo, e nunca de um arquivo sensível ou
  `never_send`. Qualquer servidor com um endpoint `/embeddings` compatível com
  OpenAI funciona (`search.semantic.base_url`, `model`); a chave opcional vem
  de `FLIB_EMBEDDINGS_API_KEY`, da variável que `search.semantic.api_key_env`
  indicar, ou de `flib key set --provider embeddings`, nunca da chave de
  classificação. Um servidor remoto recebe esse texto e cada busca, o
  `flib check-config` avisa, e o custo não é contado. A Anthropic não tem
  endpoint de embeddings.
- **Falhas.** Se o servidor não responde, a busca avisa e procura por
  palavras; uma execução nunca falha por causa de embeddings. A busca é por
  força bruta: cerca de 0,1 s para 10.000 arquivos, 0,6 s para 50.000.

### Busca dentro dos arquivos (opcional) { #search-inside-files }

Com a busca dentro dos arquivos ligada, o `flib search` também procura no
texto que o flib leu em cada arquivo organizado, neste Mac, e diz onde:

```text
~/Downloads/Organizado/Estudos/scan-0042.pdf
  [Estudos] antes: scan-0042.pdf
  Anotações de aula de biologia celular, semana 3.
  encontrado no texto: página 3 (e mais 2)
```

Vem desligada. O que o índice guarda (marcas das palavras feitas com uma chave
no seu Keychain, nunca o texto), o que uma cópia do banco poderia revelar e o
que o `--forget-text` apaga estão na página de
[privacidade](privacy.md#search-inside-files). Para ligar:

1. Na configuração:

    ```yaml
    search:
      text:
        enabled: true
    ```

2. O `flib reindex` lê os arquivos já organizados, neste Mac (nenhum provedor
   de IA é chamado, nada é enviado). Numa biblioteca grande leva um tempo,
   quase todo reconhecendo texto em imagens: `--simulate` diz quantos arquivos
   e quanto tempo, mais ou menos, `--no-ocr` deixa imagens e PDFs escaneados
   para depois, `--minutes 10` ou `--limit 500` param antes, e o próximo
   `flib reindex` continua de onde parou. Um arquivo só no iCloud nunca é
   lido. Um arquivo cujo reconhecimento de texto falhou, ou cuja leitura
   demorou demais, é lido de novo 1, 3 e 7 dias depois, e então fica como
   ilegível até mudar.

Depois disso, cada `flib run` indexa o que arquiva e então lê arquivos mais
antigos por `search.text.backfill_seconds` (60; 10 no modo watch). A chave é
criada pelo primeiro `flib run` ou `flib reindex` com a opção ligada, nunca
por uma execução agendada; com o Keychain bloqueado, uma execução não indexa
nada daquela vez e o `flib status` diz por quê. Perder a chave inutiliza o
índice: o `flib reindex` cria uma nova e lê os arquivos de novo. Precisa do
SQLite 3.43 ou mais recente (o do próprio Python, nos Macs atuais); o
`flib check-config` avisa quando não dá para funcionar.

**Como casa.** Cada palavra da busca, em maiúsculas ou minúsculas e com ou sem
acento (`orcamento` acha `orçamento`), precisa estar no nome, na descrição, nas
tags ou no texto do arquivo, e pelo menos uma no texto. No texto, uma palavra
casa com ela mesma e com o singular ou o plural (`contrato` acha `contratos`,
`manual` acha `manuals`), nunca com parte de uma palavra (`contrat` não acha
nada ali), e um número casa só com o mesmo número inteiro. Palavras com menos
de 3 letras e as mais comuns (the, para, que...) são ignoradas; não há busca
por frase; texto sem espaços entre as palavras (chinês, japonês, tailandês) não
dá para buscar de verdade. Uma palavra em mais de 50.000 páginas ou partes só
casa com as primeiras 50.000, e a busca avisa que pode faltar arquivo.
Arquivos cujo nome ou descrição casam vêm primeiro, depois os achados pelo
texto, com todas as palavras numa mesma página na frente. `--no-text` deixa o
texto de fora numa busca. Com `--json`, cada arquivo diz `matched_in`,
`text_where` (até 5 páginas, slides ou partes) e `text_state`.

O `flib inspect FILE` diz quanto de um arquivo está indexado, ou por que não;
o `flib status` dá as contagens.

A página Busca do `flib ui` procura dentro dos arquivos do mesmo jeito, na
mesma caixa, e diz onde cada arquivo foi achado ("Encontrado no nome e dentro
do arquivo (página 3)"), nunca uma linha do texto. Ela lê a chave na primeira
busca que precisa dela e nunca cria uma; com o Keychain bloqueado ou ainda sem
chave, procura nos nomes, descrições e tags e diz por quê numa linha.

## Atividade e desfazer { #activity-and-undo }

![A página Atividade: as execuções dos últimos sete dias, por dia, o que cada
uma moveu para onde, uma correção manual, uma movimentação desfeita e o
custo](assets/screenshots/pt-BR/activity.webp)

Toda execução fica registrada e pode ser desfeita, menos os arquivos que você
mudou ou moveu depois, que são pulados e listados:

```sh
flib undo                     # a última execução
flib undo --run 12            # outra execução (o número está na página Atividade)
flib undo --file PATH         # a última operação sobre um arquivo
```

O `flib undo` devolve os duplicados como qualquer movimentação, remove só a
tag do Finder que o flib pôs, e desfaz correções, reprocessamentos e o que um
assistente fez pelo [MCP](mcp.md). Um arquivo só volta para a mesma pasta de
onde veio: o desfazer recusa, dizendo onde o arquivo está agora, quando aquela
pasta virou um link simbólico ou outra pasta, não pode ser lida, ou não dá para
confirmar que é a mesma (um disco externo montado de novo que o flib não
consegue identificar), ou, numa movimentação registrada antes de o flib
guardar de que pasta ela veio, quando outra conta poderia ter mudado essa
pasta ou algo no caminho até ela. Como o registro torna o desfazer confiável
está em
[Privacidade e segurança](privacy.md#how-your-files-are-kept-safe).

### Deixando o flib pegar um arquivo de novo { #letting-flib-take-a-file-again }

Arquivos que o `flib undo` devolveu ficam onde você os pôs: as próximas
execuções os deixam em paz. O mesmo vale para um arquivo que falhou
`limits.max_attempts` vezes (3; o `flib status` diz "desistiu") e para uma
cópia nova de um arquivo organizado que você apagou que falhou isso tudo ao
tentar ocupar o lugar dele. Para deixar o flib arquivá-los mesmo assim:

```sh
flib retry --simulate          # lista os arquivos que o flib deixa em paz; não muda nada
flib retry                     # lista, pergunta e deixa a próxima execução pegá-los
flib retry PATH...             # só estes arquivos
```

O `flib retry` muda só o índice do flib: a próxima execução pega esses
arquivos como novos, um que falhou com as tentativas de volta.

**Quando o provedor está com problemas:**

- **Ele recusa por carga ou não responde** (um limite de taxa, "overloaded", o
  Ollama não iniciado, o Mac sem internet): o flib espera e tenta de novo; se
  continuar, a execução para de enviar e deixa o resto para a próxima, sem
  contar tentativa.
- **Um erro do servidor, uma conexão que cai ou um tempo esgotado** pode ser
  culpa do arquivo: aquele arquivo falha, com uma tentativa contada, e a
  execução segue. **Três arquivos seguidos** falhando assim param a execução,
  e esses três esperam um dia, para a próxima começar por outros.
- **O limite de custo atingido entre as novas tentativas de um arquivo:** ele
  já foi cobrado, então falha com uma tentativa contada; os que ainda não
  foram enviados esperam a próxima execução.
- **Uma resposta que o flib não consegue usar** (um valor fora da faixa, o tipo
  errado, um texto para o qual um arquivo conduziu o modelo) faz falhar só
  aquele arquivo; nenhuma resposta para uma execução.
- Um arquivo sem tentativas por erros do servidor é tentado de novo 1, 3 e 7
  dias depois (mais algumas horas), depois dos que nunca falharam; depois
  disso, fica em paz. O `flib status` diz quando ele é tentado de novo; o
  `flib retry` tenta agora.
- Depois de uma parada, o `flib status`, a página Status e o item da barra de
  menus dizem que o provedor não pôde ser usado, até um arquivo ser
  classificado de novo. Uma chave recusada ou uma conta sem crédito param a
  execução antes de qualquer coisa se mover.

### O que o `flib simulate` envia { #what-flib-simulate-sends }

O `flib simulate` classifica os arquivos novos como o `flib run`, então envia o
que uma execução envia ([O que sai do seu Mac](privacy.md#what-leaves-your-mac))
e custa o que custa classificar. Antes de enviar, diz quantos arquivos vão para
onde e quanto custa (cerca de e no máximo), e pergunta, com não como padrão.
Com um provedor neste Mac, não pergunta; um modelo de nuvem do Ollama, ou um
`base_url` em outra máquina, não está neste Mac, então ele pergunta. No fim, diz o que foi enviado e
quantas respostas voltaram. As respostas ficam guardadas por 7 dias, então o
`flib run` seguinte não paga nada por elas. Durante um `flib run`, ele para
antes de enviar.

### Em scripts: perguntas e `--yes` { #in-scripts-questions-and-yes }

O `flib simulate`, o teste do `flib init`, o `flib reprocess` e o `flib retry`
perguntam antes de enviar arquivos ou mudar qualquer coisa, quando a
**entrada** deles é um terminal, para onde quer que vá a saída
(`flib simulate | less` ainda pergunta; a pergunta vai para o stderr). Sem
terminal (um script, o cron, o launchd), eles não enviam nem mudam nada e saem
com status 1, dizendo para acrescentar `--yes`:

```sh
flib simulate --yes > plano.txt   # envia sem perguntar: para um script
flib retry --yes
flib reprocess --yes
```

O `flib init --yes` nunca envia um arquivo do teste para um provedor fora
deste Mac. O `flib run` envia sem perguntar: rodá-lo é a decisão de
classificar.

## Ensinando o flib { #teaching-it }

Quando um arquivo vai para o lugar errado, corrija:

```sh
flib fix ~/Downloads/Organizado/Outros/scan.pdf --category Estudos
flib fix ~/Downloads/Organizado/_Revisar/documento.pdf --category Contratos --name aluguel-2026
```

O arquivo se move (um nome ocupado ganha `-2`; mudar só maiúsculas e
minúsculas renomeia no lugar; um nome novo sem extensão a mantém, e um que a
mudaria é recusado, a menos que você acrescente `--change-extension`; a página
Revisão sempre a mantém), o índice, a
busca e a tag do Finder acompanham, e o `flib undo` desfaz. Se o flib for
interrompido no meio de uma correção, o próximo comando termina a correção
inteira ou deixa o arquivo como estava. Mover ou renomear um arquivo à mão
também funciona: rode `flib reconcile` e o índice se atualiza. As correções de
categoria vão como exemplos nos pedidos seguintes (`provider.max_examples`,
10, até 50; `0` não envia nenhum), para o classificador parar de repetir o
erro.

A `hint` de cada categoria na configuração é a principal alavanca para
classificações erradas. Depois de mudar categorias, dicas, regras de nome ou
o modelo, o `flib reprocess` arquiva de novo o que já está organizado,
perguntando antes de enviar (com uma estimativa de custo) e antes de mover;
suas correções e os nomes dos arquivos são mantidos, e o `flib undo` desfaz
tudo:

```sh
flib reprocess --simulate          # classifica e mostra o que seria movido; não move nada
flib reprocess                     # pergunta antes de enviar, depois antes de mover
flib reprocess --rename-category Docs Documentos   # depois de renomear uma categoria na configuração
flib reprocess --remove-category Diversos          # depois de remover uma
```

Filtros, migrações, layouts e as outras opções:
[o guia](https://luizpereiradev.github.io/file-librarian/guide/#changing-your-rules) (em inglês).

## Ou conforme os arquivos chegam (modo watch) { #or-as-files-arrive-watch-mode }

```sh
flib schedule --mode watch    # roda alguns minutos depois que algo chega numa pasta de entrada
flib schedule --mode both     # watch, com a execução diária como rede de segurança
```

O macOS inicia o flib quando uma pasta de entrada muda, no máximo uma vez a
cada `schedule.watch_min_interval_minutes` (5). O flib pega um item quando ele
fica sem mudar por `schedule.watch_quiet_seconds` (5 minutos), espera os
downloads em andamento e roda uma vez para tudo o que chegou. Uma partida sem
nada novo não custa nada. As execuções automáticas respeitam
`limits.max_cost_usd_per_day` (três vezes o limite por execução). O resumo
periódico só vem depois da execução diária, então escolha `both` se quiser
recebê-lo. Todas as opções, e o que o flib não consegue detectar:
[o guia](https://luizpereiradev.github.io/file-librarian/guide/#watch-mode-organizing-files-as-they-arrive) (em inglês).

## Valores e datas { #amounts-and-dates }

De cada documento, o flib também guarda alguns fatos que ele informa, para
você encontrar um contrato, uma passagem ou um recibo por eles e somar valores.

### Valores, datas e emissores { #amounts-dates-and-issuers }

A IA anota o que o próprio documento informa, e deixa de fora o que ele não
informa (ela é instruída a nunca adivinhar):

- `kind`: um de `bill`, `receipt`, `invoice`, `statement`, `contract`,
  `payslip`, `tax`, `ticket`, `policy`, `report`, `form`, `letter`,
  `manual`, `other`;
- `issuer`: a organização de onde ele vem (nunca uma pessoa física);
- `amount` e `currency`: o total ou o valor devido, com o código ISO 4217;
- `document_date`, `due_date` e `period`: o mês ou o ano a que ele se refere
  (o mês de consumo de uma conta, o ano-base de um imposto).

Um valor que o flib não consegue ler é descartado, nunca adivinhado, e números
de documento, de conta e de identidade nunca são guardados
([como os valores são lidos](https://luizpereiradev.github.io/file-librarian/guide/#amounts-dates-and-issuers), em inglês).
Os resultados mostram os campos numa linha
(`bill · Power Co · USD 103.91 · due 2026-09-20 · for 2026-08`). Filtros,
combinados com os outros e com uma busca:

- `--issuer NAME`: maiúsculas, acentos, pontuação e formas jurídicas não
  importam (`--issuer "power co"` acha `POWER CO, Inc.`);
- `--kind KIND`: repita ou use vírgulas para qualquer um de vários;
- `--min-amount N` / `--max-amount N`, os dois incluídos; `--currency CODE`;
- `--due-before DATE` / `--due-after DATE`, o próprio dia excluído;
- `--period 2026` ou `--period 2026-09`: o período a que o documento se
  refere, senão o mês da data dele.

O `--sum` soma os valores de tudo o que casa em vez de listar, por moeda
(nunca entre moedas); `--by issuer`, `month`, `year`, `kind` ou `category`
agrupa os totais. Com `--sum`, uma busca casa só por palavras, não por
significado:

```sh
flib search --sum --by kind                             # tudo, por tipo de documento
flib search --issuer "Power Co" --period 2026 --sum     # quanto paguei à Power Co em 2026?
flib search --kind invoice --period 2026 --sum --by month --json
flib search --kind invoice --due-after 2026-11-20       # faturas que vencem depois desse dia
```

```text
--8<-- "pt-BR/search-sum.txt"
```

Arquivos organizados antes de o flib guardar esses campos não os têm:
o [`flib reprocess --fill-fields`](https://luizpereiradev.github.io/file-librarian/guide/#filling-in-the-fields-of-files-already-filed)
(em inglês) pergunta à IA só sobre esses.
