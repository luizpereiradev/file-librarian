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

Quando o flib passa a rodar sozinho, os arquivos sobre os quais ele ficou em
dúvida esperam na pasta de revisão, e você só os vê se for olhar. O
`flib status` resume tudo sem citar nenhum arquivo:

```text
--8<-- "pt-BR/status.txt"
```

(Com `language: pt-BR`, a linha de comando e a interface falam português; o `--json`, os logs e o `--help` continuam em inglês.)

Ele só lê (sem lock, então funciona enquanto uma execução está em andamento, e
antes da primeira); `--json` dá o mesmo para scripts.

Você não precisa se lembrar de rodá-lo: depois de uma execução *agendada*,
quando um arquivo está esperando na revisão ou com falha há dois dias ou mais, o
flib escreve um resumo de uma linha no log da execução e mostra uma notificação
do macOS, como "3 files wait for review, 1 failed. Run `flib status` for
details." Ele faz isso no máximo uma vez por semana, e nunca depois de um
`flib run` que você mesmo iniciou. A notificação traz só contagens, nunca um
nome de arquivo, porque as notificações aparecem na tela de bloqueio. Ajuste em
`summary:` na configuração: `notify: false` mantém só a linha do log;
`every_days` e `min_age_days` definem a frequência e quanto ele espera.

A notificação vem de "file-librarian", com ícone próprio: o `flib schedule`
monta um pequeno app notificador para ela dentro do ambiente do próprio flib
(nunca em /Applications), com ferramentas que já vêm no macOS, e envia uma
primeira notificação para que o macOS pergunte nessa hora se você permite.
Permita (ou depois, em Ajustes do Sistema > Notificações > file-librarian). Se
o app não puder ser montado, as notificações chegam assim mesmo, mostradas como
Editor de Scripts; o `flib status` diz qual está em uso. Se a notificação nunca
aparecer, veja [Solução de problemas](troubleshooting.md#no-notification-appears).

## A interface { #the-interface }

```sh
flib ui                  # abre o navegador padrão
flib ui --open review    # começa em outra página: status, review, search, activity, settings
flib ui --no-browser     # mostra um link de uso único em vez de abrir
flib ui --port 8765      # uma porta fixa (padrão: uma livre)
```

O `flib ui` abre uma pequena interface no navegador, clara ou escura como o seu
Mac. Ela lê o mesmo índice que a linha de comando e só existe enquanto você a
usa: termina depois de 10 minutos sem uso (`ui.idle_minutes`), com
**Encerrar sessão** ou com Ctrl-C. Roda uma de cada vez: um segundo
`flib ui --open PAGE` abre aquela página na que já está rodando (no navegador
onde ela roda) e sai. Como ela mantém a sessão só com você está em
[Privacidade e segurança](privacy.md#the-interface-flib-ui).

![A página Status: 5 arquivos em revisão, 1 com falha, 1 arquivo sensível
deixado no lugar, 1 duplicado separado, a última execução e o custo deste
mês](assets/screenshots/pt-BR/status.webp)

- **Status**: as contagens do `flib status`.
- **Revisão**: os arquivos esperando na pasta de revisão, agrupados pelo motivo
  de estarem lá e pelo que a IA sugeriu. Para cada um: **Aceitar** a sugestão,
  escolher **outra categoria** ou um **novo nome** (o mesmo que o `flib fix`,
  então o flib aprende com isso), **Devolver para onde estava** (o `flib undo`
  daquele arquivo: de volta em Downloads, onde as próximas execuções o deixam),
  e **Abrir** ou **Mostrar no Finder** para olhar antes. Um grupo com sugestão
  tem **Aceitar todos**, que lista os arquivos antes de movê-los (no máximo 500
  por vez, nunca um que falte no disco), como uma execução só, que um único
  Desfazer reverte.
- **Desfazer**: depois de cada ação, e para cada execução e cada movimentação
  em Atividade. Mostra o que vai ser devolvido, e para onde, e o que vai ser
  pulado e por quê (movido de novo por uma execução posterior, editado desde
  então, o lugar antigo ocupado), antes de fazer qualquer coisa; recusa o que o
  `flib undo` recusa, com o mesmo motivo. Desfazer uma correção também faz o
  flib esquecer o que aprendeu com ela.
- **Busca**: o `flib search` com seus filtros (chips de categoria e de tipo, as
  datas, o emissor, os valores, o vencimento, o período), **Abrir** e
  **Mostrar no Finder** para cada resultado, totais por moeda como o
  `flib search --sum` soma, e **Exportar CSV**. Arquivos sensíveis nunca são
  listados ali; são contados.
- **Atividade**: as execuções dos últimos 7, 30 ou 90 dias, por dia: o que cada
  uma moveu para onde, duplicados separados, arquivos sensíveis deixados no
  lugar (contados, nunca nomeados), uma espera pelo desbloqueio do Mac, e o
  custo.
- **Configurações**: o essencial, sem abrir o arquivo. Quando organizar
  (desligado, todo dia num horário, conforme os arquivos chegam, ou os dois: o
  `flib schedule` a partir da página), quem classifica (uma escolha entre os
  provedores que o arquivo já permite, com o que cada um envia; a chave de API
  só aparece como definida ou não definida), visão, reconhecimento de texto e
  busca por significado (cada um diz o que sai do Mac), Downloads e a Mesa como
  pastas de entrada (a Mesa com as regras cuidadosas do `flib init`),
  duplicados, categorias (adicionar, renomear, remover, dica, subpastas, ou manter o nome
  original de todo arquivo), os
  limites de custo, a notificação de resumo, e o idioma (que
  também é o da interface: inglês ou português do Brasil, a partir da próxima
  página). Cada alteração é verificada como o `flib check-config` verifica
  **antes** de ser gravada; um valor recusado aparece com o campo e o motivo, e
  nada é gravado. Só as chaves que você alterou são mexidas: seus comentários e
  a ordem do arquivo ficam. O arquivo antigo é guardado como backup ao lado
  dele (`config.yaml.backup-<time>Z`, os 10 mais recentes), e
  **Restaurar as configurações anteriores** o coloca de volta depois de mostrar
  o que muda. Uma categoria que tem arquivos é renomeada ou removida com
  `flib reprocess --rename-category` / `--remove-category`, que os movem: a
  página diz isso em vez de fazer. Todo o resto (outra pasta ou servidor,
  regras de pasta, o lugar da biblioteca) fica no arquivo; a página diz o que
  é, abre o arquivo num editor de texto e indica o `flib check-config` e o
  `flib doctor`. Se o arquivo mudou desde que a página foi mostrada (editado à
  mão, outra aba), nada é salvo e a página o mostra como ele está.

As páginas funcionam sem JavaScript. Uma busca vai no formulário, não no
endereço, e Voltar e Avançar funcionam: nunca repetem uma ação. Toda alteração
passa pelo mesmo código, lock e journal da linha de comando, então o
`flib undo` também a reverte. Se uma execução está em andamento, a ação avisa e
não faz nada; se um arquivo mudou desde que a página foi mostrada (movido,
desfeito, tratado em outra aba), ela é recusada, nunca executada. Nada é
sobrescrito: um nome já ocupado recebe o próximo número livre. Arquivos
sensíveis nunca são listados nem tocados.

## Revisão { #review }

![A página Revisão: quatro fotos agrupadas sob uma sugestão, Trabalho, com
Aceitar Trabalho para os 4; uma receita cuja categoria sugerida, Receitas, não
está configurada](assets/screenshots/pt-BR/review.webp)

Cada arquivo em revisão diz por que está lá: a confiança da IA ficou abaixo de
`limits.confidence_threshold` (com a categoria que ela sugeriu), a IA escolheu
uma categoria que você não configurou, a categoria dele foi removida
(`flib reprocess --remove-category --to-review`), ou você mesmo o moveu para a
pasta de revisão. Decida na interface, ou no terminal com
[`flib fix`](#teaching-it).

Quando a IA escolheu uma categoria que não está configurada (“Categoria não
configurada: sugestão Receitas”), o cartão oferece **Adicionar Receitas como
categoria e mover o arquivo para lá…** (e, para um grupo, para todos de uma vez).
Uma página de confirmação diz exatamente o que acontece: a categoria entra no
arquivo de configuração como se você a tivesse adicionado nas Configurações (sem
dica, nomes pelo padrão de nomes, sem subpastas; o arquivo anterior fica como
backup), qual pasta ela usa e quais arquivos vão para lá. Desfazer devolve os
arquivos para a revisão; a categoria continua, e você pode alterá-la ou
removê-la nas Configurações. O nome é sempre o que a IA sugeriu, nunca digitado
nessa página, e ela só é oferecida quando tem letras de a a z (com ou sem acento),
algarismos, espaços simples e `- & ' + ( ) ,`, e não se parece demais com uma
categoria sua nem com as pastas do próprio flib; senão o cartão diz por quê, e
você ainda pode adicionar uma categoria sua nas Configurações. No terminal, o mesmo é: adicionar a categoria à
lista `categories:` no arquivo de configuração e depois `flib fix ARQUIVO --category Receitas`.
Uma configuração escrita pelo `flib init` não tem essa lista (usa as padrão do seu
idioma), e uma lista que você escreve substitui as padrão por completo: copie-as
antes (o `config.example.yaml` as traz, com as dicas) e acrescente a sua embaixo.
O `flib check-config` mostra a lista resultante e diz qual padrão ficou de fora.

À esquerda de cada arquivo há uma pequena imagem dele: uma imagem, ou a
primeira página de um PDF, desenhada no seu Mac pelo Quick Look, para julgar
uma "foto, talvez de um quadro branco" sem abri-la. Qualquer outro arquivo, e
qualquer imagem que não possa ser desenhada, mostra uma página simples com a
extensão do arquivo. As imagens ficam na pasta de cache privada da sua conta,
nunca ao lado dos seus arquivos, e são apagadas quando os arquivos saem da
revisão (quando a página Revisão ou o `flib ui` começa ou termina, e depois de
30 dias em qualquer caso).

## Busca { #search }

![A página Busca: "banco de dados" encontra a imagem de disco de um cliente de
banco de dados em Instaladores e dois PDFs em Estudos, cada um com a descrição
que a IA escreveu](assets/screenshots/pt-BR/search.webp)

Você encontra um arquivo pelo assunto, não só pelo nome: o índice guarda o
nome original e o atual, as tags e a descrição que a IA escreveu depois de ler
o arquivo. Toda palavra da consulta precisa casar com um nome, a descrição ou
uma tag; acentos são ignorados e as palavras casam como prefixos. Os filtros
estreitam os resultados e podem ser combinados entre si e com uma consulta, ou
usados sem ela; nesse caso os resultados vêm do mais novo para o mais antigo:

- `--category NAME`: sem diferenciar maiúsculas. Repita a opção ou separe os
  nomes com vírgulas para casar com qualquer um deles
  (`--category finance,contracts`).
- `--ext EXT`: com ou sem o ponto (`pdf` ou `.pdf`). Repita a opção ou use
  vírgulas para várias (`--ext jpg,png`).
- `--since DATE` / `--until DATE`: `YYYY-MM-DD`, os dois dias incluídos, no seu
  horário local. A data é quando o flib processou o arquivo pela última vez
  (arquivou, ou mandou para revisão), não a data escrita no documento (essa é
  filtrada por `--period`, veja [abaixo](#amounts-dates-and-issuers)), nem a
  data de modificação do arquivo.
- `--limit N`: no máximo esse número de resultados (20 por padrão, até 500).

Documentos também podem ser filtrados pelo que a IA leu neles (tipo, emissor,
valor, vencimento, período), e os valores deles somados: veja
[Contas e valores](#bills-and-amounts).

```sh
flib search "aluguel" --category contratos --since 2026-01-01
flib search --ext pdf --until 2025-12-31 --json
```

Uma categoria desconhecida, uma extensão ou data malformada, ou `--since`
depois de `--until` param com uma mensagem dizendo o que está errado.

```text
--8<-- "pt-BR/search.txt"
```

### Busca por significado (opcional) { #search-by-meaning-optional }

A busca por palavras só encontra "locação do apartamento" se essas palavras
estiverem no índice. A busca por significado também encontra arquivos pelo
sentido: `flib search "locação do apartamento" --semantic` encontra um arquivo
descrito como "aditivo ao contrato de aluguel". Cada arquivo recebe um *embedding*, uma lista de
números que coloca textos de sentido parecido perto uns dos outros, e a
consulta também recebe um. Os resultados das duas buscas são mesclados
(reciprocal rank fusion), então correspondências exatas de palavras continuam
vindo primeiro, e os filtros valem para as duas. Vem desligada por
padrão. Para ligá-la com o [Ollama](https://ollama.com) neste Mac:

1. `ollama pull embeddinggemma` (cerca de 600 MB; multilíngue).
2. Na configuração:

    ```yaml
    search:
      semantic:
        enabled: true
    ```

3. `flib search --reindex` para gerar o embedding dos arquivos já indexados.
   Depois disso, todo `flib run` gera o dos arquivos que ele adiciona ou altera.

Aí busque com `--semantic`, ou defina `search.semantic.default: true` para
torná-la o padrão (`--no-semantic` então busca só por palavras, numa busca). A
ferramenta MCP `search_files` aceita a mesma escolha na flag `semantic`:
`true`, `false` (só palavras, mesmo quando o padrão é por significado) ou sem
valor (o padrão). Com `--json`, e nos resultados do MCP, cada arquivo diz como
foi encontrado (`source`: `text`, `semantic` ou `both`) e, quando tem
embedding, sua `similarity` com a consulta.

Uma busca por significado sempre tem um arquivo "mais próximo", mesmo quando
nada tem relação, então os arquivos encontrados **só** por significado precisam
ter pelo menos `search.semantic.min_similarity` de similaridade com a consulta
(cosseno, de 0 a 1; 0.25 por padrão). Um arquivo que casa com as palavras
sempre fica, por menor que seja a similaridade. Quando esse piso não deixa
nada, a busca diz "No close matches; try other words or --no-semantic".

O piso certo depende do modelo. O 0.25 foi medido para o `embeddinggemma` num
corpus sintético de 60 arquivos em português e inglês e 32 consultas: manteve
43 de 45 pares relacionados (os dois perdidos eram frouxos, como "credit card
statement" para um extrato bancário, em 0.20) e descartou 98% dos não
relacionados, deixando em média cerca de um arquivo sem relação por consulta em
vez de 18. Para outro modelo, busque com `--json` algumas coisas que você sabe
que estão lá, olhe a `similarity` dos arquivos que você queria e dos que não
queria, e defina `min_similarity` entre elas; `0` desliga o piso.

O `embeddinggemma` posiciona melhor uma consulta e um documento quando sabe
qual é qual: o flib coloca `task: search result | query: ` antes de uma
consulta e `title: none | text: ` antes do texto de um arquivo, como pede o
model card dele. Sem esses prefixos, arquivos sem relação tiveram notas quase
tão altas quanto os relacionados (mediana 0.22, e 5% acima de 0.34) e nenhum
piso conseguia separá-los. Outros modelos não recebem prefixo, a menos que
`search.semantic.query_prefix` e `document_prefix` digam (`""` desliga um
deles). Mudar o prefixo de documento gera de novo o embedding da biblioteca na
próxima execução.

O que vira embedding é só o que o índice já guarda sobre um arquivo: os nomes,
a categoria, as tags e a descrição da IA, nunca o conteúdo. Um arquivo
sensível, ou que case com `never_send`, nunca vira embedding. Qualquer servidor
com um endpoint `/embeddings` compatível com a OpenAI funciona
(`search.semantic.base_url` e `model`). A chave opcional vem de
`FLIB_EMBEDDINGS_API_KEY`, ou da variável indicada por
`search.semantic.api_key_env`, ou de `flib key set --provider embeddings`;
nunca da chave do provedor de classificação. Com um servidor remoto, esse texto
do índice e toda consulta por significado saem do seu Mac, o
`flib check-config` avisa disso, e o custo não é contado: confira os preços do
seu servidor. A Anthropic não tem endpoint de embeddings, então não pode ser
usada aqui.

Se o servidor de embeddings não puder ser alcançado, ou nenhum arquivo tiver
embedding ainda, a busca avisa numa linha e busca por palavras. Uma execução
nunca falha por causa de embeddings: o que não virou embedding é tentado de
novo na próxima execução. Mudar `search.semantic.model` gera de novo o
embedding da biblioteca. Os vetores ficam no mesmo banco de dados e são
buscados por força bruta: cerca de 0,1 s para 10.000 arquivos e 0,6 s para
50.000.

### Busca dentro dos arquivos (opcional) { #search-inside-files }

O nome e a descrição dizem o que um arquivo é; as palavras dentro dele dizem
mais. Com a busca dentro dos arquivos ligada, o `flib search` também procura
no texto que o flib leu em cada arquivo organizado, neste Mac, e diz onde:

```text
~/Downloads/Organizados/Finanças/scan-0042.pdf
  [Finanças] antes: scan-0042.pdf
  Uma conta de luz de outubro.
  encontrado no texto: página 3 (e mais 2)
```

Ela vem desligada. Para ligar:

1. Na configuração:

    ```yaml
    search:
      text:
        enabled: true
    ```

2. O `flib reindex` lê os arquivos já organizados (neste Mac; nenhum provedor
   de IA é chamado, nada é enviado). Numa biblioteca grande pode demorar,
   quase tudo reconhecendo texto em imagens: `--simulate` diz quantos
   arquivos e mais ou menos quanto tempo, `--no-ocr` deixa imagens e PDFs
   escaneados para depois, `--minutes 10` ou `--limit 500` param antes, e o
   próximo `flib reindex` continua de onde parou. Um arquivo que existe só no
   iCloud nunca é lido. Um arquivo cujo reconhecimento de texto falhou, ou cuja
   leitura demorou demais, é lido de novo 1, 3 e 7 dias depois, e então fica
   como ilegível até mudar.

Depois disso, cada `flib run` indexa o que organiza e lê arquivos antigos por
`search.text.backfill_seconds` (60 por padrão; 10 no modo watch).

Como procura: cada palavra da consulta, em maiúsculas ou minúsculas e com ou
sem acentos (`orcamento` encontra `orçamento`), precisa estar no nome, na
descrição, nas tags ou no texto do arquivo, e pelo menos uma no texto. No
texto, uma palavra encontra a si mesma e o seu singular ou plural (`contrato`
encontra `contratos` e vice-versa, `ação` encontra `ações`), nunca um pedaço
de palavra: `contrat` não encontra nada no texto (no nome e na descrição,
continua encontrando). Um número só encontra o mesmo número inteiro. Palavras
com menos de 3 letras e as mais comuns (para, que, the...) são ignoradas. Não
há busca por frase: o índice não guarda a ordem das palavras. Texto escrito
sem espaços entre as palavras (chinês, japonês, tailandês) na prática não dá
para buscar. Uma palavra em mais de 50.000 páginas ou partes só encontra as
primeiras 50.000; a busca então avisa, e arquivos com ela podem faltar.
Arquivos cujo nome ou
descrição batem vêm primeiro; depois os encontrados pelo texto, na frente os
que têm todas as palavras numa mesma página. `--no-text` procura só em nomes
e descrições, numa busca. Com `--json`, cada arquivo diz `matched_in`
(`name`, `description`, `tags`, `text`), `text_where` (até 5 páginas, slides
ou partes, e quantas são) e `text_state` (quanto dele está indexado).

O que é lido é o texto que uma execução já lê para procurar segredos: as
primeiras 20 páginas de um PDF, até `search.text.max_pages` (50) com o
`flib reindex`. O `flib inspect ARQUIVO` diz quanto de um arquivo está
indexado, ou por que não; o `flib status` dá as contagens.

O que o índice guarda, e o que alguém com uma cópia do banco poderia saber
por ele, está em [privacidade](privacy.md#search-inside-files): marcas das
palavras feitas com uma chave nas suas Chaves, nunca o texto. As palavras
nunca são lidas para arquivos deixados no lugar como sensíveis, padrões de
`never_send` e de `search.text.exclude`, nem categorias de
`search.text.exclude_categories`. O `flib reindex --forget-text` apaga todo o
índice de texto e a chave dele.

A chave é criada pelo primeiro `flib run` ou `flib reindex` com a opção
ligada, nas Chaves de login. Uma execução agendada nunca a cria, e se as
Chaves estiverem bloqueadas ela não indexa nada daquela vez (a execução em si
continua) e o `flib status` diz por quê. Se a chave se perder, o índice não
serve mais: o `flib reindex` cria outra e lê os arquivos de novo. A busca
dentro dos arquivos precisa do SQLite 3.43 ou mais novo (o do próprio Python,
nos Macs atuais); o `flib check-config` avisa quando ela não funciona.

## Atividade e desfazer { #activity-and-undo }

![A página Atividade: as execuções dos últimos sete dias, por dia, o que cada
uma moveu para onde, uma correção à mão, uma movimentação desfeita, e o
custo](assets/screenshots/pt-BR/activity.webp)

Toda execução é registrada e pode ser desfeita, exceto os arquivos que você
alterou ou moveu depois, que são pulados e listados:

```sh
flib undo                     # a última execução
flib undo --run 12            # outra execução (o número dela está na página Atividade)
flib undo --file PATH         # a última operação sobre um arquivo
```

O `flib undo` devolve os duplicados como qualquer outra movimentação, remove só
a tag do Finder que o flib adicionou, e reverte correções, reprocessamentos e o
que um assistente fez pelo [MCP](mcp.md). A página **Atividade** da interface
oferece o mesmo **Desfazer** para cada execução e cada movimentação, e mostra o
que vai ser devolvido, e para onde, antes de fazer.
[Privacidade e segurança](privacy.md#how-your-files-are-kept-safe) explica como
o journal torna isso confiável.

Um arquivo só volta para a mesma pasta de onde saiu. O desfazer recusa, e diz
por quê, quando essa pasta agora é um link simbólico, é outra pasta posta no
lugar dela, não pode ser lida ou não dá para confirmar que é a mesma (um disco
externo cujo volume o flib não consegue identificar, depois de montado de
novo); e, para uma movimentação feita antes de o flib 0.1.0 registrar qual era
a pasta, quando outra conta poderia ter alterado a pasta ou algo no caminho até
ela. Cada recusa diz onde o arquivo está agora: se a pasta é sua, devolva o
arquivo à mão a partir dali.

### Deixando o flib pegar um arquivo de novo { #letting-flib-take-a-file-again }

Os arquivos que o `flib undo` devolveu ficam onde você os deixou: as próximas
execuções não mexem neles, e o `flib undo` avisa. O mesmo vale para um arquivo
que falhou `limits.max_attempts` vezes (3 por padrão; o `flib status` o lista
como "desistiu"), e para uma nova cópia de um arquivo organizado que você
apagou que falhou esse tanto de vezes ao tomar o lugar dele. Para o flib organizá-los afinal, por exemplo depois de
ajustar as configurações:

```sh
flib retry --simulate          # lista os arquivos que o flib deixa de lado; não muda nada
flib retry                     # lista, pergunta e deixa a próxima execução pegá-los
flib retry PATH...             # só estes arquivos
```

O `flib retry` não move nada e só muda o índice do flib: o próximo `flib run`
(ou `flib simulate`) pega esses arquivos como novos, e um que falhou recebe as
tentativas de volta. O que essa execução mover, o `flib undo` devolve como
sempre. Sem um terminal ele não pergunta e recusa; acrescente `--yes`.

Quando o provedor está com problemas:

- **Ele recusa por carga** (um limite de velocidade, "sobrecarregado",
  "ocupado, volte depois") **ou nem pode ser alcançado** (o Ollama não foi
  iniciado, o Mac está sem rede): o flib espera e tenta de novo; se isso
  continuar, a execução para de enviar, diz isso em uma linha e deixa o resto
  para a próxima, sem contar tentativa. Isso nunca é culpa de um arquivo.
- **Um erro do servidor, uma conexão que cai depois de feita ou um tempo
  esgotado** podem ser
  culpa do servidor ou do arquivo (uma imagem que um modelo local não consegue
  ler, por exemplo): esse arquivo falha, com uma tentativa contada, e a
  execução segue com os outros. Um ou dois arquivos assim nunca seguram o resto.
- **Três arquivos seguidos** falhando desse jeito, sem nenhuma resposta entre
  eles, param a execução: os arquivos ainda não enviados ficam como estão, e
  esses três esperam um dia, para a próxima execução começar com outros. Um
  arquivo sensível ou uma resposta do cache entre eles não muda nada: os três
  que falharam são os que esperam.
- **O limite de custo atingido entre as novas tentativas de um arquivo:** esse
  arquivo já foi enviado e cobrado, então falha com uma tentativa contada (e
  espera como os outros quando esgota as tentativas), e os arquivos ainda não
  enviados esperam a próxima execução, sem custo. Ele nunca volta a ser
  enviado primeiro em toda execução.
- **Uma resposta que o flib não consegue usar** (um número fora do intervalo,
  um campo do tipo errado, um texto ao qual um arquivo levou o modelo): esse
  arquivo falha como resposta inválida, e a execução segue com os outros.
  Nenhuma resposta consegue parar uma execução.
- Um arquivo que esgotou as tentativas com esses erros não é abandonado de
  imediato: ele espera 1 dia, depois 3, depois 7 (mais algumas horas, para que
  arquivos que falharam juntos voltem separados), é pulado em silêncio até lá
  e, quando volta, é tentado depois dos arquivos que nunca falharam, sem nunca
  parar uma execução. Se ainda falhar depois da espera de 7 dias, fica de lado,
  como um arquivo para o qual a IA não conseguiu responder. O `flib status` diz
  quando ele é tentado de novo, ou que foi deixado de lado; o `flib retry` tenta
  agora.
- Depois de uma parada, o `flib status`, a página Status e o item da barra de
  menus avisam que o provedor não pôde ser usado, até um arquivo ser
  classificado de novo.

Uma chave recusada ou uma conta sem crédito para a execução antes de qualquer
coisa ser movida.

### O que o `flib simulate` envia { #what-flib-simulate-sends }

Para montar o plano, o `flib simulate` classifica os arquivos novos como o
`flib run` faz, e isso custa o mesmo que classificar. O nome, o tamanho e a
data do download de cada arquivo vão para o provedor, com o endereço de onde
veio (sem o que vem depois de `?` ou `#`, com o que parece um token
substituído) e até `provider.max_chars_per_file` caracteres do texto (4.000
por padrão; para uma pasta, os nomes que estão nela; com visão, a imagem ou as
primeiras páginas escaneadas). As suas correções de categoria anteriores vão
junto como exemplos (o tipo e a extensão do arquivo, e as categorias antes e
depois). Um arquivo que casa com `never_send` vai sem o texto e só com o site
de onde veio; um arquivo sensível nunca é enviado. Antes de enviar, ele diz
quantos arquivos vão para onde e quanto isso custa, cerca de e no máximo (toda
resposta do tamanho permitido e toda nova tentativa cobrada) e pergunta antes,
com não como padrão (como o `flib reprocess`). No fim, ele diz o que foi
enviado, e quantas respostas voltaram: quando o provedor recusou algumas
(sobrecarregado, ou limitando a velocidade), só essas são reaproveitadas. As respostas ficam guardadas por 7 dias, então o `flib run`
seguinte não paga por elas. Com um provedor neste Mac (Ollama com um modelo
local, ou um servidor neste Mac) nada sai do Mac e ele não pergunta; um modelo
de nuvem do Ollama (`…:cloud`) não é local. Enquanto um `flib run` estiver
rodando, ele para antes de enviar (aquela execução está enviando os mesmos
arquivos): tente de novo quando ela terminar.

### Em scripts: perguntas e `--yes` { #in-scripts-questions-and-yes }

O `flib simulate`, o teste do `flib init`, o `flib reprocess` e o `flib retry`
perguntam antes de enviar arquivos ou mudar qualquer coisa, e uma regra só
decide se eles podem perguntar: a pergunta é feita quando a **entrada** do
comando é um terminal (um teclado), seja para onde for a saída. Então `flib
simulate | less` e `flib simulate > plano.txt` continuam perguntando, no
terminal (a pergunta e o que ela explica vão para o stderr, e o pipe ou o
arquivo recebe só o plano). Quando a entrada não é um terminal (um script, o
cron, o launchd), o comando não envia nem muda nada, e para com status de
saída 1 e uma linha dizendo para acrescentar `--yes`:

```sh
flib simulate --yes > plano.txt   # envia sem perguntar: para um script
flib retry --yes
flib reprocess --yes
```

O `flib init --yes` nunca envia um arquivo do teste para um provedor fora deste
Mac; o `flib simulate --yes` envia, depois que você viu o que ele envia.

O `flib run` envia sem perguntar: rodá-lo é a decisão de classificar, e até lá
o `flib simulate` (ou o `flib check-config`, que diz o que sai do Mac) já
mostrou o que vai para onde. O simulate pergunta porque é a olhada antes dessa
decisão.

## Ensinando o flib { #teaching-it }

Quando um arquivo vai parar no lugar errado, corrija:

```sh
flib fix ~/Downloads/Organized/Other/scan.pdf --category Finance
flib fix ~/Downloads/Organized/_Review/document.pdf --category Contracts --name lease-2026
```

O arquivo se move, o índice, a busca e a tag do Finder acompanham, e o
`flib undo` o reverte como uma execução. Mover ou renomear um arquivo à mão
também funciona: rode `flib reconcile` e o índice se atualiza. Os dois tipos de
correção são enviados como exemplos nas próximas requisições, para que o
classificador pare de repetir o erro (`provider.max_examples`, 10 por padrão;
`0` não envia nenhum).

As categorias são uma lista fechada, e a `hint` de cada categoria na
configuração é a principal alavanca para corrigir classificações erradas.
Depois de mudar categorias, dicas, regras de nome ou o modelo, o
`flib reprocess` arquiva de novo o que já está organizado:

```sh
flib reprocess --simulate          # classifica e mostra o que seria movido; não move nada
flib reprocess                     # pergunta antes de enviar, e de novo antes de mover
flib reprocess --rename-category Docs Documents   # depois de renomear uma categoria na configuração
flib reprocess --remove-category Misc             # depois de remover uma
```

Ele pergunta antes de enviar qualquer coisa (com uma estimativa de custo) e
antes de mover qualquer coisa, mantém suas correções e nomes de arquivo, a
menos que você diga o contrário, e o `flib undo` desfaz o reprocessamento
inteiro. Os detalhes estão no
[guia](https://luizpereiradev.github.io/file-librarian/guide/#changing-your-rules)
(em inglês).

## Ou conforme os arquivos chegam (modo watch) { #or-as-files-arrive-watch-mode }

```sh
flib schedule --mode watch    # roda alguns minutos depois que algo chega numa pasta de entrada
flib schedule --mode both     # watch, com a execução diária como rede de segurança
```

No modo watch, o macOS inicia o flib quando uma pasta de entrada muda, no
máximo uma vez a cada `schedule.watch_min_interval_minutes` (5). Ele só pega um
item depois que este ficou sem mudar por `schedule.watch_quiet_seconds` (5
minutos, porque cópias lentas e torrents fazem pausas), espera downloads em
andamento (`.crdownload`, `.part`, uma cópia do Finder...) enquanto continuarem
mudando, e então roda uma vez para tudo o que chegou: dez arquivos de uma vez
são uma execução. Quando não há nada novo pronto (por exemplo, logo depois das
próprias movimentações do flib), ele sai na hora, sem execução e sem chamada à
IA. O macOS observa só o nível de cima de cada pasta de entrada, que é tudo o
que o flib organiza de qualquer forma, e o flib também confere a cada
`schedule.watch_fallback_minutes` (30) se algo passou despercebido. As
execuções automáticas (diária e watch) também respeitam
`limits.max_cost_usd_per_day` (três vezes o limite por execução, por padrão);
quando o custo de hoje chega a ele, não enviam mais nada à IA até a
meia-noite, e o `flib status` avisa. O resumo periódico só vem depois
da execução diária, então `both` é o modo a escolher se você o quer. Defina `schedule.mode` na configuração para tornar o modo o
padrão do `flib schedule`; `--refresh` e `--at` mantêm o modo instalado e
`--remove` para os dois. Detalhes, e o que o flib não consegue detectar:
[o guia](https://luizpereiradev.github.io/file-librarian/guide/#watch-mode-organizing-files-as-they-arrive)
(em inglês).

## Contas e valores { #bills-and-amounts }

Boletos, faturas, recibos, holerites e impostos são arquivados como qualquer
outro arquivo. De todo documento, o flib também guarda alguns dados que ele
informa (o tipo, o emissor, o valor e as datas); nesses, isso permite
encontrá-los por esses dados e somar quanto você pagou.

### Valores, datas e emissores { #amounts-dates-and-issuers }

Quando o flib arquiva um documento, a IA também anota o que o próprio documento
declara, e deixa de fora o que ele não declara (ela é instruída a nunca
adivinhar):

- `kind`: um de `bill`, `receipt`, `invoice`, `statement`, `contract`,
  `payslip`, `tax`, `ticket`, `policy`, `report`, `form`, `letter`,
  `manual`, `other`;
- `issuer`: a organização de onde ele vem (nunca uma pessoa física);
- `amount` e `currency`: o total ou o valor devido (não um saldo nem qualquer
  outro número), com o código ISO 4217;
- `document_date`, `due_date` e `period`: o mês ou o ano a que ele se refere
  (o mês de referência de uma conta, o ano fiscal).

Os números são lidos em qualquer formato (`1.234,56`, `1,234.56`, `R$`, `€`);
um valor que o flib não consegue ler é descartado, nunca adivinhado, e números
de documento, de conta e de identificação nunca são guardados. Os resultados
mostram os campos numa linha
(`bill · Power Co · USD 103.91 · due 2026-09-20 · for 2026-08`), e estes
filtros se combinam com os outros e com uma consulta:

- `--issuer NAME`: maiúsculas, acentos, pontuação e formas jurídicas (`Inc`,
  `Ltd`, `S.A.`) não importam, então `--issuer "power co"` encontra
  `POWER CO, Inc.`;
- `--kind KIND`: repita a opção ou use vírgulas para qualquer um de vários;
- `--min-amount N` / `--max-amount N`, os dois incluídos; `--currency CODE`;
- `--due-before DATE` / `--due-after DATE`, o próprio dia excluído;
- `--period 2026` ou `--period 2026-09`: o período a que o documento se
  refere, ou, na falta dele, o mês da data do documento.

`--sum` soma os valores de todos os resultados em vez de listá-los, por moeda
(duas moedas nunca são somadas juntas), e `--by issuer`, `month`, `year`,
`kind` ou `category` agrupa os totais. `--sum` sem palavras nem filtro soma
todos os documentos arquivados:

```sh
flib search --sum --by kind                             # tudo, por tipo de documento
flib search --issuer "Power Co" --period 2026 --sum     # quanto paguei à Power Co em 2026?
flib search --kind bill --period 2026 --sum --by month --json
flib search --kind bill --due-after 2026-11-20          # contas que vencem depois desse dia
```

```text
--8<-- "pt-BR/search-sum.txt"
```

Arquivos arquivados antes de o flib guardar esses campos não têm nenhum: o
`flib reprocess --fill-fields` pergunta à IA só sobre esses arquivos, depois de
mostrar o custo, grava os campos no índice (nada se move, categorias e nomes
ficam) e o `flib undo` o reverte. Com `--sum`, uma consulta casa só por
palavras, não por significado. Mais no
[guia](https://luizpereiradev.github.io/file-librarian/guide/#amounts-dates-and-issuers)
(em inglês).
